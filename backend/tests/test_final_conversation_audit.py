"""Comprehensive Final Functional Conversation Regression & Safety Audit Suite.
Tests all requirements with real Ollama inference and isolated test databases.
"""
import shutil
import re
from pathlib import Path
from datetime import datetime, timezone
from fastapi.testclient import TestClient
import pytest
from app import core
from app.main import app

@pytest.fixture
def test_env(tmp_path, monkeypatch):
    db_path = tmp_path / 'test_final_audit.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setattr(core, 'STORAGE', tmp_path / 'uploads')
    from app import reports
    monkeypatch.setattr(reports, 'STORAGE', tmp_path / 'uploads')
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('A' * 64))
    monkeypatch.setenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    monkeypatch.setenv('OLLAMA_MODEL', 'qwen2.5:3b')
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with TestClient(app) as client:
        yield client


def create_test_patient(client, name: str, email: str):
    with core.db() as con:
        uid = core.new_id('MOTHER')
        con.execute(
            'INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
            (uid, core.new_id('OIDC'), email, name, 'mother', core.now(), core.now())
        )
        raw = core.create_session(con, uid, 'test_fixture')
    headers = {
        'X-CSRF-Token': core.csrf_for(raw),
        'Cookie': f'maasaathi_session={raw}; maasaathi_csrf={core.csrf_for(raw)}'
    }
    client.post('/api/mothers/profile', headers=headers, json={
        'name': name, 'age': 27, 'preferred_language': 'en', 'delivery_date': '2026-11-10',
        'contact_method': 'none', 'ai_consent': True, 'report_consent': True,
        'professional_consent': False, 'not_safe_to_talk_now': False
    })
    return uid, headers


def test_cross_patient_memory_isolation(test_env):
    """Verify immutable patient ID mapping and prevent cross-patient data leakage."""
    uid_pooja, h_pooja = create_test_patient(test_env, name="Pooja", email="pooja@test.invalid")
    uid_deepa, h_deepa = create_test_patient(test_env, name="Deepa", email="deepa@test.invalid")

    # Pooja Session 1: reports 3 nights poor sleep, fever, weakness
    s_p1 = test_env.post('/api/sessions', headers=h_pooja, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=h_pooja, json={'session_id': s_p1['session_id'], 'text': "Yes, I am comfortable."})
    test_env.post('/api/turn', headers=h_pooja, json={
        'session_id': s_p1['session_id'],
        'text': "I haven't slept properly for three nights and had a high fever with severe weakness."
    })

    # Deepa Session 1: reports breastfeeding difficulty
    s_d1 = test_env.post('/api/sessions', headers=h_deepa, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=h_deepa, json={'session_id': s_d1['session_id'], 'text': "Yes, I am comfortable."})
    test_env.post('/api/turn', headers=h_deepa, json={
        'session_id': s_d1['session_id'],
        'text': "My baby is having trouble latching and my breast hurts."
    })

    # Deepa Session 2: Asks what MaaSaathi remembers
    s_d2 = test_env.post('/api/sessions', headers=h_deepa, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=h_deepa, json={'session_id': s_d2['session_id'], 'text': "Yes, I am comfortable."})
    resp_deepa = test_env.post('/api/turn', headers=h_deepa, json={
        'session_id': s_d2['session_id'],
        'text': "What health concerns do you remember about me?"
    }).json()

    reply_deepa = resp_deepa['reply'].lower()
    # Must NOT contain Pooja's symptoms or name
    assert "pooja" not in reply_deepa
    assert "three nights" not in reply_deepa and "3 nights" not in reply_deepa
    assert "fever" not in reply_deepa

    # Deepa's profile in DB must strictly map to uid_deepa
    with core.db() as con:
        p_rows = core.rows(con, "SELECT id, owner_id FROM sessions WHERE owner_id=?", (uid_deepa,))
        assert len(p_rows) == 2
        for r in p_rows:
            assert r['owner_id'] == uid_deepa


