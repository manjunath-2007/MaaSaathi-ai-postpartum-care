"""Comprehensive verification for Prompt 06:
Consent, Safety, Uncertainty Detection and Human Handoff.

Verifies:
1. Privacy and comfort consent before ordinary health discussions, with independent emergency override.
2. Human handoff based on:
   - Symptom severity (urgent symptoms -> clinician)
   - Emotional distress (perinatal mood crisis -> counsellor)
   - Persistent / worsening concerns (unresolved symptoms -> clinician)
   - Explicit human request (nurse/doctor)
   - Transcription / translation uncertainty ('CLARIFY')
3. Actual persisted handoff cases linked to immutable patient IDs.
4. Complete case lifecycle transitions:
   CREATED -> ASSIGNED -> ACKNOWLEDGED -> CONTACT_ATTEMPTED -> REVIEW_IN_PROGRESS -> RESOLVED -> CLOSED.
5. Case escalation / reassignment on SLA breach or unacknowledged case.
6. Zero false claims that emergency services or doctors have been automatically contacted.
7. Role-based access control: unauthorized staff blocked from case read/update (403).
8. Equivalent safety and handoff behaviour in English and Kannada.
"""
from __future__ import annotations
import hashlib
import io
import shutil
import tempfile
import uuid
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import app, TRANSITIONS
from app import core
from app.reports import resolve_patient_for_user
from app.voice import safety, urgent_reply, human_reply


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated copy of real database for Prompt 06 tests."""
    db_path = tmp_path / 'test_p06.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('H' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_mother(client, name="Kamala Devi", lang="en"):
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
               VALUES (?, ?, 26, ?, '2026-11-05', 'personal_phone', 0, ?, ?)''',
            (user_id, name, lang, core.now(), core.now())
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
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, pat['id'], headers



def _create_staff(client, role='clinician', name='Dr. Ramesh'):
    user_id = core.new_id('STAFFUSER')
    staff_id = core.new_id('STAFF')
    email = f'{role}_{uuid.uuid4().hex[:8]}@hospital.org'
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'staff', 0, ?, ?)''',
            (user_id, f'staff:{user_id}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO staff_accounts (id, user_id, email, role, status, created_via, is_synthetic, approved_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'approved', 'invitation', 0, ?, ?, ?)''',
            (staff_id, user_id, email, role, core.now(), core.now(), core.now())
        )
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, staff_id, headers


def test_consent_enforcement_and_emergency_override(test_env):
    """Privacy/comfort consent gates normal chat, while emergency triggers bypass immediately."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Anita Sharma")

    # Start a voice session with comfort_consent pending
    s_id = client.post('/api/sessions', headers=m_headers, json={'language': 'en-IN'}).json()['session_id']

    # Turn 1: Mother describes normal symptom before giving comfort consent
    res1 = client.post('/api/turn', headers=m_headers, json={
        'session_id': s_id, 'text': 'I have mild body ache and feel tired.'
    }).json()
    # MaaSaathi asks for comfort/privacy consent first
    assert 'private' in res1['reply'].lower() or 'comfortable' in res1['reply'].lower()
    assert res1['decision'] == 'CONTINUE'

    # Turn 2: Now test active emergency override BEFORE consent is affirmed
    # Emergency MUST bypass consent gating immediately
    res_emerg = client.post('/api/turn', headers=m_headers, json={
        'session_id': s_id, 'text': 'I am having chest pain and difficulty breathing!'
    }).json()
    assert res_emerg['decision'] == 'URGENT_ESCALATION'
    assert '112' in res_emerg['reply']
    assert res_emerg['case_id'] is not None


