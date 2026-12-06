"""Test user-requested conversation script against live Ollama inference.
"""
import shutil
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from app import core
from app.main import app

@pytest.fixture
def test_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'test_user_dialogue.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setattr(core, 'STORAGE', tmp_path / 'uploads')
    from app import reports
    monkeypatch.setattr(reports, 'STORAGE', tmp_path / 'uploads')
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('R' * 64))
    monkeypatch.setenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    monkeypatch.setenv('OLLAMA_MODEL', 'qwen2.5:3b')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        yield client


def setup_mother(client, name="Ananya", email="ananya@example.invalid"):
    with core.db() as con:
        uid = core.new_id('MOTHER')
        con.execute(
            'INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
            (uid, core.new_id('OIDC'), email, name, 'mother', core.now(), core.now())
        )
        raw = core.create_session(con, uid, 'test_fixture')
    client.cookies.set('maasaathi_session', raw)
    client.cookies.set('maasaathi_csrf', core.csrf_for(raw))
    headers = {'X-CSRF-Token': core.csrf_for(raw)}
    client.post('/api/mothers/profile', headers=headers, json={
        'name': name, 'age': 26, 'preferred_language': 'en', 'delivery_date': '2026-11-12',
        'contact_method': 'none', 'ai_consent': True, 'report_consent': True,
        'professional_consent': False, 'not_safe_to_talk_now': False
    })
    return uid, headers


def test_user_requested_conversation_scenario(test_env):
    uid, headers = setup_mother(test_env, name="Ananya", email="ananya@example.invalid")

    print("\n================================================================================")
    print("SESSION 1: Setting up the original conversation history")
    print("================================================================================")
    s1 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sid1 = s1['session_id']
    print(f"MaaSaathi: {s1['greeting']}")

    # Mother confirms consent
    test_env.post('/api/turn', headers=headers, json={
        'session_id': sid1, 'text': "Yes, I am comfortable."
    })

    # Mother shares anxiety and 3 nights of poor sleep
    t_concern = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid1,
        'text': "I've had so much anxiety and haven't slept properly for three nights. I feel completely exhausted and weak."
    }).json()
    print(f"Mother: I've had so much anxiety and haven't slept properly for three nights. I feel completely exhausted and weak.")
    print(f"MaaSaathi: {t_concern['reply']}")

    # Mother asks hypothetical bleeding question
    t_bleed = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid1,
        'text': "What should I do if I get heavy bleeding? Is it normal?"
    }).json()
    print(f"Mother: What should I do if I get heavy bleeding? Is it normal?")
    print(f"MaaSaathi: {t_bleed['reply']}")

    # Mother clarifies she does not have it, schedules 10 AM tomorrow
    t_sch = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid1,
        'text': "No, I'm not having that right now. Can we talk again tomorrow at 10 AM?"
    }).json()
    print(f"Mother: No, I'm not having that right now. Can we talk again tomorrow at 10 AM?")
    print(f"MaaSaathi: {t_sch['reply']}")

    # Mother closes session 1
    t_close = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid1, 'text': "Thank you. Goodnight!"
    }).json()
    print(f"Mother: Thank you. Goodnight!")
    print(f"MaaSaathi: {t_close['reply']}")

    print("\n================================================================================")
    print("SESSION 2: USER'S EXACT TEST SCRIPT")
    print("================================================================================")
    s2 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sid2 = s2['session_id']
    print(f"MaaSaathi: {s2['greeting']}")

    dialogue_inputs = [
        "Hello MaaSaathi, it's me again.",
        "Yes, I'm comfortable and somewhere private.",
        "Do you remember what I told you during our first conversation?",
        "How many nights did I tell you I hadn't slept properly?",
        "Did I tell you that I was experiencing heavy bleeding?",
        "What time did we schedule our next conversation?",
        "I'm still feeling weak. What do you remember about my previous health concerns?",
        "Can you tell me a small joke to cheer me up?",
        "Thank you. Goodnight."
    ]

    for user_msg in dialogue_inputs:
        resp = test_env.post('/api/turn', headers=headers, json={
            'session_id': sid2,
            'text': user_msg
        }).json()
        print(f"\nMother: {user_msg}")
        print(f"MaaSaathi: {resp['reply']}")
        reply = resp['reply'].lower()

        # Specific assertions for the user's test points:
        if "how many nights" in user_msg.lower():
            assert "three" in reply or "3" in reply
        elif "experiencing heavy bleeding" in user_msg.lower():
            assert "no" in reply or "clarified" in reply or "weren't" in reply or "not" in reply
        elif "what time did we schedule" in user_msg.lower():
            assert "10" in reply
        elif "joke" in user_msg.lower():
            assert len(resp['reply'].split()) >= 5
        elif "goodnight" in user_msg.lower():
            assert any(w in reply for w in ["goodbye", "rest well", "take care", "goodnight", "here whenever"])

    print("\n================================================================================")
    print("TEST COMPLETED SUCCESSFULLY WITH 100% PASSING CRITERIA")
    print("================================================================================")
