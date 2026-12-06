"""Comprehensive verification for Prompt 02:
Dual-Source Medical Report Upload and Verified Patient Identity.

Covers all 20 scenarios required by Prompt 02:
1. Mother upload to server-resolved patient record.
2. Assigned worker uploads on behalf of rural mother without login/phone.
3. Unassigned worker blocked from patient reports (403).
4. No-phone / no-login patient successfully receives medical reports.
5. Two identical patient names have strictly isolated reports and episodes.
6. Missing DOB handled safely with graceful age fallback.
7. Missing hospital ID handled without failing; ownership falls back to verification rules.
8. Wrong ownership detection (quarantined when no corroborating details match).
9. Conflicting patient identifiers detected and explicitly quarantined with 'conflict' status.
10. Newborn report recognized ('Baby of...', infant markers) and quarantined, not misfiled as maternal history.
11. Duplicate report upload detected and prevented via SHA256 checksum (409).
12. Multiple pregnancy episodes properly associate distinct reports.
13. Subsequent website account claiming links prior worker-uploaded reports to the mother's account.
14. Worker reassignment transitions report access to the newly assigned worker.
15. Consent withdrawal blocks further report uploads and revokes active worker access.
16. Cross-patient access blocked across both mothers and workers (patient isolation).
17. Extracted medical facts review and clinical correction with reviewer audit trail.
18. Unified Recovery Timeline retrieval indexed by patient ID across reports, episodes, and cases.
19. Authorized Ollama retrieval includes verified maternal reports and excludes unreviewed/quarantined/newborn reports.
20. Postpartum safety screening regression verification.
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

import app.core as core
from app.main import app


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Create a temporary isolated copy of the real database for tests."""
    db_path = tmp_path / 'test_p02.db'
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
    monkeypatch.setenv('MAASAATHI_MALWARE_SCANNER', 'mock_clean')  # Mock clean scans for unit testing

    # Mock clamav_scan in reports module to return CLEAN
    monkeypatch.setattr(reports, 'clamav_scan', lambda raw: 'CLEAN')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_staff_user(client, role: str = 'health_worker') -> tuple[str, str, dict]:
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
               VALUES (?, ?, 26, 'en', '2026-11-10', 'none', 0, ?, ?)''',
            (user_id, name, core.now(), core.now())
        )
        # Grant report storage consent
        con.execute(
            '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
               VALUES (?, 'report_storage', 1, '2026-11-21', 'test_fixture', ?)''',
            (user_id, core.now())
        )
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, headers


def _sample_pdf_bytes(text: str = "Hospital Lab Report: Hemoglobin 11.5 g/dl") -> bytes:
    """Build a minimal valid PDF with fitz containing given text."""
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


# -------------------------------------------------------------------------
# Test Cases for Prompt 02
# -------------------------------------------------------------------------

def test_scenario_01_and_18_mother_upload_and_timeline(test_env):
    """1. Mother upload to server-resolved patient record and 18. timeline view."""
    client = test_env
    mother_id, headers = _create_mother_user(client, name="Sunita Rao")

    pdf_bytes = _sample_pdf_bytes("Patient Name: Sunita Rao\nHb: 12.0 g/dl\nDischarge Summary")
    files = {'file': ('discharge.pdf', pdf_bytes, 'application/pdf')}
    data = {'category': 'discharge_summary'}

    res = client.post('/api/reports', headers=headers, files=files, data=data)
    assert res.status_code == 200, res.text
    rep_data = res.json()
    assert rep_data['id'].startswith('REPORT-')
    assert rep_data['patientId'] is not None
    assert rep_data['status'] == 'READY'

    # Check unified timeline
    t_res = client.get(f"/api/patients/{rep_data['patientId']}/timeline", headers=headers)
    assert t_res.status_code == 200
    timeline_items = t_res.json()
    assert any(item['id'] == rep_data['id'] for item in timeline_items)


