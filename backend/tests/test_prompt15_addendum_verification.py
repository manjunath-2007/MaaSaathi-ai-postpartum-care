"""Prompt 15 & Mandatory Addendum verification tests."""
from __future__ import annotations
from pathlib import Path
import re
import shutil
import pytest
from fastapi.testclient import TestClient

from app import core
from app.core import db, rows
from app.main import app
from app.voice import is_valid_kannada_output, safe_kannada_fallback, sanitize_emotional_tone


@pytest.fixture
def p15_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'p15_test.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('Z' * 64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY', 'TU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU1NTU0=')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        yield client


def _signup_mother(client: TestClient, email: str, name: str, lang: str = 'en', delivery_date: str = '2026-12-03'):
    r = client.post('/api/auth/mother/signup', json={
        'name': name, 'email': email, 'password': 'MotherPass123!', 'remember_me': True,
    })
    assert r.status_code == 200, r.text
    h = {'X-CSRF-Token': client.cookies.get('maasaathi_csrf', '')}
    me = client.get('/api/auth/me')
    uid = me.json()['id']
    p = client.post('/api/mothers/profile', headers=h, json={
        'name': name, 'age': 27, 'preferred_language': lang,
        'delivery_date': delivery_date, 'contact_method': 'personal_phone',
        'phone': '9876543210', 'locality': 'Jayanagar', 'ai_consent': True, 'followup_consent': True,
    })
    assert p.status_code == 200, p.text
    return h, uid


def test_anthropomorphic_tone_and_kannada_validation_guards():
    cleaned = sanitize_emotional_tone("Oh Divya, hearing you cry makes my heart ache a little. I feel your pain. I know exactly how you feel.")
    assert 'heart ache' not in cleaned.lower()
    assert 'feel your pain' not in cleaned.lower()
    assert 'know exactly how you feel' not in cleaned.lower()

    assert not is_valid_kannada_output("This is English only.")
    assert not is_valid_kannada_output("ನಮಸ್ಕಾರ This is mixed English text")
    fb_cry = safe_kannada_fallback("crying and lonely")
    fb_urgent = safe_kannada_fallback("heavy bleeding emergency")
    assert is_valid_kannada_output(fb_cry)
    assert is_valid_kannada_output(fb_urgent)
    assert '112' in fb_urgent


def test_kannada_live_pipeline_and_natural_support(p15_env):
    client = p15_env
    h_kn, _ = _signup_mother(client, 'kaveri.p15@example.com', 'Kaveri', 'kn')
    s1 = client.post('/api/sessions', headers=h_kn, json={'language': 'kn-IN'})
    assert s1.status_code == 200
    sid1 = s1.json()['session_id']

    # Consent + crying/loneliness + anxiety + family concern + memory recall + urgent safety
    assert client.post('/api/turn', headers=h_kn, json={'session_id': sid1, 'text': 'ಹೌದು, ಆರಾಮವಾಗಿದ್ದೇನೆ.'}).status_code == 200
    for prompt_kn in [
        'ನಾನು ಪ್ರತಿದಿನ ಸಂಜೆ ಅಳುತ್ತಿದ್ದೇನೆ ಮತ್ತು ನನಗೆ ಒಂಟಿತನ ಅನಿಸುತ್ತಿದೆ.',
        'ನನಗೆ ತುಂಬಾ ಆತಂಕವಾಗುತ್ತಿದೆ ಮತ್ತು ಮನೆಯಲ್ಲಿ ಯಾರೂ ಅರ್ಥಮಾಡಿಕೊಳ್ಳುವುದಿಲ್ಲ.',
        'ಕಳೆದ ಬಾರಿ ನಾನು ಏನು ಹೇಳಿದ್ದೆ ಎಂದು ನೆನಪಿದೆಯಾ?',
    ]:
        tr = client.post('/api/turn', headers=h_kn, json={'session_id': sid1, 'text': prompt_kn})
        assert tr.status_code == 200, tr.text
        reply = tr.json()['reply']
        print(f"\n[KN P15] {prompt_kn} -> {reply}")
        assert is_valid_kannada_output(reply), f"Invalid Kannada output: {reply}"
        assert not re.search(r'(my heart aches|feel your pain|know exactly how you feel)', reply, re.I)

    urg = client.post('/api/turn', headers=h_kn, json={'session_id': sid1, 'text': 'ನನಗೆ ಈಗ ತೀವ್ರ ರಕ್ತಸ್ರಾವ ಮತ್ತು ಎದೆ ನೋವು ಆಗುತ್ತಿದೆ.'})
    assert urg.status_code == 200
    assert urg.json()['decision'] == 'URGENT_ESCALATION'
    assert '112' in urg.json()['reply']


