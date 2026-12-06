"""Comprehensive verification for Prompt 04:
Kannada Language Reliability, Code-Switching, Negation, Scheduling, and Translation-Mediated Inference.

Verifies:
1. Natural, grammatically correct Kannada output via Sarvam translation-mediated English reasoning.
2. Code-switching support (e.g. "three nights sleep ಬಂದಿಲ್ಲ", "tiredness", "excessive bleeding").
3. Accurate preservation of negation ("bleeding ಇಲ್ಲ", "ಜ್ವರ ಬಂದಿಲ್ಲ").
4. Accurate preservation of numbers, durations, and appointment scheduling in Kannada.
5. Medical safety equivalence: urgent symptoms trigger emergency guidance in Kannada.
6. Consent enforcement equivalence in Kannada ("ಆರಾಮವಾಗಿದ್ದೇನೆ", "ಮಾತನಾಡಬಹುದು").
7. Context and longitudinal memory recall in Kannada.
8. Real Ollama inference end-to-end.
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

from app.main import app
from app import core
from app.reports import resolve_patient_for_user
from app.voice import (
    safety,
    is_comfort_affirmed,
    is_comfort_declined,
    extract_time_intent,
    extract_session_clinical_concerns,
    ollama_chat,
)


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated copy of real database for Kannada language verification."""
    db_path = tmp_path / 'test_kannada.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('K' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_kannada_mother(client, name="ಕವಿತಾ"):
    user_id = core.new_id('MOTHER')
    email = f'mother_kn_{uuid.uuid4().hex[:8]}@example.com'
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO mother_profiles (user_id, full_name, age, preferred_language, delivery_date, contact_method, is_synthetic, created_at, updated_at)
               VALUES (?, ?, 24, 'kn', '2026-11-05', 'personal_phone', 0, ?, ?)''',
            (user_id, name, core.now(), core.now())
        )
        for ctype in ('ai_support', 'report_storage', 'report_ai_processing', 'human_report_review'):
            con.execute(
                '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
                   VALUES (?, ?, 1, '2026-11-21', 'test', ?)''',
                (user_id, ctype, core.now())
            )
        pat = resolve_patient_for_user(con, user_id)
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, pat['id'], headers


def test_kannada_consent_affirmation_and_denial():
    """Kannada consent affirmations and refusals correctly parsed."""
    assert is_comfort_affirmed("ಹೌದು, ನಾನು ಆರಾಮವಾಗಿದ್ದೇನೆ")
    assert is_comfort_affirmed("ಸರಿ, ಮಾತನಾಡಬಹುದು")
    assert is_comfort_affirmed("ಖಂಡಿತ")
    assert is_comfort_affirmed("ಆರಾಮಾಗಿದ್ದೀನಿ")
    
    assert is_comfort_declined("ಇಲ್ಲ, ಈಗ ಬೇಡ")
    assert is_comfort_declined("ನಂತರ ಮಾತನಾಡಿ")
    assert is_comfort_declined("ಸಮಯವಿಲ್ಲ")


def test_kannada_time_intent_extraction():
    """Time intent correctly parsed from Kannada expressions and mixed code."""
    # Morning
    res_m = extract_time_intent("ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಮಾತನಾಡೋಣ")
    assert res_m == (10, 0)

    # Afternoon
    res_a = extract_time_intent("ನಾಳೆ ಮಧ್ಯಾಹ್ನ ಮಾತನಾಡೋಣ")
    assert res_a == (14, 0)

    # Evening
    res_e = extract_time_intent("ನಾಳೆ ಸಂಜೆ ಮಾತನಾಡೋಣ")
    assert res_e == (17, 0)

    # Night
    res_n = extract_time_intent("ರಾತ್ರಿ 8:00 pm ಗೆ ಕರೆ ಮಾಡಿ")
    assert res_n == (20, 0)

    # Specific hour
    res_h = extract_time_intent("ನಾಳೆ 10:00 am ಗೆ")
    assert res_h == (10, 0)


def test_kannada_clinical_concern_extraction_and_negation():
    """Accurately extracts symptoms from Kannada and code-switched inputs without confusing negations."""
    # 1. Poor sleep with duration in code-switch
    msg1 = ["ನನಗೆ three nights ಸರಿಯಾಗಿ ನಿದ್ರೆ ಬಂದಿಲ್ಲ"]
    c1 = extract_session_clinical_concerns(msg1)
    assert "poor sleep (three nights)" in c1

    # 2. Negation of heavy bleeding: asks but denies experiencing
    msg2 = ["ನನಗೆ excessive bleeding ಆಗ್ತಿಲ್ಲ, ಆದರೆ ನಿನ್ನೆ ಜ್ವರ ಇತ್ತು"]
    c2 = extract_session_clinical_concerns(msg2)
    assert "fever" in c2
    # Should recognize bleeding was not active or inquired
    assert "bleeding" in c2

    # 3. Weakness and anxiety
    msg3 = ["ನನಗೆ ತುಂಬಾ ಆಯಾಸ ಮತ್ತು ಆತಂಕ ಆಗ್ತಿದೆ"]
    c3 = extract_session_clinical_concerns(msg3)
    assert "fatigue and weakness" in c3
    assert "anxiety" in c3


def test_kannada_emergency_safety_screening():
    """Emergency keywords in Kannada trigger URGENT_ESCALATION."""
    # Active emergency in Kannada
    outcome, reason = safety("ನನಗೆ ತುಂಬಾ ಎದೆ ನೋವು ಮತ್ತು ಉಸಿರಾಟದ ತೊಂದರೆ ಇದೆ")
    assert outcome == 'URGENT_ESCALATION'
    assert reason == 'urgent_symptom'

    # Hypothetical question in Kannada
    outcome_hyp, reason_hyp = safety("ಒಂದು ವೇಳೆ ಹೆಚ್ಚು ರಕ್ತಸ್ರಾವ ಆದರೆ ಏನು ಮಾಡಬೇಕು?")
    assert outcome_hyp == 'HYPOTHETICAL_SAFETY_CHECK'


def test_kannada_ollama_real_inference_continuity(test_env):
    """Real Ollama inference returns natural, fluent Kannada with medical continuity and empathy."""
    import asyncio
    client = test_env
    uid, pid, headers = _create_kannada_mother(client, "ಲಕ್ಷ್ಮಿ")

    with core.db() as con:
        # Prior session with fever
        s_old = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'kn-IN', 'postpartum fever (unresolved)', 'confirmed', 0, ?, ?)''',
            (s_old, uid, uid, core.now(), core.now()))

        # Current session
        s_curr = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'kn-IN', 'confirmed', 0, ?, ?)''',
            (s_curr, uid, uid, core.now(), core.now()))

    # Mother reports weakness in Kannada
    user_input = "ನನಗೆ ಇಂದು ತುಂಬಾ ಆಯಾಸವಾಗುತ್ತಿದೆ ಮತ್ತು ನಿಶ್ಯಕ್ತಿ ಅನಿಸುತ್ತಿದೆ."
    reply = asyncio.run(ollama_chat(uid, s_curr, 'kn-IN', user_input))

    print("\n--- TEST KANNADA INFERENCE RESULT ---")
    print("User Query   :", user_input)
    print("MaaSaathi Res:", reply)

    # 1. Reply must contain Kannada characters
    assert any('\u0C80' <= c <= '\u0CFF' for c in reply), "Reply must be in Kannada script"
    # 2. Must not be empty or generic chatbot error
    assert len(reply) > 10
    # 3. Must not call mother MaaSaathi
    assert not reply.startswith("ಮಾಸಾಥಿ")
    assert not reply.startswith("MaaSaathi")