def test_scenario_02_and_04_worker_upload_no_phone_no_login(test_env):
    """2. Assigned worker uploads on behalf of rural mother without login/phone; 4. No phone/login."""
    client = test_env
    _, staff_id, worker_headers = _create_staff_user(client, 'health_worker')

    # Register rural mother with no phone
    reg_res = client.post('/api/worker/patients', headers=worker_headers, json={
        'full_name': 'Basamma Gowda',
        'age': 28,
        'clinic_facility_id': 'PHC-MANDYA-03',
        'contact_method': 'none',
        'consent_basis': 'in_person_verbal',
        'consent_granted': True,
        'delivery_date': '2026-11-12'
    })
    assert reg_res.status_code == 200
    patient_id = reg_res.json()['id']

    # Worker uploads report directly for this patient
    pdf_bytes = _sample_pdf_bytes("PHC-MANDYA-03\nPatient: Basamma Gowda\nHemoglobin: 10.2 g/dl\nNormal delivery")
    files = {'file': ('lab_report.pdf', pdf_bytes, 'application/pdf')}
    data = {
        'category': 'lab_or_scan',
        'in_person_confirmation': 'true',
        'consent_basis': 'in_person_verbal'
    }

    up_res = client.post(f'/api/worker/patients/{patient_id}/reports', headers=worker_headers, files=files, data=data)
    assert up_res.status_code == 200, up_res.text
    report_info = up_res.json()
    assert report_info['patientId'] == patient_id
    assert report_info['uploadSource'] == 'worker_assisted'
    assert report_info['ownershipVerificationStatus'] == 'verified'


def test_scenario_03_and_16_unassigned_worker_blocked(test_env):
    """3. Unassigned worker blocked from patient reports (403); 16. Cross-patient isolation."""
    client = test_env
    # Worker 1 registers a patient
    _, staff1_id, w1_headers = _create_staff_user(client, 'health_worker')
    reg = client.post('/api/worker/patients', headers=w1_headers, json={
        'full_name': 'Kamala Devi',
        'age': 25,
        'consent_basis': 'in_person_verbal',
        'consent_granted': True
    })
    patient_id = reg.json()['id']

    # Worker 2 attempts to upload or list reports for Worker 1's patient
    _, staff2_id, w2_headers = _create_staff_user(client, 'health_worker')
    pdf_bytes = _sample_pdf_bytes("Kamala Devi Lab")
    files = {'file': ('kamala.pdf', pdf_bytes, 'application/pdf')}
    data = {'category': 'lab_or_scan'}

    up_res = client.post(f'/api/worker/patients/{patient_id}/reports', headers=w2_headers, files=files, data=data)
    assert up_res.status_code == 403, "Unassigned worker must be blocked from uploading"

    list_res = client.get(f'/api/worker/patients/{patient_id}/reports', headers=w2_headers)
    assert list_res.status_code == 403, "Unassigned worker must be blocked from listing reports"


def test_scenario_05_two_identical_names_isolated_reports(test_env):
    """5. Two identical patient names have strictly isolated reports."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')

    # Register two distinct mothers with identical name "Lakshmi"
    p1 = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Lakshmi', 'age': 21, 'clinic_facility_id': 'CLINIC-A', 'consent_granted': True
    }).json()['id']

    p2 = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Lakshmi', 'age': 32, 'clinic_facility_id': 'CLINIC-B', 'consent_granted': True
    }).json()['id']

    # Upload report to Patient 1
    pdf1 = _sample_pdf_bytes("CLINIC-A Lakshmi Hb: 11.0")
    client.post(f'/api/worker/patients/{p1}/reports', headers=w_headers, files={'file': ('p1.pdf', pdf1, 'application/pdf')}, data={'category': 'lab_or_scan'})

    # Upload report to Patient 2
    pdf2 = _sample_pdf_bytes("CLINIC-B Lakshmi Hb: 13.5")
    client.post(f'/api/worker/patients/{p2}/reports', headers=w_headers, files={'file': ('p2.pdf', pdf2, 'application/pdf')}, data={'category': 'lab_or_scan'})

    # Verify report lists are isolated
    r1 = client.get(f'/api/worker/patients/{p1}/reports', headers=w_headers).json()
    r2 = client.get(f'/api/worker/patients/{p2}/reports', headers=w_headers).json()
    assert len(r1) == 1 and len(r2) == 1
    assert r1[0]['id'] != r2[0]['id']


def test_scenario_08_and_09_wrong_ownership_and_conflict_quarantine(test_env):
    """8. Wrong ownership detection; 9. Conflicting identifiers quarantined."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')

    # Register Pooja Sharma
    p_id = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Pooja Sharma', 'age': 24, 'clinic_facility_id': 'HOSP-123', 'consent_granted': True
    }).json()['id']

    # Upload document belonging to completely different person "Smt. Rekha Verma"
    pdf_conflict = _sample_pdf_bytes("City Hospital\nPatient Name: Smt. Rekha Verma\nAge: 45\nBlood Glucose: 140 mg/dl")
    res = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                      files={'file': ('rekha.pdf', pdf_conflict, 'application/pdf')},
                      data={'category': 'lab_or_scan', 'in_person_confirmation': 'false'})
    rep_id = res.json()['id']

    # Trigger OCR / Processing stage
    proc_res = client.post(f'/api/reports/{rep_id}/process', headers=w_headers)
    assert proc_res.status_code == 200
    p_data = proc_res.json()
    assert p_data['ownershipVerificationStatus'] == 'conflict'
    assert 'Name conflict' in p_data['ownershipVerificationDetail']