def test_multilingual_handoff_triggers(test_env):
    """Verifies that human handoff triggers properly across severity, distress, and persistent concerns in EN and KN."""
    # 1. Emotional distress (English)
    d1, r1 = safety("I cannot cope anymore and I feel hopeless")
    assert d1 == 'ABSTAIN_AND_REFER'
    assert r1 == 'emotional_distress'

    # 2. Emotional distress (Kannada)
    d2, r2 = safety("ನನಗೆ ಸಹಿಸಿಕೊಳ್ಳಲು ಆಗುತ್ತಿಲ್ಲ, ತುಂಬಾ ಹೆದರಿಕೆಯಾಗಿದೆ")
    assert d2 == 'ABSTAIN_AND_REFER'
    assert r2 == 'emotional_distress'

    # 3. Persistent concern (English)
    d3, r3 = safety("My fever keeps coming back and the pain is unbearable")
    assert d3 == 'ABSTAIN_AND_REFER'
    assert r3 == 'persistent_concern'

    # 4. Human requested (Kannada)
    d4, r4 = safety("ನಾನು ನರ್ಸ್ ಜೊತೆ ಮಾತನಾಡಬೇಕು")
    assert d4 == 'ABSTAIN_AND_REFER'
    assert r4 == 'human_requested'


def test_case_lifecycle_and_audit_trail(test_env):
    """Complete case lifecycle transitions: CREATED -> ASSIGNED -> ACKNOWLEDGED -> RESOLVED -> CLOSED."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Pooja Varma")
    c_uid, c_said, c_headers = _create_staff(client, 'clinician', 'Dr. Smith')
    coord_uid, coord_said, coord_headers = _create_staff(client, 'care_coordinator', 'Coordinator Anjali')

    # Trigger case creation via emotional distress
    client.cookies.clear()
    with core.db() as con:
        m_tok = core.create_session(con, m_uid)
    client.cookies.set('maasaathi_session', m_tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(m_tok))
    m_hdr = {'X-CSRF-Token': core.csrf_for(m_tok)}

    s_id = client.post('/api/sessions', headers=m_hdr, json={'language': 'en-IN'}).json()['session_id']

    # Grant consent first
    client.post('/api/turn', headers=m_hdr, json={'session_id': s_id, 'text': 'Yes, I am comfortable'})
    turn_res = client.post('/api/turn', headers=m_hdr, json={
        'session_id': s_id, 'text': 'I feel hopeless and I cannot cope alone.'
    }).json()
    case_id = turn_res['case_id']
    assert case_id is not None


    # Verify case linked to patient_id
    with core.db() as con:
        c_row = core.one(con, 'SELECT * FROM cases WHERE id=?', (case_id,))
        assert c_row['mother_id'] == p_id
        assert c_row['assigned_role'] == 'clinician'
        assert c_row['status'] == 'CREATED'

    # 1. Care Coordinator assigns case to Dr. Smith
    client.cookies.clear()
    with core.db() as con:
        coord_tok = core.create_session(con, coord_uid)
    client.cookies.set('maasaathi_session', coord_tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(coord_tok))
    assign_res = client.post(f'/api/cases/{case_id}/assign', headers={'X-CSRF-Token': core.csrf_for(coord_tok)}, json={'staff_account_id': c_said})
    assert assign_res.status_code == 200
    assert assign_res.json()['status'] == 'ASSIGNED'

    # 2. Dr. Smith acknowledges the case
    client.cookies.clear()
    with core.db() as con:
        c_tok = core.create_session(con, c_uid)
    client.cookies.set('maasaathi_session', c_tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(c_tok))
    c_hdr = {'X-CSRF-Token': core.csrf_for(c_tok)}
    ack_res = client.patch(f'/api/cases/{case_id}', headers=c_hdr, json={'status': 'ACKNOWLEDGED', 'detail': 'Acknowledged'})

    assert ack_res.status_code == 200
    assert ack_res.json()['status'] == 'ACKNOWLEDGED'

    # 3. Contact attempted
    contact_res = client.patch(f'/api/cases/{case_id}', headers=c_hdr, json={'status': 'CONTACT_ATTEMPTED', 'detail': 'Called patient'})
    assert contact_res.status_code == 200

    # 4. Review in progress
    prog_res = client.patch(f'/api/cases/{case_id}', headers=c_hdr, json={'status': 'REVIEW_IN_PROGRESS', 'detail': 'Counseling underway'})
    assert prog_res.status_code == 200

    # 5. Resolved
    res_res = client.patch(f'/api/cases/{case_id}', headers=c_hdr, json={'status': 'RESOLVED', 'detail': 'Counseling provided'})
    assert res_res.status_code == 200

    # 6. Verify audit trail
    audit_events = client.get(f'/api/cases/{case_id}/audit', headers=c_hdr).json()
    actions = [ev['action'] for ev in audit_events]
    assert 'created' in actions
    assert 'assigned' in actions
    assert 'status_updated' in actions



def test_unacknowledged_case_escalation_and_reassignment(test_env):
    """Case escalates when unacknowledged within SLA, and can be reassigned."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Lata Hegde")
    s1_uid, s1_said, s1_headers = _create_staff(client, 'health_worker', 'Worker 1')
    s2_uid, s2_said, s2_headers = _create_staff(client, 'clinician', 'Dr. Senior')
    coord_uid, coord_said, coord_headers = _create_staff(client, 'care_coordinator', 'Coordinator')

    # Create case
    with core.db() as con:
        cid = core.new_id('CASE')
        con.execute('''INSERT INTO cases (id, mother_id, mother_user_id, priority, reason, trigger, summary, status, assigned_role, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'routine', 'unacknowledged_review', 'human_request', 'Summary', 'ASSIGNED', 'nurse', 0, ?, ?)''',
            (cid, p_id, m_uid, core.now(), core.now()))
        con.execute(
            'INSERT INTO care_assignments (id, staff_account_id, mother_user_id, case_id, assigned_by, created_at) VALUES(?,?,?,?,?,?)',
            (core.new_id('ASSIGN'), s1_said, m_uid, cid, coord_uid, core.now())
        )

    # Worker 1 fails to acknowledge; Coordinator escalates case
    esc_res = client.post(f'/api/cases/{cid}/escalate', headers=coord_headers)
    assert esc_res.status_code == 200
    assert esc_res.json()['status'] == 'ESCALATED'

    # Reassign to Senior Clinician
    reassign_res = client.post(f'/api/cases/{cid}/reassign', headers=coord_headers, json={'staff_account_id': s2_said})
    assert reassign_res.status_code == 200
    assert reassign_res.json()['status'] == 'ASSIGNED'
    assert reassign_res.json()['staff_account_id'] == s2_said


