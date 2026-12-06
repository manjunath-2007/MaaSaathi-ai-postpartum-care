"""Prompt 14 & Prompt 12-hardening verification: locality, capacity, separate consents, sync, immediate revocation, PSTN discontinued, 6-month browser calling."""
from __future__ import annotations
from pathlib import Path
import shutil
import uuid
import pytest
from fastapi.testclient import TestClient
from app import core
from app.core import db, one, rows
from app.main import app


@pytest.fixture
def p14_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'p14_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('Q' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    monkeypatch.delenv('PSTN_PROVIDER', raising=False)
    monkeypatch.delenv('EXOTEL_ACCOUNT_SID', raising=False)
    monkeypatch.delenv('TWILIO_ACCOUNT_SID', raising=False)
    monkeypatch.delenv('PLIVO_AUTH_ID', raising=False)
    with TestClient(app) as client:
        yield client


def _make_staff(client: TestClient, role: str, name: str):
    uid = core.new_id('STAFFUSER')
    sid = core.new_id('STAFF')
    email = f'{role}_{uuid.uuid4().hex[:8]}@clinic.org'
    with db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'staff', 0, ?, ?)''',
            (uid, f'staff:{uid}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO staff_accounts (id, user_id, email, role, status, created_via, is_synthetic, approved_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'approved', 'invitation', 0, ?, ?, ?)''',
            (sid, uid, email, role, core.now(), core.now(), core.now())
        )
        tok = core.create_session(con, uid)
    client.cookies.set('maasaathi_session', tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(tok))
    return sid, {'X-CSRF-Token': core.csrf_for(tok)}


def _signup_mother(client: TestClient, email: str, name: str):
    r = client.post('/api/auth/mother/signup', json={
        'name': name, 'email': email, 'password': 'MotherPass123!', 'remember_me': True,
    })
    assert r.status_code == 200, r.text
    return {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}


def test_prompt12_hardening_locality_capacity_sync_and_revocation(p14_env):
    w1_client = TestClient(app)
    w1_sid, w1_h = _make_staff(w1_client, 'health_worker', 'ASHA Jaya')
    w1_client.put('/api/staff/me/contact', headers=w1_h, json={
        'full_name': 'ASHA Jaya', 'locality': 'Jayanagar', 'availability_status': 'available', 'work_phone': '9900112233'
    })

    w2_client = TestClient(app)
    w2_sid, w2_h = _make_staff(w2_client, 'health_worker', 'ASHA Hebbal')
    w2_client.put('/api/staff/me/contact', headers=w2_h, json={
        'full_name': 'ASHA Hebbal', 'locality': 'Hebbal', 'availability_status': 'available', 'work_phone': '9900445566'
    })

    lact_client = TestClient(app)
    lact_sid, _ = _make_staff(lact_client, 'lactation_professional', 'Lactation Spec')
    coord_client = TestClient(app)
    _, coord_h = _make_staff(coord_client, 'care_coordinator', 'Coord A')

    # 1. Mother without locality does NOT see locality-bound ASHA workers & cannot select Jayanagar ASHA
    m_client = p14_env
    m_h = _signup_mother(m_client, 'noloc@example.com', 'NoLoc Mother')
    m_client.post('/api/mothers/profile', headers=m_h, json={
        'name': 'NoLoc Mother', 'age': 26, 'preferred_language': 'en',
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '9876543210', 'locality': '', 'ai_consent': True,
    })
    elig_no_loc = m_client.get('/api/workers/eligible').json()
    assert all(w['id'] not in (w1_sid, w2_sid) for w in elig_no_loc)
    assert m_client.post('/api/mothers/select-worker', headers=m_h, json={'staff_account_id': w1_sid}).status_code == 422

    # 2. Register mother via ASHA w1, test capacity limit & ineligible role rejection
    pat = w1_client.post('/api/worker/patients', headers=w1_h, json={
        'full_name': 'Sita Devi', 'age': 24, 'preferred_language': 'en',
        'contact_method': 'personal_phone', 'contact_phone': '9811122233',
        'locality': 'Jayanagar', 'consent_granted': True,
    }).json()
    pat_id = pat['id']
    claim_token = pat['claim_token']

    # Ineligible role rejected (422)
    assert coord_client.post(f'/api/worker/patients/{pat_id}/assign', headers=coord_h, json={'staff_account_id': lact_sid}).status_code == 422

    # Capacity restriction: set w2 max_active_patients=1, assign pat_id to w2, then second patient -> 409
    with db() as con:
        con.execute('UPDATE staff_accounts SET max_active_patients=1 WHERE id=?', (w2_sid,))
    pat2_id = w1_client.post('/api/worker/patients', headers=w1_h, json={
        'full_name': 'Radha Devi', 'age': 25, 'preferred_language': 'en',
        'contact_method': 'none', 'locality': 'Jayanagar', 'consent_granted': True,
    }).json()['id']

    # Open assisted session as w1 before reassignment
    s_res = w1_client.post(f'/api/worker/patients/{pat_id}/assisted-sessions', headers=w1_h, json={
        'language': 'en-IN', 'maternal_consent_confirmed': True, 'maternal_identity_confirmed': True,
    })
    assert s_res.status_code == 200
    assist_sid = s_res.json()['session_id']

    # Reassign pat_id from w1 to w2 -> w1 immediately loses access to patient AND assisted session (403)
    assert coord_client.post(f'/api/worker/patients/{pat_id}/assign', headers=coord_h, json={'staff_account_id': w2_sid}).status_code == 200
    assert w1_client.get(f'/api/worker/patients/{pat_id}', headers=w1_h).status_code == 403
    assert w1_client.post('/api/turn', headers=w1_h, json={'session_id': assist_sid, 'text': 'Yes, comfortable'}).status_code == 403

    # w2 is now at capacity (1), so assigning pat2_id to w2 fails with 409
    assert coord_client.post(f'/api/worker/patients/{pat2_id}/assign', headers=coord_h, json={'staff_account_id': w2_sid}).status_code == 409

    # 3. Separate assisted-session consent: withdrawing assisted_voice_consent blocks assisted sessions
    assert w2_client.post(f'/api/worker/patients/{pat_id}/assisted-consent', headers=w2_h, json={'granted': False}).status_code == 200
    assert w2_client.post(f'/api/worker/patients/{pat_id}/assisted-sessions', headers=w2_h, json={
        'language': 'en-IN', 'maternal_consent_confirmed': True, 'maternal_identity_confirmed': True,
    }).status_code == 403

    # 4. Sync between patients and mother_profiles on claim & worker contact update
    m2_client = TestClient(app)
    m2_h = _signup_mother(m2_client, 'sita.claimed@example.com', 'Sita Devi')
    assert m2_client.post('/api/patients/claim', headers=m2_h, json={'claim_token': claim_token}).status_code == 200
    prof_after_claim = m2_client.get('/api/mothers/profile').json()
    assert prof_after_claim['phone'] == '+919811122233'
    assert prof_after_claim['locality'] == 'Jayanagar'

    assert w2_client.patch(f'/api/worker/patients/{pat_id}/contact', headers=w2_h, json={
        'contact_method': 'shared_phone', 'contact_phone': '9822233344',
        'contact_ownership': 'shared_family', 'preferred_contact_time': 'evening', 'locality': 'Hebbal',
    }).status_code == 200
    prof_after_upd = m2_client.get('/api/mothers/profile').json()
    assert prof_after_upd['phone'] == '+919822233344'
    assert prof_after_upd['locality'] == 'Hebbal'

    # 5. No plaintext phone numbers in audit_log
    with db() as con:
        auds = rows(con, 'SELECT detail FROM audit_log')
        for a in auds:
            for num in ('9876543210', '9900112233', '9900445566', '9811122233', '9822233344'):
                assert num not in (a['detail'] or '')


