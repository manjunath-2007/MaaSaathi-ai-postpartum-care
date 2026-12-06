"""Bidirectional PSTN Media Streaming & Exotel Connect Voice AI Handler.

Implements Exotel's Connect Voice AI WebSocket protocol:
  - Inbound: connected, start, media (base64 PCM16 LE mono), stop
  - Outbound: media (base64 PCM16 LE mono, multiples of 320 bytes), clear (barge-in)
  - Sample rates: 8000 Hz (default), 16000 Hz, 24000 Hz via ?sample-rate= query param
  - Reuses MaaSaathi's patient identity, safety(), local_context(), ollama_chat_stream(),
    longitudinal memory, scheduling, and human handoff pipeline.
"""
from __future__ import annotations
import asyncio
import base64
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import time
import wave
from typing import Any

import httpx
import numpy as np
from fastapi import WebSocket, WebSocketDisconnect

from .core import (
    config_secret, db, digest, new_id, now, one, rows, seal_text, unseal_text, audit, has_consent
)
from .voice import (
    safety, urgent_reply, human_reply, hypothetical_safety_reply,
    is_comfort_affirmed, is_comfort_declined, is_closure_request, closure_reply,
    is_schedule_request, is_schedule_decline, is_schedule_reschedule_or_postpone,
    extract_time_intent, extract_session_clinical_concerns,
    ollama_chat_stream, split_conversational_sentences,
)

logger = logging.getLogger('maasaathi.telephony_media')

SUPPORTED_SAMPLE_RATES = (8000, 16000, 24000)


# ---------------------------------------------------------------------------
# Audio Codec, Resampling & VAD Helpers (PCM16 LE Mono <-> WAV)
# ---------------------------------------------------------------------------

def pcm16_rms(pcm_bytes: bytes) -> float:
    """Computes normalized RMS energy [0.0, 1.0] for 16-bit signed LE PCM."""
    if len(pcm_bytes) < 2:
        return 0.0
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    samples = np.frombuffer(pcm_bytes[:usable], dtype='<i2').astype(np.float32) / 32768.0
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples * samples)))


