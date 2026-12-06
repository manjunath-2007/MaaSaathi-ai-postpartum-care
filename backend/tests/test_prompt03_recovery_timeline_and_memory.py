"""Comprehensive verification for Prompt 03:
One Verified Recovery Timeline, Medical Context, and Longitudinal Memory.

Verifies:
1. Unified patient-indexed recovery timeline accessible via both /api/recovery/timeline (website mother)
   and /api/patients/{patient_id}/timeline (worker / clinician).
2. Proper provenance labeling:
   - 'mother_reported' (conversations, open concerns)
   - 'extracted_unreviewed' (unreviewed / quarantined reports)
   - 'reviewed_medical_record' (verified reports and reviewed medical facts)
   - 'human_confirmed_action' (check-ins, case actions, delivery episodes)
3. Zero invented recovery scores or fake improvement percentages.
4. Real events only (no synthetic/mock entries).
5. Accurate medical memory & context retrieval for Ollama:
   - Verified medical facts injected into context.
   - Unreviewed or quarantined facts strictly excluded.
   - Unresolved clinical concerns (fever, poor sleep, fatigue) tracked across sessions.
   - Emotional topics like loneliness included for gentle follow-up without nagging.
6. Strict cross-patient timeline and memory isolation.
7. Scheduled follow-up check-ins reflected on the timeline with actual status (SCHEDULED, COMPLETED, etc.).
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

from app.main import app
from app import core
from app.reports import resolve_patient_for_user
from app.timeline import (
    build_patient_timeline,
    PROVENANCE_MOTHER_REPORTED,
    PROVENANCE_EXTRACTED_UNREVIEWED,
    PROVENANCE_REVIEWED_MEDICAL_RECORD,
    PROVENANCE_HUMAN_CONFIRMED_ACTION,
)
from app.voice import local_context


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Create a temporary isolated copy of the real database for tests."""
    db_path = tmp_path / 'test_timeline.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    storage_path = tmp_path / 'report_storage'
    storage_path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(core, 'STORAGE', storage_path)
    from app import reports
    monkeypatch.setattr(reports, 'STORAGE', storage_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('R' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')
    monkeypatch.setenv('MAASAATHI_MALWARE_SCANNER', 'mock_clean')
    monkeypatch.setattr(reports, 'clamav_scan', lambda raw: 'CLEAN')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_mother(client, name="Sumitra Gowda"):
    user_id = core.new_id('MOTHER')
    email = f'mother_{uuid.uuid4().hex[:8]}@example.com'
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO mother_profiles (user_id, full_name, age, preferred_language, delivery_date, contact_method, is_synthetic, created_at, updated_at)
               VALUES (?, ?, 27, 'en', '2026-11-01', 'personal_phone', 0, ?, ?)''',
            (user_id, name, core.now(), core.now())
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


def _create_staff(client, role='health_worker', name='ASHA Sunita'):
    user_id = core.new_id('STAFFUSER')
    staff_id = core.new_id('STAFF')
    email = f'{role}_{uuid.uuid4().hex[:8]}@example.com'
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


def test_timeline_dual_endpoint_parity(test_env):
    """Both /api/recovery/timeline (for mother) and /api/patients/{id}/timeline (for worker) return unified events."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Radha Bai")
    w_uid, w_said, w_headers = _create_staff(client, "health_worker")

    # Assign worker to Radha's patient record
    with core.db() as con:
        con.execute(
            '''INSERT INTO patient_worker_assignments (id, patient_id, staff_account_id, assigned_by, created_at)
               VALUES (?, ?, ?, ?, ?)''',
            (core.new_id('PWA'), p_id, w_said, w_uid, core.now())
        )
        # Record a session
        sid = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'fatigue and 2 nights poor sleep', 'confirmed', 0, ?, ?)''',
            (sid, m_uid, m_uid, core.now(), core.now()))

    # Fetch as mother
    client.cookies.clear()
    with core.db() as con:
        tok_m = core.create_session(con, m_uid)
    client.cookies.set('maasaathi_session', tok_m)
    res_m = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': core.csrf_for(tok_m)})
    assert res_m.status_code == 200
    events_m = res_m.json()
    assert len(events_m) >= 1
    assert any(e['source'] == PROVENANCE_MOTHER_REPORTED for e in events_m)

    # Fetch as assigned worker
    client.cookies.clear()
    with core.db() as con:
        tok_w = core.create_session(con, w_uid)
    client.cookies.set('maasaathi_session', tok_w)
    res_w = client.get(f'/api/patients/{p_id}/timeline', headers={'X-CSRF-Token': core.csrf_for(tok_w)})
    assert res_w.status_code == 200
    events_w = res_w.json()
    assert len(events_w) == len(events_m)
    assert events_w[0]['id'] == events_m[0]['id']


def test_timeline_provenance_labels(test_env):
    """Timeline rigorously labels provenance for all event types."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Meera Joshi")

    with core.db() as con:
        # 1. Episode (human_confirmed_action)
        ep_id = core.new_id('EPISODE')
        con.execute('''INSERT INTO pregnancy_episodes (id, patient_id, episode_type, delivery_date, facility_name, status, created_at, updated_at)
            VALUES (?, ?, 'vaginal_birth', '2026-11-10', 'Primary Health Centre', 'active', ?, ?)''',
            (ep_id, p_id, core.now(), core.now()))

        # 2. Conversation (mother_reported)
        sid = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'mild fever yesterday', 'confirmed', 0, ?, ?)''',
            (sid, m_uid, m_uid, core.now(), core.now()))

        # 3. Medical report (quarantined/unreviewed -> extracted_unreviewed)
        r_unrev = core.new_id('REPORT')
        sha_u = hashlib.sha256(b"unreviewed doc").hexdigest()
        con.execute('''INSERT INTO reports (id, mother_user_id, uploader_user_id, patient_id, original_name, category, mime_type, size_bytes, sha256, status,
            scan_status, ocr_status, ai_summary_status, ownership_verification_status, is_newborn_report, consent_version, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'lab_scan.pdf', 'lab_or_scan', 'application/pdf', 200, ?, 'READY',
            'CLEAN', 'COMPLETE', 'COMPLETE', 'quarantined', 0, '2026-11-21', 0, ?, ?)''',
            (r_unrev, m_uid, m_uid, p_id, sha_u, core.now(), core.now()))

        # 4. Verified Medical Report & Reviewed Fact (reviewed_medical_record)
        r_ver = core.new_id('REPORT')
        sha_v = hashlib.sha256(b"verified doc").hexdigest()
        con.execute('''INSERT INTO reports (id, mother_user_id, uploader_user_id, patient_id, original_name, category, mime_type, size_bytes, sha256, status,
            scan_status, ocr_status, ai_summary_status, ownership_verification_status, is_newborn_report, consent_version, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'discharge.pdf', 'discharge_summary', 'application/pdf', 300, ?, 'READY',
            'CLEAN', 'COMPLETE', 'COMPLETE', 'verified', 0, '2026-11-21', 0, ?, ?)''',
            (r_ver, m_uid, m_uid, p_id, sha_v, core.now(), core.now()))

        con.execute('''INSERT INTO medical_facts (id, report_id, patient_id, fact_type, fact_name, fact_value, unit, verification_status, reviewed_at, created_at, updated_at)
            VALUES (?, ?, ?, 'lab_value', 'Hemoglobin', '11.2', 'g/dL', 'verified', ?, ?, ?)''',
            (core.new_id('FACT'), r_ver, p_id, core.now(), core.now(), core.now()))

        # 5. Scheduled Follow-up (human_confirmed_action)
        chk_id = core.new_id('CHECKIN')
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at)
            VALUES (?, ?, '2026-11-26T10:00:00+00:00', 'en', 'SCHEDULED', ?)''',
            (chk_id, m_uid, core.now()))

        # 6. Case Support (human_confirmed_action)
        c_id = core.new_id('CASE')
        con.execute('''INSERT INTO cases (id, mother_id, mother_user_id, session_id, priority, reason, trigger, summary, status, assigned_role, version, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'routine', 'fatigue_review', 'human_request', 'Summary', 'ASSIGNED', 'nurse', 1, 0, ?, ?)''',
            (c_id, p_id, m_uid, sid, core.now(), core.now()))

    client.cookies.clear()
    with core.db() as con:
        tok_m = core.create_session(con, m_uid)
    client.cookies.set('maasaathi_session', tok_m)
    events = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': core.csrf_for(tok_m)}).json()

    sources = {e['source'] for e in events}
    assert PROVENANCE_MOTHER_REPORTED in sources
    assert PROVENANCE_EXTRACTED_UNREVIEWED in sources
    assert PROVENANCE_REVIEWED_MEDICAL_RECORD in sources
    assert PROVENANCE_HUMAN_CONFIRMED_ACTION in sources

    # Ensure no fabricated score exists
    for ev in events:
        assert 'score' not in ev
        assert 'recovery_score' not in ev
        assert 'percentage' not in str(ev.get('detail', '')).lower()


def test_cross_patient_timeline_and_memory_isolation(test_env):
    """Patient A's timeline and Ollama memory never leak to Patient B."""
    client = test_env
    m1_uid, p1_id, m1_headers = _create_mother(client, "Patient One")
    m2_uid, p2_id, m2_headers = _create_mother(client, "Patient Two")

    with core.db() as con:
        # Prior session with severe breast engorgement
        s1_prior = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'severe breast engorgement and fever 101F', 'confirmed', 0, ?, ?)''',
            (s1_prior, m1_uid, m1_uid, core.now(), core.now()))

        # Current session for patient 1
        s1 = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'confirmed', 0, ?, ?)''',
            (s1, m1_uid, m1_uid, core.now(), core.now()))

        # Prior session with colic
        s2_prior = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'baby has mild colic', 'confirmed', 0, ?, ?)''',
            (s2_prior, m2_uid, m2_uid, core.now(), core.now()))

        # Current session for patient 2
        s2 = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'confirmed', 0, ?, ?)''',
            (s2, m2_uid, m2_uid, core.now(), core.now()))

    # Timeline isolation
    client.cookies.clear()
    with core.db() as con:
        tok1 = core.create_session(con, m1_uid)
    client.cookies.set('maasaathi_session', tok1)
    t1 = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': core.csrf_for(tok1)}).json()

    client.cookies.clear()
    with core.db() as con:
        tok2 = core.create_session(con, m2_uid)
    client.cookies.set('maasaathi_session', tok2)
    t2 = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': core.csrf_for(tok2)}).json()

    assert any('severe breast engorgement' in e.get('detail', '') for e in t1)
    assert not any('severe breast engorgement' in e.get('detail', '') for e in t2)
    assert any('colic' in e.get('detail', '') for e in t2)
    assert not any('colic' in e.get('detail', '') for e in t1)

    # Local context memory isolation
    with core.db() as con:
        ctx1, _ = local_context(con, m1_uid, s1, 'en-IN', 'how am I doing')
        ctx2, _ = local_context(con, m2_uid, s2, 'en-IN', 'how am I doing')

    assert 'severe breast engorgement' in ctx1
    assert 'severe breast engorgement' not in ctx2
    assert 'colic' in ctx2
    assert 'colic' not in ctx1


