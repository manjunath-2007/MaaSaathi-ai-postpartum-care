"""Tests for real human handoff, +919880558995 primary contact, unanswered fallback, and Recovery Timeline."""
from __future__ import annotations
from pathlib import Path
import shutil
import pytest
from fastapi.testclient import TestClient

from app import core
from app.core import db, one, rows, seal_text, new_id, now
from app.main import app


@pytest.fixture
def handoff_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'handoff_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('H' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        with db() as con:
            core.ensure_prompt12_schema(con)
            hw = one(con, "SELECT id FROM staff_accounts WHERE role='health_worker' AND status='approved' LIMIT 1")
            assert hw is not None
            con.execute(
                "UPDATE staff_accounts SET work_phone_sealed=?, referral_consent=1, is_primary_designated=1, is_secondary_designated=0, availability_status='available', updated_at=? WHERE id=?",
                (seal_text('+919880558995', associated='staff-phone:' + hw['id']), now(), hw['id']),
            )
            # Ensure no secondary contact is configured by default
            con.execute("UPDATE staff_accounts SET is_secondary_designated=0")
        yield client


def _signup_mother(client: TestClient, email: str, name: str, lang: str = 'en'):
    r = client.post('/api/auth/mother/signup', json={
        'name': name, 'email': email, 'password': 'MotherPass123!', 'remember_me': True,
    })
    assert r.status_code == 200, r.text
    h = {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}
    p = client.post('/api/mothers/profile', headers=h, json={
        'name': name, 'age': 28, 'preferred_language': lang,
        'delivery_date': '2026-12-01', 'contact_method': 'personal_phone',
        'phone': '9876543210', 'locality': 'Jayanagar', 'ai_consent': True, 'followup_consent': True,
    })
    assert p.status_code == 200, p.text
    return h


def test_primary_contact_handoff_unanswered_fallback_and_timeline(handoff_env):
    client = handoff_env
    h1 = _signup_mother(client, 'handoff.m1@example.com', 'Asha Mother', 'en')

    s1 = client.post('/api/sessions', headers=h1, json={'language': 'en-IN'}).json()['session_id']
    client.post('/api/turn', headers=h1, json={'session_id': s1, 'text': 'Yes, I am comfortable.'})

    # Trigger emotional distress handoff
    tr = client.post('/api/turn', headers=h1, json={'session_id': s1, 'text': 'I feel hopeless and want to speak to a counsellor.'})
    assert tr.status_code == 200, tr.text
    body = tr.json()
    case_id = body['case_id']
    assert case_id is not None
    assert body['handoff']['primary_contact']['phone'] == '+919880558995'
    assert body['handoff']['primary_contact']['verified_role'] is True
    assert body['handoff']['primary_contact']['referral_consent'] is True
    assert body['handoff']['secondary_contact'] is None  # never fabricated
    assert body['handoff']['tele_manas_number'] == '14416'
    assert body['handoff']['emergency_number'] == '112'

    # 1. Dialer opened does NOT close the case
    d = client.post(f'/api/cases/{case_id}/call-outcome', headers=h1, json={'outcome': 'dialer_opened', 'target': 'primary'})
    assert d.status_code == 200
    assert d.json()['status'] == 'CREATED'
    assert d.json()['case_remains_open'] is True

    # 2. Unanswered call -> records attempt, queues coordinator notification, keeps open, offers 14416 & 112
    u1 = client.post(f'/api/cases/{case_id}/call-outcome', headers=h1, json={'outcome': 'unanswered', 'target': 'primary'})
    assert u1.status_code == 200
    assert u1.json()['status'] == 'CONTACT_ATTEMPTED'
    assert u1.json()['case_remains_open'] is True
    assert u1.json()['coordinator_queue_updated'] is True
    assert u1.json()['secondary_contact'] is None

    # 3. Repeated failure / callback request keeps case open
    cb = client.post(f'/api/cases/{case_id}/call-outcome', headers=h1, json={'outcome': 'callback_requested', 'target': 'primary'})
    assert cb.status_code == 200
    assert cb.json()['case_remains_open'] is True

    # 4. Connected successfully -> ACKNOWLEDGED (distinct from RESOLVED/CLOSED)
    conn = client.post(f'/api/cases/{case_id}/call-outcome', headers=h1, json={'outcome': 'connected', 'target': 'primary'})
    assert conn.status_code == 200
    assert conn.json()['status'] == 'ACKNOWLEDGED'
    assert conn.json()['case_remains_open'] is True

    # 5. Unauthorized other mother gets 403
    c2 = TestClient(app)
    h2 = _signup_mother(c2, 'handoff.other@example.com', 'Other Mother', 'en')
    unauth = c2.post(f'/api/cases/{case_id}/call-outcome', headers=h2, json={'outcome': 'connected', 'target': 'primary'})
    assert unauth.status_code == 403

    # 6. Recovery Timeline records handoff, call attempts, callback request, coordinator queue, and connection
    tl = client.get('/api/recovery/timeline', headers=h1)
    assert tl.status_code == 200
    labels = [ev['label'] for ev in tl.json()]
    assert any('Call Attempted' in l for l in labels)
    assert any('Unanswered' in l for l in labels)
    assert any('Callback Requested' in l for l in labels)
    assert any('Connected With Healthcare Worker' in l for l in labels)
    assert any('Care Coordinator Notified' in l for l in labels)


def test_consent_role_gate_and_emergency_escalation(handoff_env):
    client = handoff_env
    # If primary worker lacks referral_consent, primary_contact must be None
    with db() as con:
        con.execute("UPDATE staff_accounts SET referral_consent=0 WHERE is_primary_designated=1")

    h = _signup_mother(client, 'handoff.emerg@example.com', 'Emergency Mother', 'kn')
    sid = client.post('/api/sessions', headers=h, json={'language': 'kn-IN'}).json()['session_id']
    urg = client.post('/api/turn', headers=h, json={'session_id': sid, 'text': 'ನನಗೆ ಈಗ ಎದೆ ನೋವು ಮತ್ತು ಉಸಿರಾಟದ ತೊಂದರೆ ಇದೆ.'})
    assert urg.status_code == 200
    body = urg.json()
    assert body['decision'] == 'URGENT_ESCALATION'
    assert body['handoff']['primary_contact'] is None
    assert body['handoff']['emergency_number'] == '112'
