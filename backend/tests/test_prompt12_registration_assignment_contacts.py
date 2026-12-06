"""Prompt 12 verification: Urban & ASHA-assisted registration, contact normalization, assignment, staff contacts, and assisted browser voice."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import uuid
import pytest
from fastapi.testclient import TestClient
from app import core
from app.core import db, one, rows
from app.main import app


@pytest.fixture
def p12_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'p12_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('P' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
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
        'name': name,
        'email': email,
        'password': 'MotherPass123!',
        'remember_me': True,
    })
    assert r.status_code == 200, r.text
    return {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}


def test_urban_mother_registration_normalization_and_consent_withdrawal(p12_env):
    client = p12_env
    h = _signup_mother(client, 'urban.mother@example.com', 'Riya Menon')

    # Invalid mobile rejected
    bad = client.post('/api/mothers/profile', headers=h, json={
        'name': 'Riya Menon', 'age': 28, 'preferred_language': 'en',
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '12345', 'ai_consent': True,
    })
    assert bad.status_code == 422

    # Valid Indian numbers normalized consistently and marked user_provided (not OTP verified)
    ok = client.post('/api/mothers/profile', headers=h, json={
        'name': 'Riya Menon', 'age': 28, 'preferred_language': 'en',
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '98765 43210', 'alt_phone': '09123456789',
        'contact_ownership': 'personal', 'preferred_contact_time': 'evening',
        'locality': 'Jayanagar', 'followup_consent': True, 'ai_consent': True,
    })
    assert ok.status_code == 200, ok.text
    prof = ok.json()
    assert prof['phone'] == '+919876543210'
    assert prof['altPhone'] == '+919123456789'
    assert prof['phoneVerificationStatus'] == 'user_provided'
    assert prof['contactOwnership'] == 'personal'
    assert prof['preferredContactTime'] == 'evening'
    assert prof['locality'] == 'Jayanagar'
    assert prof['consent']['followupContact'] is True

    # Schedule a check-in, then withdraw followup_contact consent -> auto-declined
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    chk = client.post('/api/calls/schedule', headers=h, json={'scheduled_for': future, 'language': 'en'})
    assert chk.status_code == 200
    chk_id = chk.json()['id']

    w = client.post('/api/mothers/consents', headers=h, json={'consent_type': 'voice_call', 'granted': False})
    assert w.status_code == 200
    with db() as con:
        row = one(con, 'SELECT status FROM scheduled_checkins WHERE id=?', (chk_id,))
        assert row['status'] == 'DECLINED'


def test_asha_assisted_registration_no_phone_and_contact_updates(p12_env):
    asha_client = TestClient(app)
    asha_sid, asha_h = _make_staff(asha_client, 'health_worker', 'ASHA Geetha')

    # 1. No-phone, no-email mother registration succeeds with immutable PATIENT ID
    r_none = asha_client.post('/api/worker/patients', headers=asha_h, json={
        'full_name': 'Savita Bai',
        'age': 24,
        'preferred_language': 'kn',
        'contact_method': 'none',
        'locality': 'Nanjangud',
        'consent_granted': True,
        'consent_basis': 'in_person_verbal',
    })
    assert r_none.status_code == 200, r_none.text
    pat_id = r_none.json()['id']
    assert pat_id.startswith('PATIENT-')
    assert r_none.json()['followup_method'] == 'worker_visit'

    # 2. Trusted-person registration with relationship and purpose
    r_tp = asha_client.post('/api/worker/patients', headers=asha_h, json={
        'full_name': 'Gowriamma',
        'age': 23,
        'preferred_language': 'kn',
        'contact_method': 'contact_person',
        'contact_phone': '9988776655',
        'contact_ownership': 'trusted_person',
        'contact_person_name': 'Latha',
        'contact_person_relationship': 'Sister',
        'contact_person_purpose': 'Home visit scheduling only',
        'preferred_contact_time': 'afternoon',
        'locality': 'Nanjangud',
        'consent_granted': True,
    })
    assert r_tp.status_code == 200, r_tp.text
    detail_tp = asha_client.get(f"/api/worker/patients/{r_tp.json()['id']}", headers=asha_h).json()
    assert detail_tp['contact_phone'] == '+919988776655'
    assert detail_tp['contact_person_relationship'] == 'Sister'
    assert detail_tp['contact_person_purpose'] == 'Home visit scheduling only'
    assert detail_tp['phone_verification_status'] == 'user_provided'

    # 3. ASHA updates Savita Bai's contact details to shared family phone
    upd = asha_client.patch(f'/api/worker/patients/{pat_id}/contact', headers=asha_h, json={
        'contact_method': 'shared_phone',
        'contact_phone': '9123456789',
        'contact_ownership': 'shared_family',
        'preferred_contact_time': 'morning',
        'locality': 'Nanjangud',
    })
    assert upd.status_code == 200
    assert upd.json()['contact_phone'] == '+919123456789'


def test_asha_assignment_locality_privacy_and_assisted_voice_session(p12_env):
    # Setup two ASHA workers in different localities + 1 coordinator
    asha_jaya = TestClient(app)
    jaya_sid, jaya_h = _make_staff(asha_jaya, 'health_worker', 'ASHA Rekha')
    assert asha_jaya.put('/api/staff/me/contact', headers=jaya_h, json={
        'full_name': 'ASHA Rekha', 'locality': 'Jayanagar', 'availability_status': 'available', 'work_phone': '9900112233'
    }).status_code == 200

    asha_heb = TestClient(app)
    heb_sid, heb_h = _make_staff(asha_heb, 'health_worker', 'ASHA Suma')
    assert asha_heb.put('/api/staff/me/contact', headers=heb_h, json={
        'full_name': 'ASHA Suma', 'locality': 'Hebbal', 'availability_status': 'available', 'work_phone': '9900445566'
    }).status_code == 200

    coord = TestClient(app)
    _, coord_h = _make_staff(coord, 'care_coordinator', 'Coord Meena')

    # Urban mother in Jayanagar signs up
    m_client = p12_env
    m_h = _signup_mother(m_client, 'anita.jaya@example.com', 'Anita K')
    assert m_client.post('/api/mothers/profile', headers=m_h, json={
        'name': 'Anita K', 'age': 27, 'preferred_language': 'en',
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '9845012345', 'locality': 'Jayanagar', 'ai_consent': True,
    }).status_code == 200

    # Before assignment: eligible workers restricted to Jayanagar AND work_phone is NOT exposed
    elig = m_client.get('/api/workers/eligible').json()
    assert len(elig) == 1
    assert elig[0]['id'] == jaya_sid
    assert elig[0]['work_phone'] is None

    # Mother selects Jayanagar ASHA -> routed through authorized assignment workflow
    sel = m_client.post('/api/mothers/select-worker', headers=m_h, json={'staff_account_id': jaya_sid})
    assert sel.status_code == 200
    assert sel.json()['status'] == 'assigned'

    # After assignment: mother can view her assigned worker's designated work_phone
    assigned = m_client.get('/api/mothers/assigned-worker').json()['assigned']
    assert assigned['id'] == jaya_sid
    assert assigned['work_phone'] == '+919900112233'

    # Duplicate active assignment prevented
    sel2 = m_client.post('/api/mothers/select-worker', headers=m_h, json={'staff_account_id': jaya_sid})
    assert sel2.json()['status'] == 'already_assigned'

    # ASHA Rekha registers a no-phone mother and opens an Assisted Browser Voice Session
    reg = asha_jaya.post('/api/worker/patients', headers=jaya_h, json={
        'full_name': 'Kamala Bai', 'age': 22, 'preferred_language': 'en',
        'contact_method': 'none', 'locality': 'Jayanagar', 'consent_granted': True,
    }).json()
    kamala_id = reg['id']

    # Requires explicit maternal consent & identity confirmation
    bad_assist = asha_jaya.post(f'/api/worker/patients/{kamala_id}/assisted-sessions', headers=jaya_h, json={
        'language': 'en-IN', 'maternal_consent_confirmed': False, 'maternal_identity_confirmed': True,
    })
    assert bad_assist.status_code == 422

    # Unassigned ASHA Suma is blocked (403)
    unauth_assist = asha_heb.post(f'/api/worker/patients/{kamala_id}/assisted-sessions', headers=heb_h, json={
        'language': 'en-IN', 'maternal_consent_confirmed': True, 'maternal_identity_confirmed': True,
    })
    assert unauth_assist.status_code == 403

    # Authorized ASHA Rekha starts assisted voice session for Kamala Bai
    good_assist = asha_jaya.post(f'/api/worker/patients/{kamala_id}/assisted-sessions', headers=jaya_h, json={
        'language': 'en-IN', 'maternal_consent_confirmed': True, 'maternal_identity_confirmed': True,
    })
    assert good_assist.status_code == 200, good_assist.text
    assist_sid = good_assist.json()['session_id']
    assert good_assist.json()['assisted_session'] is True

    # Conduct turns in assisted session (comfort consent + emotional concern)
    t1 = asha_jaya.post('/api/turn', headers=jaya_h, json={'session_id': assist_sid, 'text': 'Yes, I am comfortable.'})
    assert t1.status_code == 200
    t2 = asha_jaya.post('/api/turn', headers=jaya_h, json={'session_id': assist_sid, 'text': 'I feel hopeless and cannot cope anymore.'})
    assert t2.status_code == 200
    assert t2.json()['case_id'] is not None

    # Kamala Bai's Recovery Timeline reflects the assisted session & case, while Anita K's timeline does NOT
    kamala_tl = asha_jaya.get(f'/api/worker/patients/{kamala_id}/timeline', headers=jaya_h).json()
    assert any(ev['label'] == 'MaaSaathi Assisted Conversation' for ev in kamala_tl)
    anita_tl = m_client.get('/api/recovery/timeline').json()
    assert not any(ev['label'] == 'MaaSaathi Assisted Conversation' for ev in anita_tl)

    # Coordinator reassigns Kamala Bai to ASHA Suma -> history preserved, ASHA Rekha loses access
    reass = coord.post(f'/api/worker/patients/{kamala_id}/assign', headers=coord_h, json={'staff_account_id': heb_sid})
    assert reass.status_code == 200
    with db() as con:
        hist = rows(con, 'SELECT staff_account_id, ended_at, revocation_reason FROM patient_worker_assignments WHERE patient_id=? ORDER BY rowid', (kamala_id,))
        assert len(hist) == 2
        assert hist[0]['staff_account_id'] == jaya_sid and hist[0]['ended_at'] is not None
        assert hist[1]['staff_account_id'] == heb_sid and hist[1]['ended_at'] is None