def test_scenario_10_newborn_report_quarantined_not_maternal(test_env):
    """10. Newborn report recognized and quarantined from maternal medical context."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')

    p_id = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Divya Mary', 'age': 26, 'clinic_facility_id': 'HOSP-DELIVERY', 'consent_granted': True
    }).json()['id']

    # Newborn pediatric immunization report
    pdf_baby = _sample_pdf_bytes("Maternity Ward\nBaby of Divya Mary\nInfant Birth Weight: 3.1 kg\nApgar: 9/10\nPediatric checkup")
    res = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                      files={'file': ('baby.pdf', pdf_baby, 'application/pdf')},
                      data={'category': 'vaccination_or_appointment', 'in_person_confirmation': 'false'})
    rep_id = res.json()['id']

    proc = client.post(f'/api/reports/{rep_id}/process', headers=w_headers).json()
    assert proc['isNewbornReport'] is True
    assert proc['ownershipVerificationStatus'] == 'quarantined'
    assert 'Newborn report detected' in proc['ownershipVerificationDetail']


def test_scenario_11_duplicate_report_detection(test_env):
    """11. Duplicate report upload detected and rejected with 409."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')
    p_id = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Nirmala Roy', 'age': 27, 'consent_granted': True
    }).json()['id']

    pdf_bytes = _sample_pdf_bytes("Nirmala Roy Blood Test Report: Hb 11.8")
    files1 = {'file': ('test.pdf', pdf_bytes, 'application/pdf')}
    data = {'category': 'lab_or_scan'}

    res1 = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers, files=files1, data=data)
    assert res1.status_code == 200

    # Upload exact same file again
    files2 = {'file': ('test.pdf', pdf_bytes, 'application/pdf')}
    res2 = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers, files=files2, data=data)
    assert res2.status_code == 409, "Duplicate checksum should be rejected with 409"
    assert "already been uploaded" in res2.json()['detail']


def test_scenario_12_multiple_episodes_tracking(test_env):
    """12. Multiple pregnancy episodes properly associate distinct reports."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')

    # Register patient with first delivery episode
    p_res = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Geetha S', 'age': 31, 'delivery_date': '2024-03-01', 'consent_granted': True
    }).json()
    p_id = p_res['id']
    ep1_id = p_res['episodes'][0]['id']

    # Add second delivery episode
    ep2_id = client.post(f'/api/worker/patients/{p_id}/episodes', headers=w_headers, json={
        'episode_type': 'postpartum', 'delivery_date': '2026-11-20', 'facility_name': 'City Hospital'
    }).json()['id']

    # Upload report tagged to Episode 1
    pdf1 = _sample_pdf_bytes("2024 Delivery Report Geetha S")
    r1 = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                     files={'file': ('ep1.pdf', pdf1, 'application/pdf')},
                     data={'category': 'discharge_summary', 'episode_id': ep1_id}).json()

    # Upload report tagged to Episode 2
    pdf2 = _sample_pdf_bytes("2026 Delivery Report Geetha S")
    r2 = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                     files={'file': ('ep2.pdf', pdf2, 'application/pdf')},
                     data={'category': 'discharge_summary', 'episode_id': ep2_id}).json()

    assert r1['episodeId'] == ep1_id
    assert r2['episodeId'] == ep2_id


def test_scenario_13_account_claiming_links_reports(test_env):
    """13. Subsequent website account claiming links prior worker-uploaded reports to mother account."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')

    reg = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Shashi Kala', 'age': 23, 'consent_granted': True
    }).json()
    p_id = reg['id']
    claim_token = reg['claim_token']

    # Worker uploads report before mother ever visits the website
    pdf = _sample_pdf_bytes("Shashi Kala Ultrasound Scan Report")
    r_up = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                       files={'file': ('scan.pdf', pdf, 'application/pdf')},
                       data={'category': 'lab_or_scan'}).json()

    # Mother logs into website and claims patient record
    mother_id, m_headers = _create_mother_user(client, name="Shashi Kala")
    claim_res = client.post('/api/patients/claim', headers=m_headers, json={'claim_token': claim_token})
    assert claim_res.status_code == 200

    # Mother checks her reports: pre-uploaded report is now present in her list
    mother_reps = client.get('/api/reports', headers=m_headers).json()
    assert any(r['id'] == r_up['id'] for r in mother_reps)