def resample_pcm16(pcm_bytes: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Resamples 16-bit signed little-endian mono PCM between sample rates using linear interpolation."""
    if not pcm_bytes or src_rate == dst_rate:
        return pcm_bytes
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable < 2:
        return b''
    src = np.frombuffer(pcm_bytes[:usable], dtype='<i2').astype(np.float32)
    dst_len = max(1, int(round(len(src) * (dst_rate / src_rate))))
    x_old = np.linspace(0.0, 1.0, num=len(src), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    dst = np.interp(x_new, x_old, src)
    return np.clip(np.round(dst), -32768, 32767).astype('<i2').tobytes()


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 8000, target_rate: int = 16000) -> bytes:
    """Converts raw PCM16 LE mono bytes into a 16 kHz mono WAV file suitable for Sarvam STT."""
    resampled = resample_pcm16(pcm_bytes, sample_rate, target_rate)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(target_rate)
        wf.writeframes(resampled)
    return buf.getvalue()


def wav_bytes_to_pcm16_chunks(wav_bytes: bytes, target_rate: int = 8000, chunk_bytes: int = 1600) -> list[bytes]:
    """Parses WAV audio from Sarvam TTS, downsamples to target_rate PCM16 LE mono,
    and splits into Exotel-compliant chunks (multiples of 320 bytes).
    """
    if chunk_bytes % 320 != 0:
        chunk_bytes = ((chunk_bytes + 319) // 320) * 320

    with wave.open(io.BytesIO(wav_bytes), 'rb') as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        src_rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise ValueError(f'Unsupported WAV sample width: {sampwidth}')

    usable = len(frames) - (len(frames) % (2 * nchannels))
    arr = np.frombuffer(frames[:usable], dtype='<i2')
    if nchannels > 1:
        arr = arr.reshape(-1, nchannels).mean(axis=1).astype('<i2')
    pcm = resample_pcm16(arr.tobytes(), src_rate, target_rate)
    if not pcm:
        return []

    # Pad tail so total length is a multiple of 320 bytes (Exotel 20ms block requirement)
    rem = len(pcm) % 320
    if rem:
        pcm += b'\x00' * (320 - rem)

    return [pcm[i:i + chunk_bytes] for i in range(0, len(pcm), chunk_bytes)]


def adaptive_pstn_threshold(ambient_rms: float, is_ai_speaking: bool) -> float:
    """Adaptive RMS threshold for telephony line noise & barge-in protection."""
    safe_amb = max(0.012, min(ambient_rms, 0.20))
    if is_ai_speaking:
        return max(0.085, safe_amb * 2.5)
    return max(0.030, safe_amb * 1.8)


# ---------------------------------------------------------------------------
# WebSocket Authentication & Replay Prevention
# ---------------------------------------------------------------------------

def create_ws_stream_token(call_id: str, ttl_seconds: int = 900) -> tuple[str, str]:
    """Generates a single-use HMAC-SHA256 token bound to call_id and expiry."""
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_urlsafe(12)
    msg = f'{call_id}:{exp}:{nonce}'.encode()
    sig = hmac.new(config_secret(), msg, hashlib.sha256).hexdigest()
    token = f'{exp}.{nonce}.{sig}'
    return token, digest(token)


def verify_and_consume_ws_token(con, call_id: str, token: str) -> dict[str, Any] | None:
    """Verifies WebSocket stream token signature, expiry, and single-use replay guard."""
    if not call_id or not token:
        return None
    parts = token.split('.')
    if len(parts) != 3:
        return None
    exp_str, nonce, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return None
    if exp < int(time.time()):
        return None
    msg = f'{call_id}:{exp}:{nonce}'.encode()
    expected = hmac.new(config_secret(), msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None

    call_row = one(con, 'SELECT * FROM call_records WHERE id=?', (call_id,))
    if not call_row:
        return None
    call = dict(call_row)
    stored_hash = call.get('ws_token_hash') or ''
    if not stored_hash or not hmac.compare_digest(stored_hash, digest(token)):
        return None
    if call.get('ws_token_used_at'):
        # Replay prevention: token already consumed
        return None

    con.execute('UPDATE call_records SET ws_token_used_at=?, updated_at=? WHERE id=?', (now(), now(), call_id))
    return call


# ---------------------------------------------------------------------------
# Sarvam STT / TTS for PSTN
# ---------------------------------------------------------------------------

async def pstn_sarvam_stt(pcm_bytes: bytes, sample_rate: int, language_code: str) -> tuple[str, int]:
    """Converts incoming PSTN PCM audio to 16 kHz WAV and transcribes via Sarvam saaras:v4."""
    key = os.getenv('KANNADA_TTS_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Sarvam API key is not configured')
    base = os.getenv('KANNADA_TTS_BASE_URL', 'https://api.sarvam.ai').rstrip('/')
    wav_data = pcm16_to_wav_bytes(pcm_bytes, sample_rate=sample_rate, target_rate=16000)

    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=25) as client:
        res = await client.post(
            f'{base}/speech-to-text',
            headers={'api-subscription-key': key},
            data={'model': 'saaras:v4', 'mode': 'transcribe', 'language_code': language_code},
            files={'file': ('pstn_audio.wav', wav_data, 'audio/wav')},
        )
    stt_ms = int((time.perf_counter() - t0) * 1000)
    if res.status_code >= 400:
        raise RuntimeError(f'Sarvam STT failed with HTTP {res.status_code}')
    transcript = (res.json().get('transcript') or '').strip()
    return transcript[:2500], stt_ms


async def pstn_sarvam_tts_pcm(text: str, language_code: str, target_rate: int) -> tuple[list[bytes], int]:
    """Synthesizes reply text via Sarvam TTS and converts WAV into Exotel PCM16 chunks."""
    key = os.getenv('KANNADA_TTS_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Sarvam API key is not configured')
    base = os.getenv('KANNADA_TTS_BASE_URL', 'https://api.sarvam.ai').rstrip('/')
    is_kn = language_code.startswith('kn')
    model = os.getenv('KANNADA_TTS_KN_MODEL', 'bulbul:v3') if is_kn else os.getenv('KANNADA_TTS_MODEL', 'bulbul:v4-flash')
    speaker = os.getenv('KANNADA_TTS_KN_SPEAKER', 'neha') if is_kn else os.getenv('KANNADA_TTS_EN_SPEAKER', 'aparna_en_companion')

    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=25) as client:
        res = await client.post(
            f'{base}/text-to-speech',
            headers={'api-subscription-key': key},
            json={
                'text': text[:1500],
                'language_code': 'kn-IN' if is_kn else 'en-IN',
                'model': model,
                'speaker': speaker,
                'enable_preprocessing': True,
            },
        )
    if res.status_code >= 400:
        raise RuntimeError(f'Sarvam TTS failed with HTTP {res.status_code}')
    audios = res.json().get('audios', [])
    if not audios:
        raise RuntimeError('Sarvam TTS returned no audio')
    wav_bytes = base64.b64decode(audios[0], validate=True)
    chunks = wav_bytes_to_pcm16_chunks(wav_bytes, target_rate=target_rate, chunk_bytes=1600)
    tts_ms = int((time.perf_counter() - t0) * 1000)
    return chunks, tts_ms


# ---------------------------------------------------------------------------
# In-Call State Machine & Bidirectional Exotel WebSocket Handler
# ---------------------------------------------------------------------------

def _is_identity_confirmed(text: str) -> bool:
    return bool(re.search(r'\b(yes|yeah|yep|speaking|this is|i am|correct)\b|(ಹೌದು|ನಾನೇ|ಸರಿ|ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ)', text, re.I))


def _is_identity_denied(text: str) -> bool:
    return bool(re.search(r'\b(no|wrong number|not here|she is not|busy|cannot)\b|(ಇಲ್ಲ|ತಪ್ಪು ಸಂಖ್ಯೆ|ಅವರು ಇಲ್ಲ|ಬೇರೆ)', text, re.I))


async def handle_exotel_media_ws(ws: WebSocket) -> None:
    """Handles bidirectional audio streaming for Exotel Connect Voice AI API."""
    call_id = ws.query_params.get('call_id', '').strip()
    token = ws.query_params.get('token', '').strip()
    try:
        sample_rate = int(ws.query_params.get('sample-rate', os.getenv('TELEPHONY_SAMPLE_RATE', '8000')))
    except ValueError:
        sample_rate = 8000
    if sample_rate not in SUPPORTED_SAMPLE_RATES:
        sample_rate = 8000

    with db() as con:
        call = verify_and_consume_ws_token(con, call_id, token)
        if not call:
            await ws.close(code=1008)
            return

    await ws.accept()

    max_duration_sec = int(os.getenv('TELEPHONY_MAX_CALL_DURATION_SECONDS', '300'))
    max_turns = int(os.getenv('TELEPHONY_MAX_TURNS_PER_CALL', '20'))

    # Resolve patient, language, and owner
    mother_user_id = call.get('mother_user_id') or ''
    patient_id = call.get('patient_id') or ''
    patient_name = 'Mother'
    lang_code = 'en-IN'
    channel = call.get('channel') or 'personal_phone'

    with db() as con:
        if patient_id:
            pat = one(con, 'SELECT full_name, preferred_language FROM patients WHERE id=?', (patient_id,))
            if pat:
                patient_name = pat['full_name'] or 'Mother'
                if (pat['preferred_language'] or '').startswith('kn'):
                    lang_code = 'kn-IN'
        if call.get('checkin_id'):
            chk = one(con, 'SELECT language FROM scheduled_checkins WHERE id=?', (call['checkin_id'],))
            if chk and (chk['language'] or '').startswith('kn'):
                lang_code = 'kn-IN'

    stream_sid = ''
    state = 'AWAITING_IDENTITY'
    session_id = call.get('session_id') or ''
    turn_count = 0
    uncertain_count = 0
    call_start_t = time.perf_counter()

    # Audio playback & VAD state
    is_ai_speaking = False
    playback_task: asyncio.Task | None = None
    speech_buffer = bytearray()
    ambient_rms = 0.02
    speech_dur_ms = 0.0
    silence_dur_ms = 0.0
    barge_in_ms = 0.0

    async def send_pcm_chunks(chunks: list[bytes]) -> None:
        nonlocal is_ai_speaking
        if not stream_sid or not chunks:
            return
        is_ai_speaking = True
        try:
            for chunk in chunks:
                payload_b64 = base64.b64encode(chunk).decode('ascii')
                await ws.send_json({
                    'event': 'media',
                    'stream_sid': stream_sid,
                    'media': {'payload': payload_b64},
                })
                # Pace slightly faster than real-time (15ms per 100ms chunk) so clear() remains responsive
                await asyncio.sleep(0.015)
        except asyncio.CancelledError:
            if stream_sid:
                try:
                    await ws.send_json({'event': 'clear', 'stream_sid': stream_sid})
                except Exception:
                    pass
            raise
        finally:
            is_ai_speaking = False

    async def speak_text(text_to_speak: str) -> None:
        nonlocal playback_task
        if not text_to_speak.strip():
            return
        if playback_task and not playback_task.done():
            playback_task.cancel()
            try:
                await playback_task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            chunks, _ = await pstn_sarvam_tts_pcm(text_to_speak, lang_code, sample_rate)
            playback_task = asyncio.create_task(send_pcm_chunks(chunks))
        except Exception as exc:
            logger.warning(f'PSTN TTS failed for call {call_id}: {exc}')

    async def cancel_ai_speech() -> None:
        nonlocal playback_task, is_ai_speaking
        if playback_task and not playback_task.done():
            playback_task.cancel()
            try:
                await playback_task
            except (asyncio.CancelledError, Exception):
                pass
        if stream_sid:
            try:
                await ws.send_json({'event': 'clear', 'stream_sid': stream_sid})
            except Exception:
                pass
        is_ai_speaking = False

    async def handle_utterance(pcm_data: bytes) -> None:
        nonlocal state, session_id, turn_count, uncertain_count
        if time.perf_counter() - call_start_t > max_duration_sec:
            bye = 'ನಮ್ಮ ಕರೆಯ ಸಮಯ ಮಿತಿಯನ್ನು ತಲುಪಿದೆ. ಕಾಳಜಿ ವಹಿಸಿ.' if lang_code == 'kn-IN' else 'We have reached the call time limit. Take care, goodbye.'
            await speak_text(bye)
            await asyncio.sleep(0.5)
            await ws.close()
            return

        if turn_count >= max_turns:
            bye = 'ಇಂದಿನ ಕರೆಗೆ ಧನ್ಯವಾದಗಳು. ಕಾಳಜಿ ವಹಿಸಿ.' if lang_code == 'kn-IN' else 'Thank you for talking today. Take care, goodbye.'
            await speak_text(bye)
            await asyncio.sleep(0.5)
            await ws.close()
            return

        try:
            transcript, stt_ms = await pstn_sarvam_stt(pcm_data, sample_rate, lang_code)
        except Exception as exc:
            logger.warning(f'PSTN STT error on call {call_id}: {exc}')
            return

        if not transcript:
            return

        turn_count += 1

        # 1. Identity Confirmation Gate (protects shared phones & privacy)
        if state == 'AWAITING_IDENTITY':
            if _is_identity_confirmed(transcript):
                with db() as con:
                    con.execute('UPDATE call_records SET identity_confirmed=1, updated_at=? WHERE id=?', (now(), call_id))
                state = 'AWAITING_COMFORT_CONSENT'
                prompt = (
                    'ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಹೆರಿಗೆಯ ನಂತರದ ಆರೋಗ್ಯದ ಬಗ್ಗೆ ಮಾತನಾಡಲು ನೀವು ಈಗ ಆರಾಮದಾಯಕ ಮತ್ತು ಖಾಸಗಿ ಸ್ಥಳದಲ್ಲಿದ್ದೀರಾ?'
                    if lang_code == 'kn-IN'
                    else 'Thank you. Are you somewhere private and comfortable to talk about your postpartum recovery right now?'
                )
                await speak_text(prompt)
            elif _is_identity_denied(transcript):
                with db() as con:
                    con.execute("UPDATE call_records SET identity_confirmed=0, notes='Shared/wrong recipient; privacy protected', updated_at=? WHERE id=?", (now(), call_id))
                # Do NOT disclose any maternal medical information
                bye = (
                    'ಧನ್ಯವಾದಗಳು. ತಾಯಿಯ ಗೌಪ್ಯತೆಯನ್ನು ಕಾಪಾಡಲು ನಾನು ಹೆಚ್ಚಿನ ವಿವರಗಳನ್ನು ಹಂಚಿಕೊಳ್ಳಲು ಸಾಧ್ಯವಿಲ್ಲ. ನಮಸ್ಕಾರ.'
                    if lang_code == 'kn-IN'
                    else 'Thank you. To protect privacy, I cannot share any details. Goodbye.'
                )
                await speak_text(bye)
                await asyncio.sleep(0.5)
                await ws.close()
            else:
                recheck = (
                    f'ಕ್ಷಮಿಸಿ, ನೀವು {patient_name} ಅವರೇ? ದಯವಿಟ್ಟು ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಹೇಳಿ.'
                    if lang_code == 'kn-IN'
                    else f'Sorry, am I speaking with {patient_name}? Please say yes or no.'
                )
                await speak_text(recheck)
            return

        # 2. Comfort & Privacy Consent Gate (emergencies still override!)
        decision, reason = safety(transcript, uncertain=False)
        if state == 'AWAITING_COMFORT_CONSENT' and decision != 'URGENT_ESCALATION':
            if is_comfort_affirmed(transcript):
                state = 'ACTIVE_CONVERSATION'
                owner = mother_user_id or patient_id
                with db() as con:
                    if not session_id:
                        session_id = new_id('PSTN')
                        con.execute(
                            'INSERT INTO sessions(id,synthetic_mother_id,owner_id,language,comfort_consent,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                            (session_id, owner, owner, lang_code, 'granted', now(), now()),
                        )
                    con.execute(
                        'UPDATE call_records SET comfort_consent_granted=1, care_interaction_confirmed=1, session_id=?, updated_at=? WHERE id=?',
                        (session_id, now(), call_id),
                    )
                greet = (
                    'ಸಂತೋಷ. ಇಂದು ನಿಮಗೆ ಹೇಗನಿಸುತ್ತಿದೆ?'
                    if lang_code == 'kn-IN'
                    else "I'm glad to hear that. How are you feeling today?"
                )
                await speak_text(greet)
            elif is_comfort_declined(transcript):
                with db() as con:
                    con.execute("UPDATE call_records SET comfort_consent_granted=0, notes='Mother declined comfort consent', updated_at=? WHERE id=?", (now(), call_id))
                bye = (
                    'ಖಂಡಿತ, ನಿಮಗೆ ಆರಾಮವಾದಾಗ ನಾವು ಮತ್ತೆ ಮಾತನಾಡಬಹುದು. ಕಾಳಜಿ ವಹಿಸಿ.'
                    if lang_code == 'kn-IN'
                    else 'I understand completely. We can talk whenever you are ready. Take care.'
                )
                await speak_text(bye)
                await asyncio.sleep(0.5)
                await ws.close()
            else:
                recheck = (
                    'ನೀವು ಈಗ ಖಾಸಗಿ ಮತ್ತು ಆರಾಮದಾಯಕ ಸ್ಥಳದಲ್ಲಿದ್ದೀರಾ?'
                    if lang_code == 'kn-IN'
                    else 'Are you somewhere comfortable and private to talk right now?'
                )
                await speak_text(recheck)
            return

        # 3. Active Conversation: reuse safety(), local_context(), ollama_chat_stream(), scheduling, handoff
        owner = mother_user_id or patient_id
        with db() as con:
            if not session_id:
                session_id = new_id('PSTN')
                con.execute(
                    'INSERT INTO sessions(id,synthetic_mother_id,owner_id,language,comfort_consent,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                    (session_id, owner, owner, lang_code, 'granted', now(), now()),
                )
                con.execute('UPDATE call_records SET session_id=?, care_interaction_confirmed=1, updated_at=? WHERE id=?', (session_id, now(), call_id))

        static_reply: str | None = None
        handoff = False
        priority = 'routine'

        if decision == 'URGENT_ESCALATION':
            static_reply = urgent_reply(lang_code); priority = 'urgent'; handoff = True
        elif decision == 'ABSTAIN_AND_REFER':
            static_reply = human_reply(lang_code, reason=reason); handoff = True
        elif decision == 'HYPOTHETICAL_SAFETY_CHECK':
            static_reply = hypothetical_safety_reply(transcript, lang_code)
        elif is_closure_request(transcript):
            static_reply = closure_reply(lang_code)
        elif is_schedule_decline(transcript):
            with db() as con:
                con.execute('UPDATE scheduled_checkins SET status="DECLINED", notes="Declined during PSTN call", updated_at=? WHERE (mother_user_id=? OR patient_id=?) AND status="SCHEDULED"',
                            (now(), mother_user_id, patient_id))
            static_reply = (
                'ತಿಳಿಯಿತು, ನಿಗದಿತ ಕರೆಯನ್ನು ರದ್ದುಗೊಳಿಸಿದ್ದೇನೆ. ಕಾಳಜಿ ವಹಿಸಿ!'
                if lang_code == 'kn-IN'
                else 'Understood, I have cancelled the scheduled check-in. Take care!'
            )

        final_reply = static_reply or ''
        if static_reply is not None:
            # Persist messages and any urgent/handoff CASE before speaking so DB is consistent immediately
            with db() as con:
                con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',
                            (session_id, 'mother', seal_text(transcript, associated='message:' + session_id), now()))
                con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',
                            (session_id, 'assistant', seal_text(final_reply, associated='message:' + session_id), now()))
                raw_msgs = []
                for r in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="mother"', (session_id,)):
                    try:
                        raw_msgs.append(unseal_text(r['text'], associated='message:' + session_id))
                    except Exception:
                        pass
                con.execute('UPDATE sessions SET open_concern=?, updated_at=? WHERE id=?',
                            (extract_session_clinical_concerns(raw_msgs), now(), session_id))
                if handoff:
                    cid = new_id('CASE')
                    assigned_role = 'care_coordinator' if reason == 'repeated_uncertainty' else 'clinician'
                    trigger_type = 'urgency' if decision == 'URGENT_ESCALATION' else 'human_request'
                    con.execute('''INSERT INTO cases(id,session_id,mother_id,mother_user_id,priority,reason,trigger,summary,assigned_role,status,is_synthetic,created_at,updated_at)
                                 VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?)''',
                                (cid, session_id, patient_id or owner, mother_user_id or None, priority, reason, trigger_type,
                                 seal_text(transcript[:1000], associated='case:' + cid), assigned_role, 'CREATED', now(), now()))
                    con.execute('INSERT INTO case_events(case_id,action,actor,detail,from_status,to_status,created_at) VALUES(?,?,?,?,?,?,?)',
                                (cid, 'created', 'system', f'PSTN call handoff: {reason}', '', 'CREATED', now()))
                    audit(con, None, 'case.created_from_pstn', 'case', cid)
            for sent in split_conversational_sentences(static_reply):
                await speak_text(sent)
        else:
            collected = []
            async for ev in ollama_chat_stream(owner, session_id, lang_code, transcript):
                if ev[0] == 'sentence':
                    collected.append(ev[2])
                    await speak_text(ev[2])
                elif ev[0] == 'done':
                    final_reply = ev[1]
            if not final_reply and collected:
                final_reply = ' '.join(collected)
            with db() as con:
                con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',
                            (session_id, 'mother', seal_text(transcript, associated='message:' + session_id), now()))
                con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',
                            (session_id, 'assistant', seal_text(final_reply, associated='message:' + session_id), now()))
                raw_msgs = []
                for r in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="mother"', (session_id,)):
                    try:
                        raw_msgs.append(unseal_text(r['text'], associated='message:' + session_id))
                    except Exception:
                        pass
                con.execute('UPDATE sessions SET open_concern=?, updated_at=? WHERE id=?',
                            (extract_session_clinical_concerns(raw_msgs), now(), session_id))

        if is_closure_request(transcript):
            await asyncio.sleep(0.5)
            await ws.close()

    # Main WebSocket receive loop (Exotel AgentStream Connect Voice AI protocol)
    try:
        while True:
            raw_msg = await ws.receive_text()
            msg = json.loads(raw_msg)
            ev = msg.get('event', '')

            if ev == 'connected':
                continue

            if ev == 'start':
                start_obj = msg.get('start') or {}
                stream_sid = msg.get('stream_sid') or start_obj.get('stream_sid') or ''
                call_sid = start_obj.get('call_sid') or ''
                with db() as con:
                    con.execute("UPDATE call_records SET call_status='IN_PROGRESS', started_at=COALESCE(started_at, ?), updated_at=? WHERE id=?",
                                (now(), now(), call_id))
                    if call_sid:
                        con.execute("UPDATE call_records SET provider_call_sid=COALESCE(provider_call_sid, ?) WHERE id=?", (call_sid, call_id))

                # Step 1: AI identity disclosure & maternal identity confirmation
                welcome = (
                    f'ನಮಸ್ಕಾರ, ಇದು {patient_name} ಅವರಿಗಾಗಿ ಮಾಸಾಥಿ ಎಐ ಆರೋಗ್ಯ ಸಹಾಯಕಿಯ ಕರೆ. ನೀವು {patient_name} ಅವರೇ?'
                    if lang_code == 'kn-IN'
                    else f'Hello, this is MaaSaathi, an AI postpartum care companion calling for {patient_name}. Am I speaking with {patient_name}?'
                )
                await speak_text(welcome)

            elif ev == 'media':
                media_obj = msg.get('media') or {}
                payload_b64 = media_obj.get('payload') or ''
                if not payload_b64:
                    continue
                pcm = base64.b64decode(payload_b64)
                frame_ms = (len(pcm) / (sample_rate * 2)) * 1000.0
                rms = pcm16_rms(pcm)
                thresh = adaptive_pstn_threshold(ambient_rms, is_ai_speaking)
                if rms < 0.04 and not is_ai_speaking:
                    ambient_rms = ambient_rms * 0.95 + rms * 0.05

                if rms >= thresh:
                    if is_ai_speaking:
                        barge_in_ms += frame_ms
                        if barge_in_ms >= 80.0:
                            await cancel_ai_speech()
                            barge_in_ms = 0.0
                            speech_dur_ms = frame_ms
                            silence_dur_ms = 0.0
                            speech_buffer.extend(pcm)
                    else:
                        speech_dur_ms += frame_ms
                        silence_dur_ms = 0.0
                        speech_buffer.extend(pcm)
                else:
                    barge_in_ms = 0.0
                    if speech_dur_ms > 0.0:
                        speech_buffer.extend(pcm)
                        silence_dur_ms += frame_ms
                        # Natural pause detection: >= 380ms speech and >= 1200ms silence
                        if speech_dur_ms >= 380.0 and silence_dur_ms >= 1200.0:
                            utterance = bytes(speech_buffer)
                            speech_buffer.clear()
                            speech_dur_ms = 0.0
                            silence_dur_ms = 0.0
                            await handle_utterance(utterance)

            elif ev == 'stop':
                await cancel_ai_speech()
                break
    except WebSocketDisconnect:
        await cancel_ai_speech()
    finally:
        dur = int(time.perf_counter() - call_start_t)
        with db() as con:
            con.execute(
                "UPDATE call_records SET ended_at=COALESCE(ended_at, ?), duration_seconds=MAX(duration_seconds, ?), updated_at=? WHERE id=?",
                (now(), dur, now(), call_id),
            )
