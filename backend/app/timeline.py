"""Unified Recovery Timeline service and event aggregator.

Combines events from all sources into a single patient-indexed chronological timeline:
1. Mother-reported conversations & extracted concerns (source: 'mother_reported')
2. Uploaded medical reports (source: 'reviewed_medical_record' or 'extracted_unreviewed')
3. Clinically reviewed medical facts (source: 'reviewed_medical_record')
4. Scheduled/completed/missed follow-ups (source: 'human_confirmed_action')
5. Clinical cases & worker actions (source: 'human_confirmed_action')
6. Confirmed pregnancy/delivery episodes (source: 'human_confirmed_action')

Strictly enforces:
- Real backend events only (no synthetic/mocked events)
- No invented recovery scores or false improvement claims
- Explicit provenance labels
- Patient-indexed isolation
"""
from __future__ import annotations
import sqlite3
from typing import Any
from .core import rows, one, unseal_text


PROVENANCE_MOTHER_REPORTED = 'mother_reported'
PROVENANCE_EXTRACTED_UNREVIEWED = 'extracted_unreviewed'
PROVENANCE_REVIEWED_MEDICAL_RECORD = 'reviewed_medical_record'
PROVENANCE_AI_SUMMARY = 'ai_summary'
PROVENANCE_AI_DERIVED = 'ai_derived'
PROVENANCE_HUMAN_CONFIRMED_ACTION = 'human_confirmed_action'


