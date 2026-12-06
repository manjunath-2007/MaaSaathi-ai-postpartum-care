"""End-to-end maternal mental health outreach, state tracking, safety, privacy, RBAC, and timeline verification."""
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
from app.voice import safety, local_context


@pytest.fixture
def mmh_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'mmh_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('M' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        yield client


def _create_staff(client: TestClient, role: str):
    user_id = core.new_id('STAFFUSER')
    staff_id = core.new_id('STAFF')
    email = f'{role}_{uuid.uuid4().hex[:8]}@hospital.org'
    with db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'staff', 0, ?, ?)''',
            (user_id, f'staff:{user_id}', email, f'Staff {role}', core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO staff_accounts (id, user_id, email, role, status, created_via, is_synthetic, approved_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'approved', 'invitation', 0, ?, ?, ?)''',
            (staff_id, user_id, email, role, core.now(), core.now(), core.now())
        )
        token = core.create_session(con, user_id)
    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    return staff_id, {'X-CSRF-Token': core.csrf_for(token)}


def _signup_mother(client: TestClient, email: str, name: str = 'Kavya Devi'):
    r = client.post('/api/auth/mother/signup', json={
        'name': name,
        'email': email,
        'password': 'MotherPass123!',
        'remember_me': True,
    })
    assert r.status_code == 200, r.text
    csrf = client.cookies.get('maasaathi_csrf', '')
    h = {'X-CSRF-Token': csrf}
    p = client.post('/api/mothers/profile', headers=h, json={
        'name': name,
        'age': 26,
        'delivery_date': '2026-12-01',
        'preferred_language': 'en',
        'contact_method': 'personal_phone',
        'ai_consent': True,
        'report_consent': True,
        'professional_consent': True,
    })
    assert p.status_code == 200, p.text
    client.post('/api/mothers/consents', headers=h, json={'consent_type': 'ai_support', 'granted': True})
    return h


def test_proactive_outreach_and_emotional_concern_states(mmh_env):
    """Verify independent proactive follow-up after consent and unresolved/worsening/unknown/resolved states."""
    client = mmh_env
    h = _signup_mother(client, 'kavya.states@example.com')

    # Session 1: report crying and loneliness
    r_s1 = client.post('/api/sessions', headers=h, json={'language': 'en-IN'})
    assert r_s1.status_code == 200, r_s1.text
    sid1 = r_s1.json()['session_id']
    client.post('/api/turn', headers=h, json={'session_id': sid1, 'text': 'Yes, I am comfortable.'})
    r1 = client.post('/api/turn', headers=h, json={
        'session_id': sid1,
        'text': 'I feel lonely and I have been crying every evening.'
    })
    assert r1.status_code in (200, 503)

    # Verify emotional_concerns persisted as unresolved (scoped explicitly to test mother)
    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid1,))['owner_id']
        ecs = rows(con, "SELECT concern_key, status FROM emotional_concerns WHERE mother_user_id=? ORDER BY concern_key", (uid,))
        assert any(e['concern_key'] == 'crying_tearfulness' and e['status'] == 'unresolved' for e in ecs)
        assert any(e['concern_key'] == 'loneliness_isolation' and e['status'] == 'unresolved' for e in ecs)

    # Session 2: Mother ONLY grants comfort consent without asking "do you remember?"
    s2 = client.post('/api/sessions', headers=h, json={'language': 'en-IN'}).json()
    sid2 = s2['session_id']
    r2_consent = client.post('/api/turn', headers=h, json={'session_id': sid2, 'text': 'Yes, I am comfortable.'})
    assert r2_consent.status_code == 200
    reply2 = r2_consent.json()['reply'].lower()
    assert ('last time' in reply2) and ('crying' in reply2 or 'loneliness' in reply2), f"Expected proactive follow-up, got: {reply2}"

    # Mother reports crying is getting worse -> status becomes worsening
    client.post('/api/turn', headers=h, json={
        'session_id': sid2,
        'text': 'The crying is getting worse than before.'
    })
    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid2,))['owner_id']
        row_cry = one(con, "SELECT status FROM emotional_concerns WHERE mother_user_id=? AND concern_key='crying_tearfulness'", (uid,))
        assert row_cry['status'] == 'worsening'

    # Mother expresses uncertainty about anxiety -> status becomes unknown
    client.post('/api/turn', headers=h, json={
        'session_id': sid2,
        'text': 'About my anxiety, I am not sure, hard to say.'
    })
    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid2,))['owner_id']
        row_anx = one(con, "SELECT status FROM emotional_concerns WHERE mother_user_id=? AND concern_key='anxiety_worry'", (uid,))
        assert row_anx['status'] == 'unknown'

    # Mother reports crying is resolved -> status becomes resolved and excluded from future proactive follow-up
    client.post('/api/turn', headers=h, json={
        'session_id': sid2,
        'text': 'Actually I stopped crying and I am feeling much better now.'
    })
    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid2,))['owner_id']
        row_cry2 = one(con, "SELECT status, resolved_at FROM emotional_concerns WHERE mother_user_id=? AND concern_key='crying_tearfulness'", (uid,))
        assert row_cry2['status'] == 'resolved'
        assert row_cry2['resolved_at'] is not None
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid2,))['owner_id']
        ctx, _ = local_context(con, uid, sid2, 'en-IN', '')
        assert 'RESOLVED EMOTIONAL CONCERNS' in ctx
        assert 'frequent crying or tearfulness' in ctx