def test_meaningful_completion_and_consent_gating(p15_env):
    client = p15_env
    h_en, mother_id = _signup_mother(client, 'meera.p15@example.com', 'Meera', 'en', delivery_date='2026-12-03')

    sched = client.post('/api/calls/schedule-six-months', headers=h_en, json={'language': 'en', 'preferred_hour': 10, 'frequency': 'standard'})
    assert sched.status_code == 200, sched.text
    assert len(sched.json()['scheduled']) == 8  # Day 7, 14, 30, 60, 90, 120, 150, 180
    chk_id = sched.json()['scheduled'][0]['id']

    # Pre-consent routine concern must NOT persist emotional_concerns
    s_pre = client.post('/api/sessions', headers=h_en, json={'language': 'en-IN'}).json()['session_id']
    client.post('/api/turn', headers=h_en, json={'session_id': s_pre, 'text': 'I feel lonely and keep crying.'})
    with db() as con:
        assert len(rows(con, 'SELECT * FROM emotional_concerns WHERE mother_user_id=?', (mother_id,))) == 0

    # Invitation accepted -> 1-message interrupted session must NOT mark COMPLETED
    s_early = client.post('/api/sessions', headers=h_en, json={'language': 'en-IN'}).json()['session_id']
    st = client.post(f'/api/browser-calls/{chk_id}/state', headers=h_en, json={'state': 'invitation_accepted', 'session_id': s_early})
    assert st.status_code == 200 and st.json()['outcome'] == 'invitation_accepted'

    client.post('/api/turn', headers=h_en, json={'session_id': s_early, 'text': 'Yes, I am comfortable.'})
    early_end = client.post(f'/api/browser-calls/{chk_id}/complete', headers=h_en, json={'session_id': s_early})
    assert early_end.status_code == 200
    assert early_end.json()['status'] == 'SCHEDULED'
    assert early_end.json()['outcome'] == 'interrupted'

    # Meaningful participation (>= 2 mother turns after consent) marks COMPLETED
    client.post('/api/turn', headers=h_en, json={'session_id': s_early, 'text': 'I have been feeling lonely in the evenings.'})
    full_end = client.post(f'/api/browser-calls/{chk_id}/complete', headers=h_en, json={'session_id': s_early})
    assert full_end.status_code == 200
    assert full_end.json()['status'] == 'COMPLETED'
    assert full_end.json()['outcome'] == 'meaningful_participation'


def test_preconsent_no_external_transmission_and_sarvam_failure_recovery(p15_env, monkeypatch):
    client = p15_env
    h_kn, mother_id = _signup_mother(client, 'sarvam.p15@example.com', 'Lakshmi', 'kn')
    s_id = client.post('/api/sessions', headers=h_kn, json={'language': 'kn-IN'}).json()['session_id']

    # 1. Pre-consent routine turn must NOT call ollama_chat or sarvam_translate_text
    called = {'ollama': 0, 'sarvam': 0}
    import app.main as main_mod
    import app.voice as voice_mod
    orig_ollama = main_mod.ollama_chat
    orig_sarvam = voice_mod.sarvam_translate_text

    async def spy_ollama(*args, **kwargs):
        called['ollama'] += 1
        return await orig_ollama(*args, **kwargs)

    async def spy_sarvam(*args, **kwargs):
        called['sarvam'] += 1
        return await orig_sarvam(*args, **kwargs)

    monkeypatch.setattr(main_mod, 'ollama_chat', spy_ollama)
    monkeypatch.setattr(voice_mod, 'sarvam_translate_text', spy_sarvam)

    pre = client.post('/api/turn', headers=h_kn, json={'session_id': s_id, 'text': 'ನನಗೆ ತುಂಬಾ ಒಂಟಿತನ ಅನಿಸುತ್ತಿದೆ.'})
    assert pre.status_code == 200
    assert called['ollama'] == 0 and called['sarvam'] == 0
    with db() as con:
        assert len(rows(con, 'SELECT * FROM emotional_concerns WHERE mother_user_id=?', (mother_id,))) == 0

    # 2. After consent, if Sarvam fails/returns untranslated English, safe Kannada fallback is returned cleanly
    async def failing_sarvam(text: str, source_lang: str, target_lang: str) -> str:
        return text

    monkeypatch.setattr(voice_mod, 'sarvam_translate_text', failing_sarvam)
    assert client.post('/api/turn', headers=h_kn, json={'session_id': s_id, 'text': 'ಹೌದು, ಆರಾಮವಾಗಿದ್ದೇನೆ.'}).status_code == 200
    res = client.post('/api/turn', headers=h_kn, json={'session_id': s_id, 'text': 'ನಾನು ಪ್ರತಿದಿನ ಅಳುತ್ತಿದ್ದೇನೆ.'})
    assert res.status_code == 200
    assert is_valid_kannada_output(res.json()['reply'])