def test_prompt14_pstn_discontinued_and_six_month_browser_calling(p14_env):
    client = p14_env
    # 1. Automated PSTN calling is intentionally discontinued; no missing-Exotel blockers
    st = client.get('/api/telephony/status').json()
    assert st['pstn_discontinued'] is True
    assert st['browser_calling_enabled'] is True
    assert st['blockers'] == []

    # 2. Independent mother 6-month browser scheduling + due check-ins + completion + Recovery Timeline
    h = _signup_mother(client, 'p14.mother@example.com', 'Asha Rani')
    client.post('/api/mothers/profile', headers=h, json={
        'name': 'Asha Rani', 'age': 28, 'preferred_language': 'en',
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '9876501234', 'locality': 'Indiranagar', 'ai_consent': True, 'followup_consent': True,
    })

    # Separate consent: withdrawing voice_call does NOT block browser ai_support
    client.post('/api/mothers/consents', headers=h, json={'consent_type': 'voice_call', 'granted': False})
    s_res = client.post('/api/sessions', headers=h, json={'language': 'en-IN'})
    assert s_res.status_code == 200

    plan = client.post('/api/calls/schedule-six-months', headers=h, json={'language': 'en', 'preferred_hour': 10})
    assert plan.status_code == 200, plan.text
    assert len(plan.json()['scheduled']) == 8
    assert plan.json()['channel'] == 'browser_checkin'

    due = client.get('/api/browser-calls/due').json()
    assert len(due) == 8
    first_id = due[0]['id']

    comp = client.post(f'/api/browser-calls/{first_id}/complete', headers=h, json={'notes': 'Completed browser voice check-in'})
    assert comp.status_code == 200
    assert comp.json()['status'] == 'COMPLETED'

    tl = client.get('/api/recovery/timeline').json()
    assert any(ev['id'] == first_id and ev['status'] == 'COMPLETED' for ev in tl)

    # 3. ASHA-assisted 6-month scheduling & browser call completion
    asha_client = TestClient(app)
    _, asha_h = _make_staff(asha_client, 'health_worker', 'ASHA Lata')
    pat_id = asha_client.post('/api/worker/patients', headers=asha_h, json={
        'full_name': 'Bhanu Priya', 'age': 23, 'preferred_language': 'kn',
        'contact_method': 'none', 'locality': 'Indiranagar', 'consent_granted': True,
    }).json()['id']

    w_plan = asha_client.post(f'/api/worker/patients/{pat_id}/schedule-six-months', headers=asha_h, json={'language': 'kn'})
    assert w_plan.status_code == 200
    assert len(w_plan.json()['scheduled']) == 8
    w_due = asha_client.get('/api/worker/browser-calls/due', headers=asha_h).json()
    assert len(w_due) == 8
    assert asha_client.post(f"/api/worker/browser-calls/{w_due[0]['id']}/complete", headers=asha_h, json={'notes': 'Completed during assisted home visit'}).status_code == 200