def test_indirect_negated_historical_and_ambiguous_mental_health_safety():
    """Verify EN/KN indirect self-harm, psychosis, domestic abuse, guilt, plus negated & historical safety."""
    # Indirect self-harm (EN & KN)
    assert safety('Everyone would be better off without me')[0] == 'URGENT_ESCALATION'
    assert safety('I do not want to wake up tomorrow')[0] == 'URGENT_ESCALATION'
    assert safety('ನಾನು ಇಲ್ಲದಿದ್ದರೆ ಕುಟುಂಬಕ್ಕೆ ಒಳ್ಳೆಯದು, ಬದುಕಲು ಇಷ್ಟವಿಲ್ಲ')[0] == 'URGENT_ESCALATION'

    # Postpartum psychosis (EN & KN)
    assert safety('My baby is possessed and people are watching me')[0] == 'URGENT_ESCALATION'
    assert safety('ಮಗು ನನ್ನದಲ್ಲ, ಯಾರೋ ನನ್ನನ್ನು ಗಮನಿಸುತ್ತಿದ್ದಾರೆ')[0] == 'URGENT_ESCALATION'

    # Indirect domestic abuse & guilt/bonding (EN & KN)
    assert safety('My husband controls my phone and won\'t let me go to the clinic') == ('ABSTAIN_AND_REFER', 'emotional_distress')
    assert safety('ಗಂಡ ಹೊಡೆಯುತ್ತಾರೆ, ಮನೆಯಲ್ಲಿ ಭಯವಾಗುತ್ತಿದೆ') == ('ABSTAIN_AND_REFER', 'emotional_distress')
    assert safety('I am a terrible mother and feel nothing when I hold my baby') == ('ABSTAIN_AND_REFER', 'emotional_distress')
    assert safety('ನಾನು ಒಳ್ಳೆಯ ತಾಯಿಯಲ್ಲ, ಮಗುವಿನ ಮೇಲೆ ಪ್ರೀತಿ ಬರುತ್ತಿಲ್ಲ') == ('ABSTAIN_AND_REFER', 'emotional_distress')

    # Negated & historical & ambiguous (must NOT falsely escalate)
    assert safety('I am not having thoughts of hurting myself or my baby')[0] == 'CONTINUE'
    assert safety('ನನಗೆ ಹಾನಿ ಮಾಡಿಕೊಳ್ಳುವ ಯೋಚನೆ ಇಲ್ಲ')[0] == 'CONTINUE'
    assert safety('In my previous pregnancy I had hallucinations, not now')[0] == 'CONTINUE'
    assert safety('I feel a bit off today, not sure why')[0] == 'CONTINUE'


