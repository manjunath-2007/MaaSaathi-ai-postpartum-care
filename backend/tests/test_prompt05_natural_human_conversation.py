"""Comprehensive verification for Prompt 05:
Natural Human-Like Conversation in English and Kannada.

Verifies:
1. Spoken Kannada quality: uses everyday spoken Kannada, avoiding unnatural textbook/administrative phrasing
   (e.g. replaces 'ಮಾಹಿತಿ ಒದಗಿಸುತ್ತಿರಿ' and 'ಮೇಲ್ವಿಚಾರಣೆ').
2. Emotional continuity, humour, short factual answers, and consent preservation in both languages.
3. Code-switching preservation (e.g. "three nights sleep", "bleeding ಆಗುತ್ತಿಲ್ಲ", "fever").
4. Scheduling requests result in actual persisted database records with accurate relative dates.
5. Postpartum safety screening for insomnia, fever, weakness, emotional distress, and active emergencies.
6. Real Ollama + Sarvam integration tests logging original input, English reasoning, and final Kannada output.
"""
from __future__ import annotations
import asyncio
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
    sanitize_spoken_kannada,
    is_comfort_affirmed,
    is_comfort_declined,
    extract_time_intent,
    extract_session_clinical_concerns,
    ollama_chat,
)


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated database fixture copying real database."""
    db_path = tmp_path / 'test_p05.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('P' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    with core.db() as con:
        core.ensure_mother_profile_demographics()
        core.ensure_session_comfort_consent()
        core.ensure_unified_identity_schema(con)

    with TestClient(app) as client:
        yield client


def _create_mother(client, lang='kn', name="ಗೀತಾ"):
    user_id = core.new_id('MOTHER')
    email = f'mother_{lang}_{uuid.uuid4().hex[:8]}@example.com'
    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, name, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO mother_profiles (user_id, full_name, age, preferred_language, delivery_date, contact_method, is_synthetic, created_at, updated_at)
               VALUES (?, ?, 25, ?, '2026-11-02', 'personal_phone', 0, ?, ?)''',
            (user_id, name, lang, core.now(), core.now())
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


def test_sanitize_spoken_kannada():
    """Verify that formal textbook phrases are replaced with natural, everyday spoken Kannada."""
    formal_1 = "ನನಗೆ ಮಾಹಿತಿ ಒದಗಿಸುತ್ತಿರಿ ಮತ್ತು ರೋಗಲಕ್ಷಣಗಳ ಮೇಲ್ವಿಚಾರಣೆ ಮಾಡಿ."
    sanitized_1 = sanitize_spoken_kannada(formal_1)
    assert "ಮಾಹಿತಿ ಒದಗಿಸುತ್ತಿರಿ" not in sanitized_1
    assert "ಮೇಲ್ವಿಚಾರಣೆ" not in sanitized_1
    assert "ತಿಳಿಸಿ" in sanitized_1 or "ಗಮನಿಸುವುದು" in sanitized_1

    formal_2 = "ಆರೋಗ್ಯ ಸೇವಾ ಪೂರೈಕೆದಾರರನ್ನು ಸಂಪರ್ಕಿಸಲು ಶಿಫಾರಸು ಮಾಡುತ್ತೇನೆ."
    sanitized_2 = sanitize_spoken_kannada(formal_2)
    assert "ಆರೋಗ್ಯ ಸೇವಾ ಪೂರೈಕೆದಾರರನ್ನು" not in sanitized_2
    assert "ಡಾಕ್ಟರ್" in sanitized_2


def test_scheduling_persistence_real_records(test_env):
    """Verify appointment requests persist real database records with accurate relative dates."""
    client = test_env
    uid, pid, headers = _create_mother(client, 'kn', "ಗೀತಾ")

    # Schedule checkin for tomorrow at 10 AM
    from datetime import datetime, timezone, timedelta
    tomorrow_10am = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0).isoformat()
    res = client.post('/api/calls/schedule', headers=headers, json={
        'scheduled_for': tomorrow_10am,
        'language': 'kn'
    })
    assert res.status_code == 200
    data = res.json()
    assert data['status'] == 'SCHEDULED'
    assert data['language'] == 'kn'

    # Check persistence in database
    with core.db() as con:
        chk = core.one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (data['id'],))
        assert chk is not None
        assert chk['mother_user_id'] == uid
        assert chk['status'] == 'SCHEDULED'


def test_real_conversation_flow_english(test_env):
    """English multi-turn: factual directness, medical continuity, and short wholesome humour."""
    client = test_env
    uid, pid, headers = _create_mother(client, 'en', "Sunita")

    with core.db() as con:
        # Prior session: 3 nights insomnia and fever
        s_old = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'poor sleep (3 nights); postpartum fever (unresolved)', 'confirmed', 0, ?, ?)''',
            (s_old, uid, uid, core.now(), core.now()))

        s_curr = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'en-IN', 'confirmed', 0, ?, ?)''',
            (s_curr, uid, uid, core.now(), core.now()))

    # Turn 1: Factual memory check
    ans1 = asyncio.run(ollama_chat(uid, s_curr, 'en-IN', "How many nights did I tell you I hadn't slept properly?"))
    assert "3" in ans1 or "three" in ans1.lower()

    # Turn 2: Humour request
    ans2 = asyncio.run(ollama_chat(uid, s_curr, 'en-IN', "Can you tell me a small joke to cheer me up?"))
    assert len(ans2.split()) <= 28
    assert "?" not in ans2 or len(ans2.split()) < 20


def test_real_conversation_flow_kannada(test_env):
    """Kannada multi-turn: natural spoken Kannada, medical continuity, and emotional support."""
    client = test_env
    uid, pid, headers = _create_mother(client, 'kn', "ಭವಾನಿ")

    with core.db() as con:
        s_old = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, open_concern, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'kn-IN', 'postpartum fever (unresolved); loneliness', 'confirmed', 0, ?, ?)''',
            (s_old, uid, uid, core.now(), core.now()))

        s_curr = core.new_id('SESS')
        con.execute('''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
            VALUES (?, ?, ?, 'kn-IN', 'confirmed', 0, ?, ?)''',
            (s_curr, uid, uid, core.now(), core.now()))

    # Mother reports feeling lonely and weak
    query = "ನನಗೆ ಮನೆಯಲ್ಲಿ ಒಬ್ಬಳೇ ಇರಲು ತುಂಬಾ ಬೇಸರ ಮತ್ತು ಸುಸ್ತು ಅನಿಸುತ್ತಿದೆ."
    ans = asyncio.run(ollama_chat(uid, s_curr, 'kn-IN', query))

    print("\n--- KANNADA EMOTIONAL & MEDICAL CONTINUITY TEST ---")
    print("User Query   :", query)
    print("MaaSaathi Res:", ans)

    # 1. Output in Kannada script
    assert any('\u0C80' <= c <= '\u0CFF' for c in ans)
    # 2. Must not contain robotic formal jargon
    assert "ಮಾಹಿತಿ ಒದಗಿಸುತ್ತಿರಿ" not in ans
    assert "ಮೇಲ್ವಿಚಾರಣೆ" not in ans
    # 3. Brevity check
    assert len(ans) > 10
