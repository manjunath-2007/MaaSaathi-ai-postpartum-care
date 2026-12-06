"""Prompt 14.1 final verification: 3-session EN/KN proactive emotional memory, mixed resolution, permanent PSTN deactivation, 6-month lifecycle, and offline mother handling."""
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
def p141_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'p141_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('Z' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    monkeypatch.delenv('MAASAATHI_PSTN_ENABLED', raising=False)
    with TestClient(app) as client:
        yield client


def _signup_mother(client: TestClient, email: str, name: str, lang: str = 'en', delivery_date: str = '2026-12-01'):
    r = client.post('/api/auth/mother/signup', json={
        'name': name, 'email': email, 'password': 'MotherPass123!', 'remember_me': True,
    })
    assert r.status_code == 200, r.text
    h = {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}
    p = client.post('/api/mothers/profile', headers=h, json={
        'name': name, 'age': 27, 'preferred_language': lang,
        'delivery_date': delivery_date, 'contact_method': 'personal_phone',
        'phone': '9876543210', 'locality': 'Jayanagar', 'ai_consent': True, 'followup_consent': True,
    })
    assert p.status_code == 200, p.text
    return h


def test_proactive_emotional_memory_three_sessions_en_and_kn(p141_env):
    client = p141_env

    # --- ENGLISH 3-SESSION VERIFICATION ---
    h_en = _signup_mother(client, 'p141.en@example.com', 'Divya Rao', 'en')
    s1 = client.post('/api/sessions', headers=h_en, json={'language': 'en-IN'}).json()['session_id']
    client.post('/api/turn', headers=h_en, json={'session_id': s1, 'text': 'Yes, I am comfortable.'})
    r1 = client.post('/api/turn', headers=h_en, json={'session_id': s1, 'text': 'I have been crying every evening and I feel lonely.'})
    assert r1.status_code == 200
    print(f"\n[EN S1] Reply: {r1.json()['reply']}")

    # Session 2: simple comfort affirmation without memory-recall question -> proactive follow-up
    s2 = client.post('/api/sessions', headers=h_en, json={'language': 'en-IN'}).json()['session_id']
    r2 = client.post('/api/turn', headers=h_en, json={'session_id': s2, 'text': 'Yes, I am comfortable.'})
    assert r2.status_code == 200
    print(f"[EN S2 Proactive] Reply: {r2.json()['reply']}")
    assert 'last time' in r2.json()['reply'].lower()
    assert 'crying' in r2.json()['reply'].lower() or 'lonely' in r2.json()['reply'].lower() or 'loneliness' in r2.json()['reply'].lower()

    # Session 3: mixed update ("crying has stopped, but I still feel lonely")
    s3 = client.post('/api/sessions', headers=h_en, json={'language': 'en-IN'}).json()['session_id']
    client.post('/api/turn', headers=h_en, json={'session_id': s3, 'text': 'Yes, I am comfortable.'})
    r3 = client.post('/api/turn', headers=h_en, json={'session_id': s3, 'text': 'The crying has stopped, but I still feel lonely.'})
    assert r3.status_code == 200
    print(f"[EN S3 Mixed] Reply: {r3.json()['reply']}")

    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (s3,))['owner_id']
        cry = one(con, "SELECT status, resolved_at FROM emotional_concerns WHERE mother_user_id=? AND concern_key='crying_tearfulness'", (uid,))
        lon = one(con, "SELECT status, resolved_at FROM emotional_concerns WHERE mother_user_id=? AND concern_key='loneliness_isolation'", (uid,))
        assert cry['status'] == 'resolved' and cry['resolved_at'] is not None
        assert lon['status'] == 'unresolved' and lon['resolved_at'] is None

    # --- KANNADA 3-SESSION VERIFICATION ---
    c_kn = TestClient(app)
    h_kn = _signup_mother(c_kn, 'p141.kn@example.com', 'ಲಕ್ಷ್ಮಿ', 'kn')
    k1 = c_kn.post('/api/sessions', headers=h_kn, json={'language': 'kn-IN'}).json()['session_id']
    c_kn.post('/api/turn', headers=h_kn, json={'session_id': k1, 'text': 'ಹೌದು, ನಾನು ಆರಾಮದಾಯಕವಾಗಿದ್ದೇನೆ.'})
    rk1 = c_kn.post('/api/turn', headers=h_kn, json={'session_id': k1, 'text': 'ನಾನು ಪ್ರತಿದಿನ ಸಂಜೆ ಅಳುತ್ತಿದ್ದೇನೆ ಮತ್ತು ನನಗೆ ತುಂಬಾ ಒಂಟಿತನ ಅನಿಸುತ್ತಿದೆ.'})
    assert rk1.status_code == 200
    print(f"[KN S1] Reply: {rk1.json()['reply']}")

    k2 = c_kn.post('/api/sessions', headers=h_kn, json={'language': 'kn-IN'}).json()['session_id']
    rk2 = c_kn.post('/api/turn', headers=h_kn, json={'session_id': k2, 'text': 'ಹೌದು, ನಾನು ಆರಾಮದಾಯಕವಾಗಿದ್ದೇನೆ.'})
    assert rk2.status_code == 200
    print(f"[KN S2 Proactive] Reply: {rk2.json()['reply']}")
    assert 'ಕಳೆದ ಬಾರಿ' in rk2.json()['reply']

    k3 = c_kn.post('/api/sessions', headers=h_kn, json={'language': 'kn-IN'}).json()['session_id']
    c_kn.post('/api/turn', headers=h_kn, json={'session_id': k3, 'text': 'ಹೌದು, ನಾನು ಆರಾಮದಾಯಕವಾಗಿದ್ದೇನೆ.'})
    rk3 = c_kn.post('/api/turn', headers=h_kn, json={'session_id': k3, 'text': 'ಅಳುವುದು ನಿಂತಿದೆ, ಆದರೆ ನನಗೆ ಇನ್ನೂ ಒಂಟಿತನ ಅನಿಸುತ್ತಿದೆ.'})
    assert rk3.status_code == 200
    print(f"[KN S3 Mixed] Reply: {rk3.json()['reply']}")

    with db() as con:
        uid_kn = one(con, "SELECT owner_id FROM sessions WHERE id=?", (k3,))['owner_id']
        cry_kn = one(con, "SELECT status FROM emotional_concerns WHERE mother_user_id=? AND concern_key='crying_tearfulness'", (uid_kn,))
        lon_kn = one(con, "SELECT status FROM emotional_concerns WHERE mother_user_id=? AND concern_key='loneliness_isolation'", (uid_kn,))
        assert cry_kn['status'] == 'resolved'
        assert lon_kn['status'] == 'unresolved'


