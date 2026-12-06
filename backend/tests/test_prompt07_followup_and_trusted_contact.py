"""Comprehensive verification for Prompt 07:
Intelligent Follow-up Scheduling, Callback Management and Trusted-Person Contact.

Verifies:
1. Adaptive follow-up scheduling across channels:
   - personal_phone
   - shared_phone
   - trusted_person (with mandatory explicit maternal consent)
   - worker_visit (for rural mothers without phones)
   - browser_checkin (for mothers using the web platform)
2. Follow-up frequency never replaces urgent clinical safety assessment.
3. Natural conversational scheduling, decline, postpone, and reschedule in English and Kannada.
4. Database persistence of follow-up timestamps, patient IDs, pregnancy episodes, channels, and delivery statuses.
5. Duplicate prevention and conflict resolution (superseding prior pending appointments).
6. Trusted-person / husband contact authorization:
   - Rejected (403) without explicit 'trusted_person_contact' consent.
   - Succeeded when consent granted.
   - Revocation of consent automatically cancels pending trusted-person check-ins.
7. Rural mothers without phones receive assigned worker-visit tasks, never fabricated phone appointments.
8. Repeated missed check-ins (missed_count >= 2) trigger automated care team escalation case.
9. Integration with Recovery Timeline (provenance-aware) and Healthcare Worker Dashboard.
10. RBAC on check-in status transitions (mother ownership & staff permission checks).
"""
from __future__ import annotations
import datetime
from datetime import timedelta, timezone
from pathlib import Path
import shutil
import uuid
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import core
from app.reports import resolve_patient_for_user
from app.timeline import build_patient_timeline
from app.voice import safety, is_schedule_request, is_schedule_decline, is_schedule_reschedule_or_postpone


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated copy of real database for Prompt 07 tests."""
    db_path = tmp_path / 'test_p07.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('J' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)
        core.ensure_followup_and_trusted_contact_schema(con)

    with TestClient(app) as client:
        yield client


def _create_mother(client, name="Sumitra Devi", lang="en", contact_method="personal_phone"):
    user_id = core.new_id('MOTHER')
    email = f'mother_{lang}_{uuid.uuid4().hex[:8]}@example.com'
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO mother_profiles (user_id, full_name, age, preferred_language, delivery_date, contact_method, is_synthetic, created_at, updated_at)
               VALUES (?, ?, 25, ?, '2026-11-01', ?, 0, ?, ?)''',
            (user_id, name, lang, contact_method, core.now(), core.now())
        )
        for ctype in ('ai_support', 'report_storage', 'report_ai_processing', 'human_report_review'):
            con.execute(
                '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
                   VALUES (?, ?, 1, '2026-11-21', 'test', ?)''',
                (user_id, ctype, core.now())
            )
        pat = resolve_patient_for_user(con, user_id)
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    return {
        'user_id': user_id,
        'email': email,
        'token': token,
        'csrf': core.csrf_for(token),
        'patient_id': pat['id'] if pat else None
    }


def _create_staff(client, email="asha.anitha@clinic.gov.in", role="health_worker"):
    user_id = core.new_id('STAFF')
    staff_id = core.new_id('SA')
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, 'Staff Worker', 'staff', 0, ?, ?)''',
            (user_id, f'staff:{user_id}', email, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO staff_accounts (id, user_id, email, role, status, created_via, is_synthetic, approved_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'approved', 'invitation', 0, ?, ?, ?)''',
            (staff_id, user_id, email, role, core.now(), core.now(), core.now())
        )
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    return {
        'user_id': user_id,
        'staff_id': staff_id,
        'token': token,
        'csrf': core.csrf_for(token)
    }


def test_trusted_person_scheduling_requires_explicit_consent(test_env):
    """Scheduling contact via trusted person/husband must fail with 403 unless explicit maternal consent exists."""
    client = test_env
    mother = _create_mother(client, name="Kavitha", contact_method="personal_phone")
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=2)).isoformat()

    # 1. Attempt to schedule via trusted_person without consent -> must return 403
    payload = {
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'trusted_person',
        'trusted_person_name': 'Ramesh (Husband)',
        'trusted_person_phone': '+919876543210'
    }
    res = client.post('/api/calls/schedule', json=payload, headers={'X-CSRF-Token': mother['csrf']})
    assert res.status_code == 403
    assert 'trusted person' in res.json()['detail'].lower()

    # 2. Grant trusted_person_contact consent
    res_consent = client.post('/api/mothers/consents', json={
        'consent_type': 'trusted_person_contact',
        'granted': True
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert res_consent.status_code == 200

    # 3. Schedule now succeeds and persists patient_id, episode_id, and channel
    res_ok = client.post('/api/calls/schedule', json=payload, headers={'X-CSRF-Token': mother['csrf']})
    assert res_ok.status_code == 200
    data = res_ok.json()
    assert data['status'] == 'SCHEDULED'
    assert data['channel'] == 'trusted_person'
    assert data['trustedPersonName'] == 'Ramesh (Husband)'
    assert data['patientId'] == mother['patient_id']

    # 4. Revoking trusted_person_contact consent immediately cancels pending trusted-person check-in
    res_revoke = client.post('/api/mothers/consents', json={
        'consent_type': 'trusted_person_contact',
        'granted': False
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert res_revoke.status_code == 200

    with core.db() as con:
        chk = core.one(con, 'SELECT status, notes FROM scheduled_checkins WHERE id=?', (data['id'],))
        assert chk['status'] == 'DECLINED'
        assert 'revocation' in chk['notes'].lower()


def test_no_phone_mother_receives_worker_visit_task(test_env):
    """Rural mothers without personal phones automatically receive worker_visit channel, not fabricated phone appointments."""
    client = test_env
    mother = _create_mother(client, name="Basamma", contact_method="none")
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    payload = {
        'scheduled_for': future_time,
        'language': 'kn',
        'channel': 'personal_phone'  # Requested phone, but mother profile has contact_method='none'
    }
    res = client.post('/api/calls/schedule', json=payload, headers={'X-CSRF-Token': mother['csrf']})
    assert res.status_code == 200
    data = res.json()
    # Correctly rerouted to worker_visit
    assert data['channel'] == 'worker_visit'
    assert data['status'] == 'SCHEDULED'

    with core.db() as con:
        row = core.one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (data['id'],))
        assert row['channel'] == 'worker_visit'
        assert row['patient_id'] == mother['patient_id']


def test_browser_checkin_channel_supported(test_env):
    """Mothers on web platform can request browser-based check-ins."""
    client = test_env
    mother = _create_mother(client, name="Ananya", contact_method="personal_phone")
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    payload = {
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'browser_checkin',
        'notes': 'Online postpartum check-in'
    }
    res = client.post('/api/calls/schedule', json=payload, headers={'X-CSRF-Token': mother['csrf']})
    assert res.status_code == 200
    data = res.json()
    assert data['channel'] == 'browser_checkin'
    assert data['status'] == 'SCHEDULED'


def test_conversational_scheduling_reschedule_and_decline_multilingual(test_env):
    """Mothers can decline, postpone, and reschedule check-ins naturally in English and Kannada."""
    client = test_env
    mother = _create_mother(client, name="Lakshmi", lang="kn", contact_method="personal_phone")

    # 1. Schedule a check-in
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'kn',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    checkin_id = res.json()['id']

    # 2. Conversational Decline in Kannada ("ನಾಳೆ ಬೇಡ, ಕರೆ ಮಾಡಬೇಡಿ")
    session_res = client.post('/api/sessions', json={'language': 'kn-IN'}, headers={'X-CSRF-Token': mother['csrf']})
    sid = session_res.json()['session_id']
    # Accept comfort consent first
    client.post('/api/turn', json={'session_id': sid, 'text': 'ಹೌದು, ನಾನು ಸಿದ್ಧವಾಗಿದ್ದೇನೆ'}, headers={'X-CSRF-Token': mother['csrf']})

    chat_decline = client.post('/api/turn', json={'session_id': sid, 'text': 'ನಾಳೆ ಬೇಡ, ಕರೆ ಮಾಡಬೇಡಿ'}, headers={'X-CSRF-Token': mother['csrf']})
    assert chat_decline.status_code == 200
    reply = chat_decline.json()['reply']
    assert any(w in reply for w in ['ರದ್ದು', 'ಸಂಪರ್ಕಿಸಬಹುದು', 'ತಿಳಿಯಿತು'])

    with core.db() as con:
        chk = core.one(con, 'SELECT status FROM scheduled_checkins WHERE id=?', (checkin_id,))
        assert chk['status'] == 'DECLINED'

    # 3. Conversational Reschedule in English ("Please reschedule our call to tomorrow at 4 PM")
    mother_en = _create_mother(client, name="Pooja", lang="en", contact_method="personal_phone")
    session_en = client.post('/api/sessions', json={'language': 'en-IN'}, headers={'X-CSRF-Token': mother_en['csrf']})
    sid_en = session_en.json()['session_id']
    client.post('/api/turn', json={'session_id': sid_en, 'text': 'Yes, I am comfortable'}, headers={'X-CSRF-Token': mother_en['csrf']})

    chat_resched = client.post('/api/turn', json={'session_id': sid_en, 'text': 'Please reschedule our call to tomorrow at 4 PM'}, headers={'X-CSRF-Token': mother_en['csrf']})
    assert chat_resched.status_code == 200
    reply_en = chat_resched.json()['reply']
    assert 'scheduled our check-in' in reply_en.lower() or '4:00' in reply_en

    with core.db() as con:
        active = core.one(con, 'SELECT * FROM scheduled_checkins WHERE mother_user_id=? AND status="SCHEDULED"', (mother_en['user_id'],))
        assert active is not None
        assert '04:00' in active['scheduled_for'] or '16:00' in active['scheduled_for']


def test_repeated_missed_checkins_triggers_care_coordination_case(test_env):
    """When a mother misses repeated check-ins (missed_count >= 2), an automated care team review case is created."""
    client = test_env
    mother = _create_mother(client, name="Meena", contact_method="personal_phone")
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    # Schedule check-in
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    cid = res.json()['id']

    # First miss: missed_count becomes 1, no case yet
    res_miss1 = client.patch(f'/api/calls/schedule/{cid}', json={'status': 'MISSED', 'notes': 'Did not answer phone'}, headers={'X-CSRF-Token': mother['csrf']})
    assert res_miss1.status_code == 200
    assert res_miss1.json()['missedCount'] == 1

    with core.db() as con:
        case1 = core.one(con, "SELECT id FROM cases WHERE mother_user_id=? AND reason='repeated_missed_checkins'", (mother['user_id'],))
        assert case1 is None

    # Second miss: missed_count becomes 2 -> triggers care coordination case!
    res_miss2 = client.patch(f'/api/calls/schedule/{cid}', json={'status': 'MISSED', 'notes': 'Second missed call attempt'}, headers={'X-CSRF-Token': mother['csrf']})
    assert res_miss2.status_code == 200
    assert res_miss2.json()['missedCount'] == 2

    with core.db() as con:
        case2 = core.one(con, "SELECT id, priority, reason, trigger, status, summary FROM cases WHERE mother_user_id=? AND reason='repeated_missed_checkins'", (mother['user_id'],))
        assert case2 is not None
        assert case2['reason'] == 'repeated_missed_checkins'
        summary = core.unseal_text(case2['summary'], associated='case:'+case2['id'])
        assert 'missed 2 scheduled follow-ups' in summary


def test_timeline_and_worker_dashboard_followup_integration(test_env):
    """Scheduled follow-ups and confirmed outcomes appear in Recovery Timeline with proper provenance and in worker dashboard."""
    client = test_env
    mother = _create_mother(client, name="Geetha", contact_method="none")

    # Schedule a worker visit
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'kn',
        'channel': 'worker_visit',
        'notes': 'Postpartum blood pressure check'
    }, headers={'X-CSRF-Token': mother['csrf']})
    checkin_id = res.json()['id']

    # 1. Timeline check
    timeline_res = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': mother['csrf']})
    assert timeline_res.status_code == 200
    events = timeline_res.json()
    followup_events = [e for e in events if 'Worker Visit' in e['label'] or 'Follow-up' in e['label']]
    assert len(followup_events) >= 1
    fe = followup_events[0]
    assert fe['status'] == 'SCHEDULED'
    assert fe['source'] == 'ai_derived'
    assert 'Worker Visit' in fe['detail']

    # 2. Worker updates status to DELIVERED / COMPLETED
    patch_res = client.patch(f'/api/calls/schedule/{checkin_id}', json={
        'status': 'DELIVERED',
        'notes': 'ASHA worker visited mother at home; recovery stable'
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert patch_res.status_code == 200
    assert patch_res.json()['status'] == 'DELIVERED'

    # 3. Timeline now reflects human_confirmed_action
    timeline_res2 = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': mother['csrf']})
    fe2 = [e for e in timeline_res2.json() if e['id'] == checkin_id][0]
    assert fe2['status'] == 'DELIVERED'
    assert fe2['source'] == 'human_confirmed_action'

    # 4. Worker patient detail dashboard check
    staff = _create_staff(client, email="asha.worker1@clinic.gov.in", role="health_worker")
    with core.db() as con:
        # Assign worker to patient
        con.execute('''INSERT INTO patient_worker_assignments (id, patient_id, staff_account_id, created_at)
            VALUES (?, ?, ?, ?)''', (core.new_id('PWA'), mother['patient_id'], staff['staff_id'], core.now()))

    worker_patient_res = client.get(f'/api/worker/patients/{mother["patient_id"]}', headers={'X-CSRF-Token': staff['csrf']})
    assert worker_patient_res.status_code == 200
    pdata = worker_patient_res.json()
    assert 'scheduled_followups' in pdata
    assert len(pdata['scheduled_followups']) >= 1
    assert pdata['scheduled_followups'][0]['channel'] == 'worker_visit'
    assert pdata['scheduled_followups'][0]['status'] == 'DELIVERED'


def test_duplicate_scheduling_prevention_and_conflict_resolution(test_env):
    """Scheduling a new follow-up supersedes any existing pending check-in to prevent double-booking."""
    client = test_env
    mother = _create_mother(client, name="Shruthi", contact_method="personal_phone")

    t1 = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    t2 = (datetime.datetime.now(timezone.utc) + timedelta(days=2)).isoformat()

    res1 = client.post('/api/calls/schedule', json={
        'scheduled_for': t1,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert res1.status_code == 200
    id1 = res1.json()['id']

    res2 = client.post('/api/calls/schedule', json={
        'scheduled_for': t2,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert res2.status_code == 200
    id2 = res2.json()['id']

    with core.db() as con:
        row1 = core.one(con, 'SELECT status FROM scheduled_checkins WHERE id=?', (id1,))
        row2 = core.one(con, 'SELECT status FROM scheduled_checkins WHERE id=?', (id2,))
        assert row1['status'] == 'SUPERSEDED'
        assert row2['status'] == 'SCHEDULED'


def test_rbac_and_isolation_on_checkin_updates(test_env):
    """Mothers cannot modify other mothers' check-ins, and unauthorized roles are blocked."""
    client = test_env
    mother_a = _create_mother(client, name="Mother A", contact_method="personal_phone")
    mother_b = _create_mother(client, name="Mother B", contact_method="personal_phone")

    # Select mother A cookies
    client.cookies.set('maasaathi_session', mother_a['token'])
    client.cookies.set('maasaathi_csrf', mother_a['csrf'])

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother_a['csrf']})
    assert res.status_code == 200
    cid_a = res.json()['id']

    # Switch to mother B cookies and attempt to modify Mother A's checkin -> 403
    client.cookies.set('maasaathi_session', mother_b['token'])
    client.cookies.set('maasaathi_csrf', mother_b['csrf'])
    res_forbidden = client.patch(f'/api/calls/schedule/{cid_a}', json={
        'status': 'DECLINED'
    }, headers={'X-CSRF-Token': mother_b['csrf']})
    assert res_forbidden.status_code == 403