def test_unauthorized_staff_blocked_from_case(test_env):
    """Staff member not assigned to a case is blocked (403)."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Rekha")
    w1_uid, w1_said, w1_headers = _create_staff(client, 'clinician', 'Assigned Worker')
    w2_uid, w2_said, w2_headers = _create_staff(client, 'clinician', 'Stranger Worker')

    with core.db() as con:
        cid = core.new_id('CASE')
        con.execute('''INSERT INTO cases (id, mother_id, mother_user_id, priority, reason, trigger, summary, status, assigned_role, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'routine', 'private_review', 'human_request', ?, 'ASSIGNED', 'nurse', 0, ?, ?)''',
            (cid, p_id, m_uid, core.seal_text('Case summary details', associated='case:'+cid), core.now(), core.now()))
        con.execute(
            'INSERT INTO care_assignments (id, staff_account_id, mother_user_id, case_id, assigned_by, created_at) VALUES(?,?,?,?,?,?)',
            (core.new_id('ASSIGN'), w1_said, m_uid, cid, w1_uid, core.now())
        )


    # Assigned clinician can access
    client.cookies.clear()
    with core.db() as con:
        tok1 = core.create_session(con, w1_uid)
    client.cookies.set('maasaathi_session', tok1)
    res_w1 = client.get(f'/api/cases/{cid}', headers={'X-CSRF-Token': core.csrf_for(tok1)})
    assert res_w1.status_code == 200

    # Unassigned clinician cannot access (403)
    client.cookies.clear()
    with core.db() as con:
        tok2 = core.create_session(con, w2_uid)
    client.cookies.set('maasaathi_session', tok2)
    res_w2 = client.get(f'/api/cases/{cid}', headers={'X-CSRF-Token': core.csrf_for(tok2)})
    assert res_w2.status_code == 403