def build_patient_timeline(con: sqlite3.Connection, patient_id: str) -> list[dict[str, Any]]:
    """Builds a complete, unified chronological timeline for a patient.
    
    Returns a list of dicts with keys:
    - id: str
    - occurredAt: str (ISO datetime)
    - label: str
    - source: str (one of PROVENANCE_*)
    - status: str ('accepted', 'pending_review', 'resolved', 'confirmed', 'SCHEDULED', etc.)
    - detail: str
    - episodeId: str | None
    """
    pat = one(con, 'SELECT id, claimed_user_id FROM patients WHERE id=?', (patient_id,))
    if not pat:
        return []
    
    claimed_uid = pat['claimed_user_id']
    events: list[dict[str, Any]] = []

    # 1. Pregnancy / Delivery Episodes (human_confirmed_action)
    eps = rows(con, '''SELECT id, episode_type, delivery_date, facility_name, status, created_at
        FROM pregnancy_episodes WHERE patient_id=?''', (patient_id,))
    for e in eps:
        date_str = e['delivery_date'] or e['created_at']
        events.append({
            'id': e['id'],
            'occurredAt': date_str,
            'label': f"{e['episode_type'].replace('_', ' ').title()} Episode",
            'source': PROVENANCE_HUMAN_CONFIRMED_ACTION,
            'status': 'accepted' if e['status'] == 'active' else 'resolved',
            'detail': f"Facility: {e['facility_name'] or 'Not specified'}",
            'episodeId': e['id']
        })

    # 2. Medical Reports (extracted_unreviewed OR reviewed_medical_record)
    # Check both patient_id and claimed mother_user_id
    reps = rows(con, '''SELECT id, category, created_at, status, episode_id, ownership_verification_status
        FROM reports
        WHERE (patient_id=? OR (mother_user_id IS NOT NULL AND mother_user_id=?))
          AND deleted_at IS NULL''', (patient_id, claimed_uid or ''))
    for r in reps:
        # If report is READY and verified, it is a reviewed/verified record; otherwise unreviewed/pending
        is_ready = (r['status'] == 'READY')
        is_verified = (r['ownership_verification_status'] == 'verified')
        
        # Check if any facts in this report have been reviewed by a clinician
        has_reviewed_facts = bool(one(con, '''SELECT 1 FROM medical_facts 
            WHERE report_id=? AND verification_status IN ('verified', 'verified_corrected')''', (r['id'],)))
        
        source = PROVENANCE_REVIEWED_MEDICAL_RECORD if (is_ready and (is_verified or has_reviewed_facts)) else PROVENANCE_EXTRACTED_UNREVIEWED
        status = 'accepted' if is_ready else 'pending_review'
        detail = f"Medical record ({r['status'].lower()})"
        if r['ownership_verification_status'] == 'quarantined':
            detail += " - Quarantined pending verification"
        elif r['ownership_verification_status'] == 'conflict':
            detail += " - Quarantined: conflicting patient details"

        events.append({
            'id': r['id'],
            'occurredAt': r['created_at'],
            'label': r['category'].replace('_', ' ').title(),
            'source': source,
            'status': status,
            'detail': detail,
            'episodeId': r['episode_id']
        })

    # 3. Clinically Reviewed Medical Facts (reviewed_medical_record)
    facts = rows(con, '''SELECT f.id, f.report_id, f.fact_type, f.fact_name, f.fact_value, f.unit, 
                                f.recorded_date, f.verification_status, f.correction_note, f.reviewed_at, r.episode_id
                         FROM medical_facts f
                         JOIN reports r ON r.id = f.report_id
                         WHERE (r.patient_id=? OR (r.mother_user_id IS NOT NULL AND r.mother_user_id=?))
                           AND r.deleted_at IS NULL
                           AND f.verification_status IN ('verified', 'verified_corrected')''',
                         (patient_id, claimed_uid or ''))
    for f in facts:
        val_str = f"{f['fact_name']}: {f['fact_value']}"
        if f['unit']:
            val_str += f" {f['unit']}"
        dt = f['reviewed_at'] or f['recorded_date'] or ''
        detail = f"Verified clinical finding ({val_str})"
        if f['correction_note']:
            detail += f" - Note: {f['correction_note']}"
        events.append({
            'id': f['id'],
            'occurredAt': dt,
            'label': f"Reviewed Fact: {f['fact_name']}",
            'source': PROVENANCE_REVIEWED_MEDICAL_RECORD,
            'status': 'confirmed' if f['verification_status'] == 'verified_corrected' else 'accepted',
            'detail': detail,
            'episodeId': f['episode_id']
        })

    # 4. Conversations & Mother-Reported Concerns (mother_reported)
    sess = rows(con, '''SELECT id, created_at, open_concern, assisted_by_staff_id FROM sessions 
        WHERE (patient_id=? OR (?<>'' AND owner_id=? AND assisted_by_staff_id IS NULL)) ORDER BY created_at DESC''',
        (patient_id, claimed_uid or '', claimed_uid or ''))
    for s in sess:
        detail = 'Assisted home-visit conversation' if s['assisted_by_staff_id'] else 'Conversation recorded'
        if s['open_concern'] and not s['open_concern'].startswith('General postpartum check-in'):
            detail = f"{detail}: {s['open_concern']}"
        events.append({
            'id': s['id'],
            'occurredAt': s['created_at'],
            'label': 'MaaSaathi Assisted Conversation' if s['assisted_by_staff_id'] else 'MaaSaathi Conversation',
            'source': PROVENANCE_MOTHER_REPORTED,
            'status': 'accepted',
            'detail': detail,
            'episodeId': None
        })

    # 4b. Emotional Concerns with explicit longitudinal status (unresolved / worsening / resolved / unknown)
    ec_table = rows(con, "SELECT name FROM sqlite_master WHERE type='table' AND name='emotional_concerns'")
    if ec_table and (claimed_uid or patient_id):
        ecs = rows(con, '''SELECT id, concern_label, status, created_at, updated_at, resolved_at
            FROM emotional_concerns
            WHERE is_synthetic=0 AND (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?))
            ORDER BY updated_at DESC''', (claimed_uid or '', patient_id or ''))
        for ec in ecs:
            ec_status = ec['status']
            events.append({
                'id': ec['id'],
                'occurredAt': ec['updated_at'] or ec['created_at'],
                'label': f"Emotional Concern: {ec['concern_label'].title()}",
                'source': PROVENANCE_MOTHER_REPORTED,
                'status': ec_status,
                'detail': f"Status: {ec_status}" + (f" (resolved at {ec['resolved_at']})" if ec['resolved_at'] else ""),
                'episodeId': None
            })

    # 5. Scheduled Follow-ups & Call Outcomes (distinguishing scheduled vs actual confirmed actions)
    checkins = rows(con, '''SELECT id, scheduled_for, language, status, channel, trusted_person_name, missed_count, notes, episode_id, created_at 
        FROM scheduled_checkins WHERE patient_id=? OR (mother_user_id IS NOT NULL AND mother_user_id=?) ORDER BY scheduled_for DESC''',
        (patient_id, claimed_uid or ''))
    for chk in checkins:
        chan_raw = chk['channel'] if 'channel' in chk.keys() and chk['channel'] else 'personal_phone'
        chan_label = chan_raw.replace('_', ' ').title()
        detail_parts = [f"Channel: {chan_label}", f"Status: {chk['status']}"]
        if chan_raw == 'trusted_person' and ('trusted_person_name' in chk.keys() and chk['trusted_person_name']):
            detail_parts.append(f"Via: {chk['trusted_person_name']}")
        if 'missed_count' in chk.keys() and chk['missed_count'] and chk['missed_count'] > 0:
            detail_parts.append(f"Missed: {chk['missed_count']}")
        if 'notes' in chk.keys() and chk['notes']:
            detail_parts.append(f"Notes: {chk['notes']}")

        events.append({
            'id': chk['id'],
            'occurredAt': chk['scheduled_for'],
            'label': f"Follow-up ({chan_label} - {chk['language'].upper()})",
            'source': PROVENANCE_HUMAN_CONFIRMED_ACTION if chk['status'] in ('DELIVERED', 'COMPLETED', 'DECLINED') else PROVENANCE_AI_DERIVED,
            'status': chk['status'],
            'detail': ' | '.join(detail_parts),
            'episodeId': chk['episode_id'] if 'episode_id' in chk.keys() else None
        })

    # 5b. Authentic Outbound Telephone Call Records (human_confirmed_action when COMPLETED)
    call_table = rows(con, "SELECT name FROM sqlite_master WHERE type='table' AND name='call_records'")
    if call_table:
        calls = rows(con, '''SELECT id, provider, call_status, duration_seconds, started_at, channel, notes, created_at,
                                    identity_confirmed, comfort_consent_granted, care_interaction_confirmed
            FROM call_records WHERE patient_id=? OR (mother_user_id IS NOT NULL AND mother_user_id=?) ORDER BY created_at DESC''',
            (patient_id, claimed_uid or ''))
        for cl_row in calls:
            cl = dict(cl_row)
            if cl['call_status'] in ('COMPLETED', 'DELIVERED'):
                care_ok = bool(cl.get('care_interaction_confirmed'))
                interaction_label = 'Care interaction confirmed' if care_ok else 'Carrier delivered (care interaction not confirmed)'
                events.append({
                    'id': cl['id'],
                    'occurredAt': cl.get('started_at') or cl.get('created_at', ''),
                    'label': f"Carrier Telephone Call ({cl['provider'].title()})",
                    'source': PROVENANCE_HUMAN_CONFIRMED_ACTION,
                    'status': 'completed',
                    'detail': f"{interaction_label} | Duration: {cl['duration_seconds']}s | Channel: {cl['channel'].replace('_', ' ').title()}",
                    'episodeId': None
                })


    # 6. Worker Cases and Confirmed Handoff / Referral Actions (human_confirmed_action)
    cases = rows(con, '''SELECT id, priority, reason, status, assigned_role, created_at, updated_at 
        FROM cases WHERE (mother_id=? OR (mother_user_id IS NOT NULL AND mother_user_id=?)) AND is_synthetic=0''',
        (patient_id, claimed_uid or ''))
    for c in cases:
        is_unresolved = c['status'] not in ('RESOLVED', 'CLOSED')
        tl_status = 'completed_assessment' if c['status'] in ('RESOLVED', 'CLOSED') else ('in_progress' if c['status'] in ('ASSIGNED', 'ACKNOWLEDGED', 'CONTACT_ATTEMPTED', 'REVIEW_IN_PROGRESS') else 'unresolved')
        assigned_staff = one(con, '''SELECT s.full_name, s.email, s.role
            FROM care_assignments ca JOIN staff_accounts s ON s.id = ca.staff_account_id
            WHERE ca.case_id=? AND ca.ended_at IS NULL ORDER BY ca.created_at DESC LIMIT 1''', (c['id'],))
        if not assigned_staff and patient_id:
            assigned_staff = one(con, '''SELECT s.full_name, s.email, s.role
                FROM patient_worker_assignments pa JOIN staff_accounts s ON s.id = pa.staff_account_id
                WHERE pa.patient_id=? AND pa.ended_at IS NULL ORDER BY pa.id DESC LIMIT 1''', (patient_id,))
        worker_label = (assigned_staff['full_name'] or assigned_staff['email']) if assigned_staff else 'Unassigned'
        events.append({
            'id': c['id'],
            'occurredAt': c['created_at'],
            'label': f"Care Team Support: {c['reason'].replace('_', ' ').title()}",
            'source': PROVENANCE_HUMAN_CONFIRMED_ACTION,
            'status': tl_status,
            'detail': f"Reason: {c['reason']} | Priority: {c['priority']} | State: {c['status']} | Assigned Role: {c['assigned_role']} | Worker: {worker_label}" + (" | Unresolved" if is_unresolved else ""),
            'episodeId': None
        })
        # Include referral milestones, call attempts, callback requests, and acknowledgements from case_events
        ce_rows = rows(con, '''SELECT id, action, detail, from_status, to_status, created_at
            FROM case_events
            WHERE case_id=? AND action IN ('assigned', 'reassigned', 'status_updated', 'escalated',
                'call_dialer_opened', 'call_connected', 'call_unanswered', 'call_later', 'callback_requested', 'coordinator_notified')
            ORDER BY id ASC''', (c['id'],))
        call_action_labels = {
            'call_dialer_opened': ('Call Attempted (Dialer Opened)', 'attempted_contact'),
            'call_unanswered': ('Call Unanswered / Unable to Connect', 'attempted_contact'),
            'call_later': ('Call Deferred by Mother', 'attempted_contact'),
            'callback_requested': ('Callback Requested', 'callback_requested'),
            'call_connected': ('Connected With Healthcare Worker', 'connected_contact'),
            'coordinator_notified': ('Care Coordinator Notified (Queue)', 'escalated'),
        }
        for ce in ce_rows:
            act = ce['action']
            if act in call_action_labels:
                lbl, st = call_action_labels[act]
                ev_detail = f"Case {c['id']}: {ce['detail'] or act}"
            else:
                to_st = ce['to_status'] or act.upper()
                lbl = 'Referral Acknowledged' if to_st == 'ACKNOWLEDGED' else ('Completed Professional Assessment' if to_st in ('RESOLVED', 'CLOSED') else f"Referral Update: {to_st.replace('_', ' ').title()}")
                st = 'completed_assessment' if to_st in ('RESOLVED', 'CLOSED') else 'confirmed'
                ev_detail = f"Case {c['id']}: {ce['from_status'] or 'NEW'} -> {to_st}"
            events.append({
                'id': f"{c['id']}-ev-{ce['id']}",
                'occurredAt': ce['created_at'],
                'label': lbl,
                'source': PROVENANCE_HUMAN_CONFIRMED_ACTION,
                'status': st,
                'detail': ev_detail,
                'episodeId': None
            })

    # Sort descending by occurredAt
    events.sort(key=lambda x: x['occurredAt'] or '', reverse=True)
    return events