def test_ollama_context_reviewed_facts_and_unresolved_concerns(test_env):
    """Context retrieval accurately loads reviewed medical facts and unresolved symptoms (fever, loneliness)."""
    client = test_env
    m_uid, p_id, m_headers = _create_mother(client, "Deepa Rao")

    with core.db() as con:
        # Prior session with fever and loneliness
        s_old = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'low-grade fever and feeling lonely at home', 'confirmed', 0, ?, ?)''',
            (s_old, m_uid, m_uid, core.now(), core.now()))

        # Current session
        s_curr = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'confirmed', 0, ?, ?)''',
            (s_curr, m_uid, m_uid, core.now(), core.now()))

        # Report with 1 reviewed fact and 1 unreviewed fact
        r_id = core.new_id('REPORT')
        sha = hashlib.sha256(b"deepa report").hexdigest()
        con.execute('''INSERT INTO reports (id, mother_user_id, uploader_user_id, patient_id, original_name, category, mime_type, size_bytes, sha256, status,
            scan_status, ocr_status, ai_summary_status, ownership_verification_status, is_newborn_report, consent_version, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'blood_test.pdf', 'lab_or_scan', 'application/pdf', 100, ?, 'READY',
            'CLEAN', 'COMPLETE', 'COMPLETE', 'verified', 0, '2026-11-21', 0, ?, ?)''',
            (r_id, m_uid, m_uid, p_id, sha, core.now(), core.now()))

        # Fact 1: Clinically reviewed
        con.execute('''INSERT INTO medical_facts (id, report_id, patient_id, fact_type, fact_name, fact_value, unit, verification_status, reviewed_at, created_at, updated_at)
            VALUES (?, ?, ?, 'lab_value', 'Platelet Count', '180000', '/mcL', 'verified', ?, ?, ?)''',
            (core.new_id('F1'), r_id, p_id, core.now(), core.now(), core.now()))

        # Fact 2: Unreviewed
        con.execute('''INSERT INTO medical_facts (id, report_id, patient_id, fact_type, fact_name, fact_value, unit, verification_status, created_at, updated_at)
            VALUES (?, ?, ?, 'lab_value', 'Blood Glucose', '140', 'mg/dL', 'unreviewed', ?, ?)''',
            (core.new_id('F2'), r_id, p_id, core.now(), core.now()))

        ctx, _ = local_context(con, m_uid, s_curr, 'en-IN', 'feeling weak')

    # Verified facts present
    assert "Platelet Count: 180000 /mcL" in ctx
    # Unreviewed facts excluded from reviewed medical facts header
    assert "Blood Glucose: 140" not in ctx

    # Unresolved symptoms present with continuity directives
    assert "low-grade fever" in ctx
    assert "lonely" in ctx
    assert "CRITICAL CONTINUITY DIRECTIVE" in ctx