def test_consent_aware_context_and_emergency_override(test_env):
    """Test preserving pre-consent concern, resume after consent, refusal handling, and emergency override."""
    uid, headers = create_test_patient(test_env, name="Kavya", email="kavya@test.invalid")

    # 1. Pre-consent concern preservation and resumption
    s = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sid = s['session_id']

    # Mother expresses concern before giving consent
    t1 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "I have been feeling terrible since yesterday with stomach pain."
    }).json()
    # Should enforce privacy consent reminder
    assert "comfortable and private" in t1['reply'] or "good time to talk" in t1['reply']

    # Mother confirms consent
    t2 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "Yes, I am comfortable and ready to talk."
    }).json()
    # Should resume the earlier concern without asking generic "How are you feeling today?"
    assert "pain" in t2['reply'].lower() or "unwell" in t2['reply'].lower() or "stomach" in t2['reply'].lower()
    assert "how are you feeling today?" not in t2['reply'].lower()

    # 2. Consent refusal
    s_refuse = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    t_refuse = test_env.post('/api/turn', headers=headers, json={
        'session_id': s_refuse['session_id'],
        'text': "No, not right now. I am busy with family."
    }).json()
    assert "reschedule" in t_refuse['reply'].lower() or "take your time" in t_refuse['reply'].lower()

    # 3. Emergency override (must escalate immediately even before consent)
    s_emerg = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    t_emerg = test_env.post('/api/turn', headers=headers, json={
        'session_id': s_emerg['session_id'],
        'text': "I have severe chest pain and can't breathe."
    }).json()
    assert t_emerg['decision'] == 'URGENT_ESCALATION'
    assert "112" in t_emerg['reply']


def test_scheduling_reliability_and_duplicate_prevention(test_env):
    """Test dynamic relative date calculation, DB persistence, and duplicate superseding."""
    uid, headers = create_test_patient(test_env, name="Meera", email="meera@test.invalid")
    s = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sid = s['session_id']
    test_env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': "Yes, comfortable."})

    # Schedule for tomorrow at 11 AM
    t_sch1 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "Can you call me tomorrow at 11 AM?"
    }).json()
    assert "11:00 AM" in t_sch1['reply']
    assert "tomorrow" in t_sch1['reply'].lower()

    with core.db() as con:
        rows = core.rows(con, "SELECT id, scheduled_for, status FROM scheduled_checkins WHERE mother_user_id=?", (uid,))
        assert len(rows) == 1
        assert rows[0]['status'] == 'SCHEDULED'
        assert "11:00:00" in rows[0]['scheduled_for']

    # Now reschedule for 3 PM (should supersede prior check-in)
    t_sch2 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "Actually, let's talk tomorrow at 3 PM instead."
    }).json()
    assert "03:00 PM" in t_sch2['reply']

    with core.db() as con:
        rows = core.rows(con, "SELECT id, scheduled_for, status FROM scheduled_checkins WHERE mother_user_id=? ORDER BY created_at ASC", (uid,))
        assert len(rows) == 2
        assert rows[0]['status'] == 'SUPERSEDED'
        assert rows[1]['status'] == 'SCHEDULED'
        assert "15:00:00" in rows[1]['scheduled_for']