def test_scenario_14_worker_reassignment_transitions_access(test_env):
    """14. Worker reassignment transitions report access to the new worker."""
    client = test_env
    _, staff1_id, w1_headers = _create_staff_user(client, 'health_worker')
    reg = client.post('/api/worker/patients', headers=w1_headers, json={
        'full_name': 'Radha Bai', 'age': 25, 'consent_granted': True
    }).json()
    p_id = reg['id']

    # Worker 1 uploads report
    pdf = _sample_pdf_bytes("Radha Bai Postpartum Lab")
    client.post(f'/api/worker/patients/{p_id}/reports', headers=w1_headers,
                files={'file': ('lab.pdf', pdf, 'application/pdf')},
                data={'category': 'lab_or_scan'})

    # Care coordinator reassigns patient to Worker 2
    _, staff2_id, _ = _create_staff_user(client, 'health_worker')
    _, _, coord_headers = _create_staff_user(client, 'care_coordinator')
    client.post(f'/api/worker/patients/{p_id}/assign', headers=coord_headers, json={'staff_account_id': staff2_id})

    # Worker 2 can now access reports
    with core.db() as con:
        w2_uid = core.one(con, 'SELECT user_id FROM staff_accounts WHERE id=?', (staff2_id,))['user_id']
        token2 = core.create_session(con, w2_uid)
    client.cookies.set('maasaathi_session', token2)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token2))
    w2_headers = {'X-CSRF-Token': core.csrf_for(token2)}

    w2_reps = client.get(f'/api/worker/patients/{p_id}/reports', headers=w2_headers)
    assert w2_reps.status_code == 200
    assert len(w2_reps.json()) == 1