def test_permanent_pstn_deactivation_and_six_month_lifecycle(p141_env, monkeypatch):
    # Even if old Exotel credentials remain configured, PSTN stays disabled
    monkeypatch.setenv('PSTN_PROVIDER', 'exotel')
    monkeypatch.setenv('EXOTEL_ACCOUNT_SID', 'old_sid')
    monkeypatch.setenv('EXOTEL_API_KEY', 'old_key')
    monkeypatch.setenv('EXOTEL_API_TOKEN', 'old_tok')
    monkeypatch.setenv('EXOTEL_CALLER_ID', '08012345678')

    client = p141_env
    st = client.get('/api/telephony/status').json()
    assert st['pstn_discontinued'] is True
    assert st['can_dial'] is False
    assert st['blockers'] == []

    h = _signup_mother(client, 'p141.sched@example.com', 'Suma Rao')
    # Legacy test-call endpoint returns 410 Gone
    assert client.post('/api/telephony/test-call', headers=h, json={'checkin_id': 'CHECKIN-fake'}).status_code == 410

    # Configurable frequency (monthly) + timezone (Asia/Kolkata -> 10:00 IST = 04:30 UTC) + duplicate prevention
    p1 = client.post('/api/calls/schedule-six-months', headers=h, json={
        'language': 'en', 'preferred_hour': 10, 'frequency': 'monthly', 'timezone_name': 'Asia/Kolkata', 'replace_existing': False
    })
    assert p1.status_code == 200, p1.text
    assert len(p1.json()['scheduled']) == 6
    assert 'T04:30:00+00:00' in p1.json()['scheduled'][0]['scheduledFor']

    p2 = client.post('/api/calls/schedule-six-months', headers=h, json={
        'language': 'en', 'preferred_hour': 10, 'frequency': 'monthly', 'timezone_name': 'Asia/Kolkata', 'replace_existing': False
    })
    assert p2.json().get('deduplicated') is True

    # Completion requires valid session_id OR documented follow-up note
    chk_id = p1.json()['scheduled'][0]['id']
    assert client.post(f'/api/browser-calls/{chk_id}/complete', headers=h, json={'notes': 'ok'}).status_code == 422

    sid = client.post('/api/sessions', headers=h, json={'language': 'en-IN'}).json()['session_id']
    assert client.post(f'/api/browser-calls/{chk_id}/complete', headers=h, json={'session_id': sid}).status_code == 200

    # Offline mother: overdue check-in remains SCHEDULED with isOverdue=True
    with db() as con:
        uid = one(con, "SELECT owner_id FROM sessions WHERE id=?", (sid,))['owner_id']
        past_dt = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        over_id = core.new_id('CHECKIN')
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, channel, missed_count, notes, updated_at)
            VALUES (?, ?, ?, 'en', 'SCHEDULED', ?, 'browser_checkin', 0, 'Offline check-in', ?)''',
            (over_id, uid, past_dt, core.now(), core.now()))
    due = client.get('/api/browser-calls/due').json()
    over_row = [d for d in due if d['id'] == over_id][0]
    assert over_row['isOverdue'] is True
    assert over_row['status'] == 'SCHEDULED'
