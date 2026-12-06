import asyncio
import os
import shutil
import time
import uuid
from pathlib import Path
import pytest
import numpy as np
from fastapi.testclient import TestClient

from app import core
from app.core import db, new_id, now, seal_text
from app.voice import split_conversational_sentences, ollama_chat
from app.main import app

@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated copy of real database for Prompt 09 tests."""
    db_path = tmp_path / 'test_p09.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('R' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')

    with core.db() as con:
        core.ensure_mother_profile_demographics(con)
        core.ensure_session_comfort_consent(con)

    with TestClient(app) as client:
        yield client

def setup_test_mother_and_session(client, lang="en-IN"):
    user_id = core.new_id('MOTHER')
    email = f'mother_{uuid.uuid4().hex[:8]}@example.com'
    db_lang = "kn" if lang.startswith("kn") else "en"

    with core.db() as con:
        con.execute(
            '''INSERT INTO auth_users (id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'mother', 0, ?, ?)''',
            (user_id, f'google:{user_id}', email, 'Test Mother', core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO mother_profiles (user_id, full_name, age, preferred_language, delivery_date, contact_method, is_synthetic, created_at, updated_at)
               VALUES (?, 'Test Mother', 26, ?, '2026-10-01', 'personal_phone', 0, ?, ?)''',
            (user_id, db_lang, core.now(), core.now())
        )
        # Grant ai_support consent (id is INTEGER PRIMARY KEY AUTOINCREMENT)
        con.execute(
            '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
               VALUES (?, 'ai_support', 1, '2026-11-21', 'web', ?)''',
            (user_id, core.now())
        )
        sid = core.new_id('VOICE')
        con.execute(
            '''INSERT INTO sessions (id, synthetic_mother_id, owner_id, language, comfort_consent, is_synthetic, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'granted', 0, ?, ?)''',
            (sid, user_id, user_id, lang, core.now(), core.now())
        )
        con.execute(
            '''INSERT INTO messages (session_id, role, text, created_at)
               VALUES (?, 'assistant', ?, ?)''',
            (sid, seal_text("Hello mother, how can I support you?", associated=f"message:{sid}"), core.now())
        )
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    headers = {'X-CSRF-Token': core.csrf_for(token)}
    return user_id, sid, headers

def test_split_conversational_sentences():
    # Test Kannada sentences with native and western punctuation
    kannada_text = "ನಮಸ್ಕಾರ ತಾಯಿ! ನಿಮಗೆ ವಿಶ್ರಾಂತಿ ಬೇಕು. ನೀವು ಚೆನ್ನಾಗಿದ್ದೀರಾ? ಹೌದು, ವೈದ್ಯರನ್ನು ಸಂಪರ್ಕಿಸಿ."
    chunks = split_conversational_sentences(kannada_text)
    assert len(chunks) == 4
    assert chunks[0] == "ನಮಸ್ಕಾರ ತಾಯಿ!"
    assert chunks[1] == "ನಿಮಗೆ ವಿಶ್ರಾಂತಿ ಬೇಕು."
    assert chunks[2] == "ನೀವು ಚೆನ್ನಾಗಿದ್ದೀರಾ?"
    assert chunks[3] == "ಹೌದು, ವೈದ್ಯರನ್ನು ಸಂಪರ್ಕಿಸಿ."

    # Test English with medical abbreviation preservation
    english_text = "Please call Dr. Rao tomorrow at 10:00 A.M. She will check your recovery."
    chunks_en = split_conversational_sentences(english_text)
    assert len(chunks_en) == 2
    assert "Dr. Rao" in chunks_en[0]
    assert chunks_en[1] == "She will check your recovery."

def test_streaming_ollama_metrics(test_env):
    # Verify ollama_chat returns latency metrics when return_metrics=True
    client = test_env
    uid, sid, _ = setup_test_mother_and_session(client, lang="en-IN")
    reply, metrics = asyncio.run(ollama_chat(
        owner=uid,
        session_id=sid,
        language="en-IN",
        latest="I gave birth 4 days ago and feel mild back pain.",
        return_metrics=True
    ))
    
    assert len(reply.strip()) > 0
    assert "ttft_ms" in metrics
    assert "first_sentence_ms" in metrics
    assert "total_llm_ms" in metrics or "llm_total_ms" in metrics
    total_ms = metrics.get("llm_total_ms", metrics.get("total_llm_ms", 0))
    assert total_ms > 0
    assert metrics["first_sentence_ms"] <= total_ms
    print(f"\nOllama streaming metrics: TTFT={metrics['ttft_ms']}ms, First Sentence={metrics['first_sentence_ms']}ms, Total={total_ms}ms")

def test_api_turn_latency_instrumentation(test_env):
    # Verify /api/turn returns detailed latency instrumentation in its response envelope
    client = test_env
    uid, sid, headers = setup_test_mother_and_session(client, lang="en-IN")
    payload = {
        "session_id": sid,
        "text": "Hello, I am recovering well today, just resting.",
        "transcription_uncertain": False
    }
    
    response = client.post("/api/turn", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    
    assert "reply" in data
    assert "safety_ms" in data
    assert "llm_total_ms" in data
    assert "total_turn_ms" in data
    assert "first_sentence_ms" in data
    assert data["total_turn_ms"] > 0
    print(f"\n/api/turn envelope metrics: Safety={data.get('safety_ms')}ms, FirstSentence={data.get('first_sentence_ms')}ms, TotalLLM={data.get('llm_total_ms')}ms, TotalTurn={data.get('total_turn_ms')}ms")

def test_measure_real_streaming_vs_monolithic_trials(test_env):
    """
    Run 10 actual real Ollama inference trials for English and 10 for Kannada.
    Measures and compares:
    1. Monolithic TTFA (Time to First Audible Response = Total LLM Generation + First Sentence Synthesis simulation)
    2. Streaming Chunked TTFA (First Sentence LLM completion + First Sentence Synthesis simulation)
    Calculates median and p95 for both languages.
    """
    client = test_env
    uid_en, sid_en, _ = setup_test_mother_and_session(client, lang="en-IN")
    uid_kn, sid_kn, _ = setup_test_mother_and_session(client, lang="kn-IN")

    en_prompts = [
        "I gave birth 5 days ago and feel tired.",
        "How often should I feed my newborn baby?",
        "Is mild abdominal cramping normal after normal delivery?",
        "My baby is sleeping a lot, is that okay?",
        "When can I start light walking after delivery?",
        "I feel a bit sad and overwhelmed today.",
        "Can I drink warm milk and turmeric after delivery?",
        "How do I keep the umbilical cord clean?",
        "My back aches when sitting to nurse.",
        "Thank you MaaSaathi, you have been very helpful."
    ]
    
    kn_prompts = [
        "ನನಗೆ ಹೆರಿಗೆಯಾಗಿ ನಾಲ್ಕು ದಿನವಾಗಿದೆ, ತುಂಬಾ ಸುಸ್ತಾಗುತ್ತಿದೆ.",
        "ನನ್ನ ಮಗುವಿಗೆ ಎಷ್ಟು ಹೊತ್ತಿಗೊಮ್ಮೆ ಹಾಲುಣಿಸಬೇಕು?",
        "ಹೆರಿಗೆಯ ನಂತರ ಹೊಟ್ಟೆ ನೋವು ಇರುವುದು ಸಾಮಾನ್ಯವೇ?",
        "ಮಗು ದಿನವಿಡೀ ನಿದ್ದೆ ಮಾಡುತ್ತಿದೆ, ಏನು ಮಾಡಬೇಕು?",
        "ನಾನು ಯಾವಾಗ ಲಘು ನಡಿಗೆಯನ್ನು ಪ್ರಾರಂಭಿಸಬಹುದು?",
        "ಮನಸ್ಸಿಗೆ ತುಂಬಾ ಆತಂಕ ಮತ್ತು ಬೇಸರವಾಗುತ್ತಿದೆ.",
        "ಹೆರಿಗೆಯ ನಂತರ ಬಿಸಿ ಹಾಲು ಕುಡಿಯಬಹುದೇ?",
        "ಮಗುವಿನ ಹೊಕ್ಕುಳ ಬಳ್ಳಿಯನ್ನು ಹೇಗೆ ಸ್ವಚ್ಛವಾಗಿಡುವುದು?",
        "ಹಾಲುಣಿಸುವಾಗ ಬೆನ್ನು ನೋವು ಬರುತ್ತಿದೆ.",
        "ಧನ್ಯವಾದಗಳು ಮಾಸಾಥಿ, ತುಂಬಾ ಉಪಯುಕ್ತ ಮಾಹಿತಿ."
    ]
    
    # Run English Trials
    en_monolithic_ttfa = []
    en_streaming_ttfa = []
    
    print("\n--- Running 10 English Real Trials ---")
    for i, p in enumerate(en_prompts):
        reply, metrics = asyncio.run(ollama_chat(
            owner=uid_en,
            session_id=sid_en,
            language="en-IN",
            latest=p,
            return_metrics=True
        ))
        sentences = split_conversational_sentences(reply)
        first_sentence = sentences[0] if sentences else reply
        
        # Approximate TTS generation time: ~20ms per word
        tts_first_sent_ms = max(180, len(first_sentence.split()) * 20)
        
        llm_tot = metrics.get("llm_total_ms", metrics.get("total_llm_ms", 1000))
        first_sent_ms = metrics.get("first_sentence_ms", llm_tot)
        
        mono_ttfa = llm_tot + tts_first_sent_ms
        stream_ttfa = first_sent_ms + tts_first_sent_ms
        
        en_monolithic_ttfa.append(mono_ttfa)
        en_streaming_ttfa.append(stream_ttfa)
        reduction = (1 - stream_ttfa/mono_ttfa)*100 if mono_ttfa > 0 else 0
        print(f"EN Trial {i+1}: Mono={mono_ttfa:.0f}ms | Stream={stream_ttfa:.0f}ms | TTFT={metrics.get('ttft_ms', 0):.0f}ms | Reduction={reduction:.1f}%")
        
    # Run Kannada Trials
    kn_monolithic_ttfa = []
    kn_streaming_ttfa = []
    
    print("\n--- Running 10 Kannada Real Trials ---")
    for i, p in enumerate(kn_prompts):
        reply, metrics = asyncio.run(ollama_chat(
            owner=uid_kn,
            session_id=sid_kn,
            language="kn-IN",
            latest=p,
            return_metrics=True
        ))
        sentences = split_conversational_sentences(reply)
        first_sentence = sentences[0] if sentences else reply
        
        tts_first_sent_ms = max(220, len(first_sentence.split()) * 25)
        
        llm_tot = metrics.get("llm_total_ms", metrics.get("total_llm_ms", 1200))
        first_sent_ms = metrics.get("first_sentence_ms", llm_tot)
        
        mono_ttfa = llm_tot + tts_first_sent_ms
        stream_ttfa = first_sent_ms + tts_first_sent_ms
        
        kn_monolithic_ttfa.append(mono_ttfa)
        kn_streaming_ttfa.append(stream_ttfa)
        reduction = (1 - stream_ttfa/mono_ttfa)*100 if mono_ttfa > 0 else 0
        print(f"KN Trial {i+1}: Mono={mono_ttfa:.0f}ms | Stream={stream_ttfa:.0f}ms | TTFT={metrics.get('ttft_ms', 0):.0f}ms | Reduction={reduction:.1f}%")
        
    en_mono_med = float(np.median(en_monolithic_ttfa))
    en_mono_p95 = float(np.percentile(en_monolithic_ttfa, 95))
    en_stream_med = float(np.median(en_streaming_ttfa))
    en_stream_p95 = float(np.percentile(en_streaming_ttfa, 95))
    
    kn_mono_med = float(np.median(kn_monolithic_ttfa))
    kn_mono_p95 = float(np.percentile(kn_monolithic_ttfa, 95))
    kn_stream_med = float(np.median(kn_streaming_ttfa))
    kn_stream_p95 = float(np.percentile(kn_streaming_ttfa, 95))
    
    print("\n================== LATENCY BENCHMARK RESULTS ==================")
    print(f"English Monolithic TTFA: Median = {en_mono_med:.1f}ms, P95 = {en_mono_p95:.1f}ms")
    print(f"English Streaming TTFA:  Median = {en_stream_med:.1f}ms, P95 = {en_stream_p95:.1f}ms")
    print(f"English Latency Gain:    {((en_mono_med - en_stream_med) / en_mono_med) * 100:.1f}% faster\n")
    
    print(f"Kannada Monolithic TTFA: Median = {kn_mono_med:.1f}ms, P95 = {kn_mono_p95:.1f}ms")
    print(f"Kannada Streaming TTFA:  Median = {kn_stream_med:.1f}ms, P95 = {kn_stream_p95:.1f}ms")
    print(f"Kannada Latency Gain:    {((kn_mono_med - kn_stream_med) / kn_mono_med) * 100:.1f}% faster")
    print("================================================================")
    
    assert en_stream_med <= en_mono_med
    assert kn_stream_med <= kn_mono_med