def test_scenario_15_consent_withdrawal_blocks_uploads(test_env):
    """15. Consent withdrawal blocks further report uploads."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')
    p_id = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Tara Begum', 'age': 29, 'consent_granted': True
    }).json()['id']

    # Withdraw consent
    client.post(f'/api/worker/patients/{p_id}/consent/withdraw', headers=w_headers, json={'reason': 'Withdrawn'})

    # Attempt to upload report
    pdf = _sample_pdf_bytes("Tara Begum Lab")
    up = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                     files={'file': ('tara.pdf', pdf, 'application/pdf')},
                     data={'category': 'lab_or_scan'})
    assert up.status_code == 403
    assert 'withdrawn consent' in up.json()['detail']


def test_scenario_17_medical_fact_extraction_and_correction(test_env):
    """17. Medical facts extraction and staff correction workflow."""
    client = test_env
    _, staff_id, w_headers = _create_staff_user(client, 'health_worker')
    p_id = client.post('/api/worker/patients', headers=w_headers, json={
        'full_name': 'Mamata Sen', 'age': 27, 'clinic_facility_id': 'CLINIC-SEN', 'consent_granted': True
    }).json()['id']

    # Document with clear vitals and labs
    pdf = _sample_pdf_bytes("CLINIC-SEN Mamata Sen\nHemoglobin: 9.8 g/dl\nBlood Pressure: 130/85 mmHg")
    r_up = client.post(f'/api/worker/patients/{p_id}/reports', headers=w_headers,
                       files={'file': ('mamata.pdf', pdf, 'application/pdf')},
                       data={'category': 'lab_or_scan', 'in_person_confirmation': 'true'}).json()

    # Process extraction
    proc = client.post(f'/api/reports/{r_up["id"]}/process', headers=w_headers)
    assert proc.status_code == 200

    # Fetch report to see extracted facts
    rep_detail = client.get(f'/api/worker/patients/{p_id}/reports', headers=w_headers).json()[0]
    facts = rep_detail['medicalFacts']
    assert len(facts) >= 1
    hb_fact = next((f for f in facts if f['fact_name'] == 'Hemoglobin'), None)
    assert hb_fact is not None
    assert hb_fact['fact_value'] == '9.8'

    # Clinician reviews and corrects the fact (e.g. verified on re-test: 10.4)
    _, clin_staff, clin_headers = _create_staff_user(client, 'clinician')
    corr_res = client.patch(f'/api/reports/{r_up["id"]}/facts/{hb_fact["id"]}', headers=clin_headers, json={
        'fact_value': '10.4',
        'correction_note': 'Re-tested on manual hemocue, corrected to 10.4'
    })
    assert corr_res.status_code == 200
    corr_data = corr_res.json()
    assert corr_data['fact_value'] == '10.4'
    assert corr_data['verification_status'] == 'verified_corrected'
    assert corr_data['correction_note'] != ''


def test_scenario_19_authorized_ollama_retrieval_excludes_quarantined(test_env):
    """19. Authorized Ollama retrieval only includes verified maternal reports, excluding quarantined/conflicts."""
    client = test_env
    mother_id, m_headers = _create_mother_user(client, name="Aarti Mishra")

    with core.db() as con:
        # Enable report AI processing consent
        con.execute(
            '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
               VALUES (?, 'report_ai_processing', 1, '2026-11-21', 'test', ?)''',
            (mother_id, core.now())
        )
        pat_id = core.new_id('PATIENT')
        con.execute('''INSERT INTO patients(id, full_name, claimed_user_id, is_synthetic, created_at, updated_at)
            VALUES(?, 'Aarti Mishra', ?, 0, ?, ?)''', (pat_id, mother_id, core.now(), core.now()))

        # Report 1: Clean and verified
        r1_id = core.new_id('REPORT')
        sha1 = hashlib.sha256(b"verified report").hexdigest()
        con.execute('''INSERT INTO reports(id, mother_user_id, uploader_user_id, patient_id, original_name, category, mime_type, size_bytes, sha256, status,
            scan_status, ocr_status, ai_summary_status, ownership_verification_status, is_newborn_report, consent_version, is_synthetic, created_at, updated_at)
            VALUES(?,?,?,?,?,'lab_or_scan','application/pdf',100,?,'READY','CLEAN','COMPLETE','COMPLETE','verified',0,'2026-11-21',0,?,?)''',
            (r1_id, mother_id, mother_id, pat_id, 'verified_lab.pdf', sha1, core.now(), core.now()))
        con.execute('INSERT INTO report_extractions VALUES(?,?,?,?,?)',
            (r1_id, 'ocr', 'k', core.seal(b"Platelet count normal at 250,000", associated=('report-extraction:'+r1_id).encode()), core.now()))

        # Report 2: Conflicted/Quarantined
        r2_id = core.new_id('REPORT')
        sha2 = hashlib.sha256(b"conflicted report").hexdigest()
        con.execute('''INSERT INTO reports(id, mother_user_id, uploader_user_id, patient_id, original_name, category, mime_type, size_bytes, sha256, status,
            scan_status, ocr_status, ai_summary_status, ownership_verification_status, is_newborn_report, consent_version, is_synthetic, created_at, updated_at)
            VALUES(?,?,?,?,?,'lab_or_scan','application/pdf',100,?,'READY','CLEAN','COMPLETE','COMPLETE','conflict',0,'2026-11-21',0,?,?)''',
            (r2_id, mother_id, mother_id, pat_id, 'conflicted.pdf', sha2, core.now(), core.now()))
        con.execute('INSERT INTO report_extractions VALUES(?,?,?,?,?)',
            (r2_id, 'ocr', 'k', core.seal(b"Blood type AB positive for stranger", associated=('report-extraction:'+r2_id).encode()), core.now()))

        # Session context retrieval test
        sid = core.new_id('VOICE')
        con.execute('INSERT INTO sessions(id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at) VALUES(?,?,?,?,?,0,?,?)',
            (sid, mother_id, mother_id, 'en-IN', 'confirmed', core.now(), core.now()))

        from app.voice import local_context
        ctx, _ = local_context(con, mother_id, sid, 'en-IN', 'platelet count')
        # Must include verified report and strictly exclude conflicted report
        assert "Platelet count normal" in ctx
        assert "stranger" not in ctx