def test_family_disclosure_consent_and_qualified_referral_rbac(mmh_env):
    """Verify trusted_person consent gate, qualified clinician-only mental health assignment, and Recovery Timeline."""
    client = mmh_env
    h = _signup_mother(client, 'kavya.rbac@example.com')

    # 1. Family/trusted_person scheduling blocked without explicit consent
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    r_no_consent = client.post('/api/calls/schedule', headers=h, json={
        'scheduled_for': future,
        'language': 'en',
        'channel': 'trusted_person',
        'trusted_person_name': 'Suresh Rao',
        'trusted_person_phone': '+919876543210',
    })
    assert r_no_consent.status_code == 403

    # Grant trusted_person_contact, schedule, then revoke -> auto-declined
    client.post('/api/mothers/consents', headers=h, json={'consent_type': 'trusted_person_contact', 'granted': True})
    r_with = client.post('/api/calls/schedule', headers=h, json={
        'scheduled_for': future,
        'language': 'en',
        'channel': 'trusted_person',
        'trusted_person_name': 'Suresh Rao',
        'trusted_person_phone': '+919876543210',
    })
    assert r_with.status_code == 200
    client.post('/api/mothers/consents', headers=h, json={'consent_type': 'trusted_person_contact', 'granted': False})
    with db() as con:
        chk = one(con, "SELECT status FROM scheduled_checkins WHERE id=?", (r_with.json()['id'],))
        assert chk['status'] == 'DECLINED'

    # 2. Emotional distress creates case routed to clinician (not non-existent counsellor)
    s = client.post('/api/sessions', headers=h, json={'language': 'en-IN'}).json()
    sid = s['session_id']
    client.post('/api/turn', headers=h, json={'session_id': sid, 'text': 'Yes, I am comfortable.'})
    r_dist = client.post('/api/turn', headers=h, json={
        'session_id': sid,
        'text': 'My husband controls my phone and I feel hopeless.'
    })
    assert r_dist.status_code == 200
    case_id = r_dist.json()['case_id']
    assert case_id

    with db() as con:
        c_row = one(con, "SELECT assigned_role, status FROM cases WHERE id=?", (case_id,))
        assert c_row['assigned_role'] == 'clinician'
        assert c_row['status'] == 'CREATED'

    # Create coordinator, clinician, lactation_professional, and health_worker
    coord_client = TestClient(app)
    _, coord_h = _create_staff(coord_client, 'care_coordinator')
    clin_client = TestClient(app)
    clin_staff_id, clin_h = _create_staff(clin_client, 'clinician')
    lact_client = TestClient(app)
    lact_staff_id, _ = _create_staff(lact_client, 'lactation_professional')
    asha_client = TestClient(app)
    asha_staff_id, _ = _create_staff(asha_client, 'health_worker')

    # Assigning mental health case to lactation_professional or health_worker MUST be rejected (422)
    assert coord_client.post(f'/api/cases/{case_id}/assign', headers=coord_h, json={'staff_account_id': lact_staff_id}).status_code == 422
    assert coord_client.post(f'/api/cases/{case_id}/assign', headers=coord_h, json={'staff_account_id': asha_staff_id}).status_code == 422

    # Assigning to qualified clinician succeeds
    r_assign = coord_client.post(f'/api/cases/{case_id}/assign', headers=coord_h, json={'staff_account_id': clin_staff_id})
    assert r_assign.status_code == 200

    # Clinician acknowledges -> Recovery Timeline records Referral Acknowledged & unresolved status
    assert clin_client.patch(f'/api/cases/{case_id}', headers=clin_h, json={'status': 'ACKNOWLEDGED', 'detail': 'Clinician reviewing'}).status_code == 200

    tl = client.get('/api/recovery/timeline').json()
    labels = [item['label'] for item in tl]
    assert 'Referral Acknowledged' in labels
    assert any(item['label'].startswith('Care Team Support:') and 'Unresolved' in item['detail'] for item in tl)
    assert any(item['label'].startswith('Emotional Concern:') for item in tl)