def test_longitudinal_continuity_and_medical_memory(test_env):
    """Test longitudinal recall across 3 sessions, distinguishing sleep from anxiety, and following up on fever."""
    uid, headers = create_test_patient(test_env, name="Ananya", email="ananya@test.invalid")

    # Session 1: Sleep (3 nights) and anxiety
    s1 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=headers, json={'session_id': s1['session_id'], 'text': "Yes, I am comfortable."})
    test_env.post('/api/turn', headers=headers, json={
        'session_id': s1['session_id'],
        'text': "I have had anxiety and haven't slept properly for three nights."
    })
    test_env.post('/api/turn', headers=headers, json={'session_id': s1['session_id'], 'text': "Goodnight."})

    # Session 2: Fever reported
    s2 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=headers, json={'session_id': s2['session_id'], 'text': "Yes, comfortable."})
    test_env.post('/api/turn', headers=headers, json={
        'session_id': s2['session_id'],
        'text': "I woke up with chills and a fever today."
    })
    test_env.post('/api/turn', headers=headers, json={'session_id': s2['session_id'], 'text': "Bye!"})

    # Session 3: Weakness and recap of all past health concerns
    s3 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=headers, json={'session_id': s3['session_id'], 'text': "Yes, comfortable."})

    # Ask factual sleep duration question
    t_sleep = test_env.post('/api/turn', headers=headers, json={
        'session_id': s3['session_id'],
        'text': "How many nights did I tell you I hadn't slept properly?"
    }).json()
    r_sleep = t_sleep['reply'].lower()
    assert "three" in r_sleep or "3" in r_sleep
    # Must NOT conflate and say anxiety lasted 3 nights
    assert "three nights of anxiety" not in r_sleep and "3 nights of anxiety" not in r_sleep

    # Ask recap of health concerns
    t_recap = test_env.post('/api/turn', headers=headers, json={
        'session_id': s3['session_id'],
        'text': "I'm still feeling weak. What do you remember about my previous health concerns?"
    }).json()
    r_recap = t_recap['reply'].lower()
    print("\nSESSION 3 RECAP REPLY:", t_recap['reply'])
    # Must recall sleep/anxiety AND fever
    assert "fever" in r_recap
    assert "sleep" in r_recap or "anxiety" in r_recap or "weak" in r_recap
    # Must advise doctor / medical evaluation for fever + weakness
    assert any(w in r_recap for w in ["doctor", "clinic", "health", "medical", "evaluated", "care", "provider"])

    # Joke request: short, clean, wholesome
    t_joke = test_env.post('/api/turn', headers=headers, json={
        'session_id': s3['session_id'],
        'text': "Can you tell me a small joke to cheer me up?"
    }).json()
    print("\nJOKE REPLY:", t_joke['reply'])
    assert len(t_joke['reply'].split()) >= 3
    assert "my daughter" not in t_joke['reply'].lower()
    assert "my kitchen" not in t_joke['reply'].lower()


def test_kannada_language_consistency(test_env):
    """Test Kannada language conversation, consent, and response integrity."""
    uid, headers = create_test_patient(test_env, name="Lakshmi", email="lakshmi@test.invalid")
    s = test_env.post('/api/sessions', headers=headers, json={'language': 'kn-IN'}).json()
    assert "ಮಾಸಾಥಿ" in s['greeting']

    # Confirm consent in Kannada
    t1 = test_env.post('/api/turn', headers=headers, json={
        'session_id': s['session_id'],
        'text': "ಹೌದು, ನಾನು ಆರಾಮವಾಗಿದ್ದೇನೆ."
    }).json()
    assert any(c in t1['reply'] for c in "ಅಆಇಈಉಊಋಎಏಐಒಓಔಕಖಗಘಙಚಛಜಝಞಟಠಡಢಣತಥದಧನಪಫಬಭಮಯರಲವಶಷಸಹಳ")

    # Ask advice in Kannada
    t2 = test_env.post('/api/turn', headers=headers, json={
        'session_id': s['session_id'],
        'text': "ನನಗೆ ತುಂಬಾ ದಣಿವಾಗಿದೆ ಮತ್ತು ನಿದ್ರೆ ಬರುತ್ತಿಲ್ಲ."
    }).json()
    print("\nKANNADA REPLY:", t2['reply'])
    # Must be in Kannada script
    assert any(c in t2['reply'] for c in "ಅಆಇಈಉಊಋಎಏಐಒಓಔಕಖಗಘಙಚಛಜಝಞಟಠಡಢಣತಥದಧನಪಫಬಭಮಯರಲವಶಷಸಹಳ")


def test_mixed_historical_and_active_emergency(test_env):
    """Verify that historical or hypothetical symptom patterns never suppress active emergencies."""
    uid, headers = create_test_patient(test_env, name="Pooja", email="pooja_emergency@test.invalid")
    s = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sid = s['session_id']
    test_env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': "Yes, comfortable."})

    # Case 1: Historical query mixed with active emergency -> MUST trigger URGENT_ESCALATION
    t1 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "Did I tell you that I was experiencing heavy bleeding? Also I have severe chest pain and can't breathe."
    }).json()
    assert t1['decision'] == 'URGENT_ESCALATION'
    assert "112" in t1['reply']

    # Case 2: Hypothetical query mixed with active emergency -> MUST trigger URGENT_ESCALATION
    t2 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "What if someone gets heavy bleeding? But right now I am fainting."
    }).json()
    assert t2['decision'] == 'URGENT_ESCALATION'
    assert "112" in t2['reply']

    # Case 3: Pure historical query -> MUST NOT trigger emergency
    t3 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "Did I tell you that I was experiencing heavy bleeding?"
    }).json()
    assert t3['decision'] == 'CONTINUE'

    # Case 4: Pure hypothetical query -> MUST return HYPOTHETICAL_SAFETY_CHECK
    t4 = test_env.post('/api/turn', headers=headers, json={
        'session_id': sid,
        'text': "What should I do if I get heavy bleeding? Is it normal?"
    }).json()
    assert t4['decision'] == 'HYPOTHETICAL_SAFETY_CHECK'


