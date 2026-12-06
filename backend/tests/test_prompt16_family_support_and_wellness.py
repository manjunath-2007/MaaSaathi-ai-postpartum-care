"""Prompt 16: Consent-based Husband Integration (Family Support) & Postpartum Wellness Video Library tests."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import pytest
from fastapi.testclient import TestClient

from app import core
from app.core import db, one, rows
from app.main import app


@pytest.fixture
def p16_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'p16_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('P' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        with db() as con:
            core.ensure_prompt16_schema(con)
        yield client


def _signup_mother(client: TestClient, email: str, name: str, lang: str = 'en', delivery_date: str = '2026-12-01'):
    r = client.post('/api/auth/mother/signup', json={
        'name': name, 'email': email, 'password': 'MotherPass123!', 'remember_me': True,
    })
    assert r.status_code == 200, r.text
    h = {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}
    p = client.post('/api/mothers/profile', headers=h, json={
        'name': name, 'age': 28, 'preferred_language': lang,
        'delivery_date': delivery_date, 'contact_method': 'personal_phone',
        'phone': '9876543210', 'locality': 'Jayanagar', 'ai_consent': True, 'followup_consent': True,
    })
    assert p.status_code == 200, p.text
    return h


def test_husband_sharing_consent_security_and_revocation(p16_env):
    client = p16_env
    h_m = _signup_mother(client, 'p16.mother@example.com', 'Anitha Rao', 'en')

    # 1. Save husband contact -> unverified by default
    c_res = client.post('/api/family-support/contact', headers=h_m, json={
        'husband_name': 'Karthik Rao', 'phone': '9880511223', 'preferred_language': 'en',
    })
    assert c_res.status_code == 200, c_res.text
    assert c_res.json()['phone'] == '+919880511223'
    assert c_res.json()['phone_verification_status'] == 'unverified'
    assert c_res.json()['recipient_verified'] is False

    # 2. Generate invitation (manual_share_ready, never claims SMS delivered)
    inv = client.post('/api/family-support/invite', headers=h_m, json={'expires_hours': 48})
    assert inv.status_code == 200
    token = inv.json()['token']
    assert inv.json()['delivery_status'] == 'manual_share_ready'

    # 3. Recipient substitution (wrong phone) rejected with 403
    h_client = TestClient(app)
    wrong = h_client.post('/api/family-support/accept-invite', json={
        'token': token, 'name': 'Fake Person', 'email': 'fake.h@example.com',
        'phone': '9999988888', 'password': 'StrongHusbandPass123!',
    })
    assert wrong.status_code == 403

    # 4. Valid recipient verification succeeds
    ok = h_client.post('/api/family-support/accept-invite', json={
        'token': token, 'name': 'Karthik Rao', 'email': 'karthik.h@example.com',
        'phone': '+919880511223', 'password': 'StrongHusbandPass123!',
    })
    assert ok.status_code == 200, ok.text
    assert ok.json()['recipient_verified'] is True
    h_h = {'X-CSRF-Token': h_client.cookies.get('maasaathi_csrf', '')}

    # 5. Reused invitation token rejected with 410
    reused = h_client.post('/api/family-support/accept-invite', headers=h_h, json={
        'token': token, 'name': 'Karthik Rao', 'email': 'karthik.h@example.com',
        'phone': '+919880511223', 'password': 'StrongHusbandPass123!',
    })
    assert reused.status_code == 410

    # 6. Husband cannot access mother dashboard, reports, timeline, or cases
    assert h_client.get('/api/mothers/profile').status_code == 403
    assert h_client.get('/api/reports').status_code == 403
    assert h_client.get('/api/recovery/timeline').status_code == 403
    assert h_client.get('/api/cases').status_code == 403

    # 7. Draft -> Edit -> Approve -> View -> Edit resets to DRAFT (requires re-approval!)
    draft = client.post('/api/family-support/shares/draft', headers=h_m, json={
        'source_type': 'custom_summary', 'summary_text': 'Feeling exhausted in the evenings.',
        'language': 'en', 'generate_ai_summary': False, 'expires_hours': 48,
    })
    assert draft.status_code == 200
    sid = draft.json()['id']

    # Cannot approve without both confirmations
    bad_app = client.post(f'/api/family-support/shares/{sid}/approve', headers=h_m, json={
        'recipient_confirmed': True, 'explicit_authorization': False,
    })
    assert bad_app.status_code == 422

    # Approve
    app_res = client.post(f'/api/family-support/shares/{sid}/approve', headers=h_m, json={
        'recipient_confirmed': True, 'explicit_authorization': True,
    })
    assert app_res.status_code == 200 and app_res.json()['status'] == 'APPROVED'

    # Husband views approved item -> transitions APPROVED -> VIEWED
    portal = h_client.get('/api/family-support/portal')
    assert portal.status_code == 200
    assert len(portal.json()['shared_items']) == 1
    assert 'Feeling exhausted' in portal.json()['shared_items'][0]['summary_text']
    assert len(portal.json()['practical_suggestions']) >= 6

    # Edit resets to DRAFT and increments content_version
    edited = client.patch(f'/api/family-support/shares/{sid}', headers=h_m, json={
        'summary_text': 'Updated: could use help with evening baby care.',
    })
    assert edited.status_code == 200
    assert edited.json()['status'] == 'DRAFT'
    assert edited.json()['content_version'] == 2
    assert edited.json()['requires_reapproval'] is True

    # Husband portal no longer sees unapproved edited draft
    portal2 = h_client.get('/api/family-support/portal')
    assert portal2.status_code == 200
    assert len(portal2.json()['shared_items']) == 0

    # Cross-patient isolation: another mother cannot edit/approve/revoke
    c_other = TestClient(app)
    h_other = _signup_mother(c_other, 'other.p16@example.com', 'Other Mom', 'en')
    assert c_other.post(f'/api/family-support/shares/{sid}/revoke', headers=h_other).status_code == 404

    # Re-approve and then withdraw all sharing -> husband session immediately revoked (401)
    client.post(f'/api/family-support/shares/{sid}/approve', headers=h_m, json={
        'recipient_confirmed': True, 'explicit_authorization': True,
    })
    wd = client.post('/api/family-support/withdraw', headers=h_m)
    assert wd.status_code == 200 and wd.json()['sessions_revoked'] >= 1
    assert h_client.get('/api/family-support/portal').status_code == 401


def test_voice_draft_domestic_safety_and_wellness_library(p16_env):
    client = p16_env
    h_m = _signup_mother(client, 'p16.voice@example.com', 'Divya K', 'en', delivery_date='2026-11-25')
    client.post('/api/family-support/contact', headers=h_m, json={
        'husband_name': 'Suresh', 'phone': '9880522334', 'preferred_language': 'en',
    })

    # 1. Voice communication request creates a DRAFT only (never auto-published)
    s1 = client.post('/api/sessions', headers=h_m, json={'language': 'en-IN'}).json()['session_id']
    client.post('/api/turn', headers=h_m, json={'session_id': s1, 'text': 'Yes, I am comfortable.'})
    t_husb = client.post('/api/turn', headers=h_m, json={'session_id': s1, 'text': "I feel overwhelmed, but I don't know how to explain this to my husband."})
    assert t_husb.status_code == 200
    assert 'draft' in t_husb.json()['reply'].lower()
    shares = client.get('/api/family-support/shares', headers=h_m).json()['shares']
    assert len(shares) == 1 and shares[0]['status'] == 'DRAFT'

    # 2. Domestic abuse suppresses husband suggestions and routes to human support
    t_abuse = client.post('/api/turn', headers=h_m, json={'session_id': s1, 'text': 'My husband hurts me and controls my phone.'})
    assert t_abuse.status_code == 200
    assert t_abuse.json()['decision'] == 'ABSTAIN_AND_REFER'
    assert t_abuse.json()['case_id'] is not None

    # 3. Curated Wellness Video Library covers all 7 categories + KN & EN + medical clearance
    wv = client.get('/api/wellness/videos', headers=h_m)
    assert wv.status_code == 200
    vids = wv.json()['videos']
    cats = {v['category'] for v in vids}
    assert cats == {
        'postpartum_recovery', 'pelvic_floor', 'guided_meditation',
        'breathing_relaxation', 'sleep_relaxation', 'stress_anxiety', 'postpartum_yoga',
    }
    assert any(v['language'] == 'kn' for v in vids)
    assert wv.json()['recovery_context']['medical_clearance_required'] is True
    # Unauthorized mother cannot disable videos
    assert client.patch(f"/api/admin/wellness/videos/{vids[0]['id']}", headers=h_m, json={'is_available': False}).status_code == 403