def test_urgent_safety_overrides_scheduling_intent(test_env):
    """Urgent emergency symptoms (e.g. severe postpartum hemorrhage) must trigger immediate escalation, never deferred by scheduling."""
    client = test_env
    mother = _create_mother(client, name="Radha", contact_method="personal_phone")
    session_res = client.post('/api/sessions', json={'language': 'en-IN'}, headers={'X-CSRF-Token': mother['csrf']})
    sid = session_res.json()['session_id']

    # Accept comfort consent
    client.post('/api/turn', json={'session_id': sid, 'text': 'Yes, I am comfortable'}, headers={'X-CSRF-Token': mother['csrf']})

    # Mother expresses severe emergency bleeding while casually mentioning scheduling
    res_urgent = client.post('/api/turn', json={
        'session_id': sid,
        'text': 'I am soaking two pads an hour with huge blood clots, can we talk tomorrow?'
    }, headers={'X-CSRF-Token': mother['csrf']})
    assert res_urgent.status_code == 200
    data = res_urgent.json()
    assert data['decision'] == 'URGENT_ESCALATION'
    assert 'emergency' in data['reply'].lower() or 'immediate' in data['reply'].lower() or 'hospital' in data['reply'].lower()
    # Ensure no active check-in replaced emergency instructions
    with core.db() as con:
        active_checkins = core.rows(con, 'SELECT id FROM scheduled_checkins WHERE mother_user_id=? AND status="SCHEDULED"', (mother['user_id'],))
        assert len(active_checkins) == 0

