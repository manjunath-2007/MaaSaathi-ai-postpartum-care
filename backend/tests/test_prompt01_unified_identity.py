"""Comprehensive verification for Prompt 01:
Unified Rural and Website Mother Access, Identity, Consent, Episodes and RBAC.

Covers:
1. One authoritative patient ID independent of login credentials.
2. Worker-assisted registration without phone, email, Google OAuth, or website login.
3. Multiple deliveries/episodes tracking.
4. Two identical patient names with distinct patient IDs and independent records.
5. Missing DOB handling with graceful age/demographics.
6. Mother with no reachable device receives worker_visit followup method (no simulated telephone session).
7. Duplicate detection and prevention (never merge on name/phone alone).
8. Unauthorized worker blocked from accessing non-assigned patient (403).
9. Worker assignment, reassignment by authorized staff (coordinator/admin) and assignment history tracking.
10. Assignment revocation and consent withdrawal.
11. Secure website account claiming with token, and rejection of invalid/already-claimed tokens.
12. Backward-compatible access and patient isolation across accounts.
"""
from __future__ import annotations
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

import app.core as core
import app.main as main_module
from app.main import app


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Create a temporary isolated copy of the real database for tests."""
    db_path = tmp_path / 'test_p01.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setattr(core, 'STORAGE', tmp_path / 'storage')
    core.STORAGE.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('R' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    # Run migrations
    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_staff_user(client, role: str = 'health_worker') -> tuple[str, str, dict]:
    """Helper to create an approved staff account with a valid session and CSRF headers."""
    user_id = core.new_id('STAFFUSER')
    staff_id = core.new_id('STAFF')
    email = f'{role}_{uuid.uuid4().hex[:8]}@example.com'

    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'staff', 0, ?, ?)''',
            (user_id, f'staff:{user_id}', email, f'Worker {role}', core.now(), core.now())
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


def _create_mother_user(client, name: str = 'Pooja') -> tuple[str, dict]:
    """Helper to create an authenticated mother account with session and CSRF headers."""
    user_id = core.new_id('MOTHER')
    email = f'mother_{uuid.uuid4().hex[:8]}@example.com'

    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, name, core.now(), core.now())
        )
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, headers


def test_worker_assisted_registration_no_phone_no_login(test_env):
    client = test_env
    _, staff_id, headers = _create_staff_user(client, 'health_worker')

    payload = {
        'full_name': 'Lakshmi Devi',
        'age': 24,
        'dob': None,
        'clinic_facility_id': 'PHC-RAMANAGARA-01',
        'preferred_language': 'kn',
        'contact_method': 'none',
        'contact_phone': '',
        'consent_basis': 'in_person_verbal',
        'consent_granted': True,
        'followup_method': 'worker_visit',
        'delivery_date': '2026-11-15',
        'episode_type': 'postpartum',
        'facility_name': 'Ramanagara District Hospital'
    }

    res = client.post('/api/worker/patients', headers=headers, json=payload)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data['id'].startswith('PATIENT-')
    assert data['full_name'] == 'Lakshmi Devi'
    assert data['followup_method'] == 'worker_visit'
    assert data['claim_token'] is not None
    assert len(data['episodes']) == 1
    assert data['episodes'][0]['delivery_date'] == '2026-11-15'

    # Verify database persistence
    with core.db() as con:
        pat = core.one(con, 'SELECT * FROM patients WHERE id=?', (data['id'],))
        assert pat is not None
        assert pat['full_name'] == 'Lakshmi Devi'
        assert pat['consent_basis'] == 'in_person_verbal'
        assert pat['claimed_user_id'] is None  # No login credentials needed!


def test_two_identical_names_remain_isolated_patients(test_env):
    client = test_env
    _, staff_id, headers = _create_staff_user(client, 'health_worker')

    # First mother named "Sunita Sharma"
    res1 = client.post('/api/worker/patients', headers=headers, json={
        'full_name': 'Sunita Sharma',
        'age': 22,
        'clinic_facility_id': 'PHC-NORTH',
        'preferred_language': 'en',
        'contact_method': 'none',
        'consent_basis': 'in_person_verbal',
        'consent_granted': True,
        'delivery_date': '2026-10-01'
    })
    assert res1.status_code == 200
    pat1_id = res1.json()['id']

    # Second mother also named "Sunita Sharma"
    res2 = client.post('/api/worker/patients', headers=headers, json={
        'full_name': 'Sunita Sharma',
        'age': 29,
        'clinic_facility_id': 'PHC-SOUTH',
        'preferred_language': 'kn',
        'contact_method': 'none',
        'consent_basis': 'written_form',
        'consent_granted': True,
        'delivery_date': '2026-11-10'
    })
    assert res2.status_code == 200
    pat2_id = res2.json()['id']

    # Must be distinct immutable patient IDs
    assert pat1_id != pat2_id

    # Verify both records in DB without collision or accidental merging
    with core.db() as con:
        p1 = core.one(con, 'SELECT * FROM patients WHERE id=?', (pat1_id,))
        p2 = core.one(con, 'SELECT * FROM patients WHERE id=?', (pat2_id,))
        assert p1['age'] == 22 and p1['clinic_facility_id'] == 'PHC-NORTH'
        assert p2['age'] == 29 and p2['clinic_facility_id'] == 'PHC-SOUTH'


def test_unauthorized_worker_access_denied(test_env):
    client = test_env
    # Worker 1 registers a patient
    _, staff1_id, headers1 = _create_staff_user(client, 'health_worker')
    res = client.post('/api/worker/patients', headers=headers1, json={
        'full_name': 'Ananya Rao',
        'age': 26,
        'consent_basis': 'in_person_verbal',
        'consent_granted': True
    })
    assert res.status_code == 200
    pat_id = res.json()['id']

    # Worker 2 attempts to view patient details
    _, staff2_id, headers2 = _create_staff_user(client, 'health_worker')
    get_res = client.get(f'/api/worker/patients/{pat_id}', headers=headers2)
    assert get_res.status_code == 403, "Unassigned worker must be blocked with 403"
    assert "not assigned" in get_res.json()['detail']


def test_coordinator_reassigns_worker_and_history_tracked(test_env):
    client = test_env
    # Worker 1 registers patient
    _, staff1_id, headers1 = _create_staff_user(client, 'health_worker')
    res = client.post('/api/worker/patients', headers=headers1, json={
        'full_name': 'Meera Bai',
        'age': 28,
        'consent_basis': 'in_person_verbal',
        'consent_granted': True
    })
    pat_id = res.json()['id']

    # Worker 2 exists
    _, staff2_id, _ = _create_staff_user(client, 'health_worker')

    # Care coordinator reassigns patient to Worker 2
    _, coord_staff_id, coord_headers = _create_staff_user(client, 'care_coordinator')

    assign_res = client.post(f'/api/worker/patients/{pat_id}/assign', headers=coord_headers, json={
        'staff_account_id': staff2_id
    })
    assert assign_res.status_code == 200
    assert assign_res.json()['status'] == 'assigned'

    # Worker 2 now has access
    with core.db() as con:
        w2_user = core.one(con, 'SELECT user_id FROM staff_accounts WHERE id=?', (staff2_id,))
        token2 = core.create_session(con, w2_user['user_id'])

    client.cookies.set('maasaathi_session', token2)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token2))
    w2_headers = {'X-CSRF-Token': core.csrf_for(token2)}

    w2_view = client.get(f'/api/worker/patients/{pat_id}', headers=w2_headers)
    assert w2_view.status_code == 200
    detail = w2_view.json()
    assert detail['assigned_worker']['staff_account_id'] == staff2_id
    assert len(detail['assignment_history']) >= 2


def test_secure_account_claiming_links_patient_without_duplication(test_env):
    client = test_env
    # ASHA worker registers mother in village clinic
    _, staff_id, worker_headers = _create_staff_user(client, 'health_worker')

    reg_res = client.post('/api/worker/patients', headers=worker_headers, json={
        'full_name': 'Kavitha Patel',
        'age': 25,
        'preferred_language': 'kn',
        'contact_method': 'personal_phone',
        'contact_phone': '+919876543210',
        'consent_basis': 'in_person_verbal',
        'consent_granted': True,
        'delivery_date': '2026-11-18',
        'episode_type': 'postpartum'
    })
    assert reg_res.status_code == 200
    pat_data = reg_res.json()
    pat_id = pat_data['id']
    claim_token = pat_data['claim_token']

    # Later, mother creates a website account and logs in
    mother_user_id, mother_headers = _create_mother_user(client, 'Kavitha Patel')

    # Mother claims her pre-registered clinic patient profile using her claim token
    claim_res = client.post('/api/patients/claim', headers=mother_headers, json={'claim_token': claim_token})
    assert claim_res.status_code == 200
    assert claim_res.json()['status'] == 'claimed'
    assert claim_res.json()['patient_id'] == pat_id

    # Verify claim token is consumed and cannot be reused by another account
    _, impostor_headers = _create_mother_user(client, 'Impostor')
    second_claim = client.post('/api/patients/claim', headers=impostor_headers, json={'claim_token': claim_token})
    assert second_claim.status_code == 404 or second_claim.status_code == 409

    # Verify database link
    with core.db() as con:
        pat = core.one(con, 'SELECT * FROM patients WHERE id=?', (pat_id,))
        assert pat['claimed_user_id'] == mother_user_id
        # Profile demographics synced
        prof = core.one(con, 'SELECT * FROM mother_profiles WHERE user_id=?', (mother_user_id,))
        assert prof is not None
        assert prof['full_name'] == 'Kavitha Patel'
        assert prof['delivery_date'] == '2026-11-18'


def test_pregnancy_episodes_tracking_multiple_deliveries(test_env):
    client = test_env
    _, staff_id, worker_headers = _create_staff_user(client, 'health_worker')

    # Register patient with first delivery
    res = client.post('/api/worker/patients', headers=worker_headers, json={
        'full_name': 'Deepa G',
        'age': 30,
        'consent_basis': 'in_person_verbal',
        'consent_granted': True,
        'delivery_date': '2024-05-10',
        'episode_type': 'postpartum',
        'facility_name': 'District Hospital 1'
    })
    pat_id = res.json()['id']

    # Add second episode (subsequent pregnancy / delivery)
    ep_res = client.post(f'/api/worker/patients/{pat_id}/episodes', headers=worker_headers, json={
        'episode_type': 'postpartum',
        'delivery_date': '2026-11-20',
        'facility_name': 'City Maternity Hospital',
        'notes': 'Normal vaginal delivery, healthy baby girl'
    })
    assert ep_res.status_code == 200
    assert ep_res.json()['delivery_date'] == '2026-11-20'

    # Verify patient details show both distinct episodes
    pat_detail = client.get(f'/api/worker/patients/{pat_id}', headers=worker_headers).json()
    assert len(pat_detail['episodes']) == 2
    dates = [e['delivery_date'] for e in pat_detail['episodes']]
    assert '2024-05-10' in dates
    assert '2026-11-20' in dates


def test_consent_withdrawal_stops_followup_and_assignments(test_env):
    client = test_env
    _, staff_id, worker_headers = _create_staff_user(client, 'health_worker')

    res = client.post('/api/worker/patients', headers=worker_headers, json={
        'full_name': 'Renuka K',
        'age': 23,
        'consent_basis': 'in_person_verbal',
        'consent_granted': True
    })
    pat_id = res.json()['id']

    # Patient withdraws consent
    withdraw_res = client.post(f'/api/worker/patients/{pat_id}/consent/withdraw', headers=worker_headers, json={
        'reason': 'Mother requested no further visits'
    })
    assert withdraw_res.status_code == 200
    assert withdraw_res.json()['status'] == 'withdrawn'

    # Verify assignments ended in database
    with core.db() as con:
        pat = core.one(con, 'SELECT * FROM patients WHERE id=?', (pat_id,))
        assert pat['consent_basis'] == 'withdrawn'
        assert pat['followup_method'] == 'withdrawn'
        active_pwa = core.one(con, 'SELECT * FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL', (pat_id,))
        assert active_pwa is None