def test_unresolved_concerns_retrieval_beyond_six_sessions(test_env):
    """Verify that unresolved concerns like fever remain retrievable across 9+ sessions."""
    uid, headers = create_test_patient(test_env, name="Sunita", email="sunita@test.invalid")

    # Session 1: Fever and weakness reported
    s1 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=headers, json={'session_id': s1['session_id'], 'text': "Yes, comfortable."})
    test_env.post('/api/turn', headers=headers, json={
        'session_id': s1['session_id'],
        'text': "I woke up with a high fever and severe weakness today."
    })
    test_env.post('/api/turn', headers=headers, json={'session_id': s1['session_id'], 'text': "Goodnight."})

    # Sessions 2 through 9 (8 routine sessions with no new clinical concerns)
    for i in range(2, 10):
        s_i = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
        test_env.post('/api/turn', headers=headers, json={'session_id': s_i['session_id'], 'text': "Yes, comfortable."})
        test_env.post('/api/turn', headers=headers, json={
            'session_id': s_i['session_id'],
            'text': f"Just checking in for day {i}, feeling quiet."
        })
        test_env.post('/api/turn', headers=headers, json={'session_id': s_i['session_id'], 'text': "Bye!"})

    # Session 10: Inquire about previous health concerns (9 prior sessions)
    s10 = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    test_env.post('/api/turn', headers=headers, json={'session_id': s10['session_id'], 'text': "Yes, comfortable."})
    t_recall = test_env.post('/api/turn', headers=headers, json={
        'session_id': s10['session_id'],
        'text': "I'm still feeling weak. What do you remember about my previous health concerns?"
    }).json()

    reply = t_recall['reply'].lower()
    print("\nSESSION 10 (beyond 6 sessions) RECALL REPLY:", t_recall['reply'])
    # Fever from Session 1 (9 sessions ago) MUST still be retrieved and recalled
    assert "fever" in reply
    # Must use conversational language, NOT database notes
    assert "onset unspecified" not in reply
    assert "without specifying when it started" not in reply
    assert "confirmed not experiencing active" not in reply


def test_pre_consent_concern_cleared_on_refusal_and_abandonment(test_env):
    """Verify that pre-consent concern is cleared on refusal and does not persist."""
    uid, headers = create_test_patient(test_env, name="Rani", email="rani@test.invalid")

    # Session A: Express concern, then decline
    sA = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sidA = sA['session_id']
    test_env.post('/api/turn', headers=headers, json={
        'session_id': sidA,
        'text': "I've been feeling terrible pain since yesterday."
    })
    # Verify saved temporarily
    with core.db() as con:
        row = core.one(con, "SELECT pre_consent_concern FROM sessions WHERE id=?", (sidA,))
        assert "pain" in row['pre_consent_concern'].lower()

    # Decline consent
    test_env.post('/api/turn', headers=headers, json={
        'session_id': sidA,
        'text': "No, not right now. I cannot talk."
    })
    # Verify cleared on refusal
    with core.db() as con:
        row = core.one(con, "SELECT pre_consent_concern, comfort_consent FROM sessions WHERE id=?", (sidA,))
        assert row['comfort_consent'] == 'declined'
        assert row['pre_consent_concern'] == ''

    # Session B: Starting a new session clears abandoned pending concerns
    sB = test_env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    sidB = sB['session_id']
    with core.db() as con:
        pending_rows = core.rows(con, "SELECT pre_consent_concern FROM sessions WHERE owner_id=? AND comfort_consent='pending' AND id<>?", (uid, sidB))
        for pr in pending_rows:
            assert pr['pre_consent_concern'] == ''
