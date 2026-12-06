import base64
import io
import json
import shutil
import wave
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import core
from app.main import app
from app.telephony import validate_pre_dial_compliance, dial_outbound_call
from app.telephony_media import (
    pcm16_rms,
    pcm16_to_wav_bytes,
    wav_bytes_to_pcm16_chunks,
    create_ws_stream_token,
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / 'test_p11.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('E' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')
    monkeypatch.setenv('MAASAATHI_IGNORE_CALLING_HOURS', '1')
    with core.db() as con:
        core.ensure_mother_profile_demographics(con)
        core.ensure_session_comfort_consent(con)
        core.ensure_unified_identity_schema(con)
        core.ensure_followup_and_trusted_contact_schema(con)
        core.ensure_telephony_schema(con)
    with TestClient(app) as client:
        yield client


def _recv_next_media(ws):
    while True:
        msg = ws.receive_json()
        if msg.get('event') == 'media':
            return msg


def _make_sine_pcm16(freq_hz=440.0, duration_s=0.5, sample_rate=8000, amp=10000) -> bytes:
    t = np.linspace(0, duration_s, int(sample_rate * duration_s), endpoint=False)
    samples = (amp * np.sin(2 * np.pi * freq_hz * t)).astype('<i2')
    return samples.tobytes()


def _make_wav_bytes(sample_rate=22050, duration_s=0.3) -> bytes:
    pcm = _make_sine_pcm16(duration_s=duration_s, sample_rate=sample_rate, amp=6000)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _setup_test_patient(name='Kavya', lang='en', contact_method='personal_phone'):
    uid = core.new_id('MOTHER')
    pat_id = core.new_id('PAT')
    ep_id = core.new_id('EP')
    chk_id = core.new_id('CHK')
    with core.db() as con:
        con.execute(
            "INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?, 'mother',0,?,?)",
            (uid, f'sub:{uid}', f'{uid}@example.com', name, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO mother_profiles(user_id,full_name,age,preferred_language,delivery_date,contact_method,is_synthetic,created_at,updated_at) VALUES(?,?,28,?,'2026-10-15',?,0,?,?)",
            (uid, name, lang, contact_method, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO patients(id,full_name,preferred_language,contact_method,contact_phone_sealed,claimed_user_id,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,?,0,?,?)",
            (pat_id, name, lang, contact_method, core.seal_text('+919900001122', associated='patient:' + pat_id), uid, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO pregnancy_episodes(id,patient_id,episode_type,delivery_date,status,created_at,updated_at) VALUES(?,?,'postpartum','2026-10-15','active',?,?)",
            (ep_id, pat_id, core.now(), core.now())
        )
        for ct in ('ai_support', 'outbound_call', 'voice_call'):
            con.execute(
                "INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?,?,1,'2026-11-21','test',?)",
                (uid, ct, core.now())
            )
        con.execute(
            "INSERT INTO scheduled_checkins(id,mother_user_id,patient_id,episode_id,scheduled_for,language,status,channel,created_at) VALUES(?,?,?,?,?,?,'SCHEDULED',?,?)",
            (chk_id, uid, pat_id, ep_id, '2026-11-25T10:00:00+00:00', lang, contact_method, core.now())
        )
    return uid, pat_id, chk_id


def test_audio_codec_resampling_and_exotel_320_byte_chunks():
    pcm_8k = _make_sine_pcm16(duration_s=0.5, sample_rate=8000, amp=8000)
    assert pcm16_rms(pcm_8k) > 0.1
    assert pcm16_rms(b'\x00' * 320) == 0.0

    wav_16k = pcm16_to_wav_bytes(pcm_8k, sample_rate=8000, target_rate=16000)
    with wave.open(io.BytesIO(wav_16k), 'rb') as wf:
        assert wf.getframerate() == 16000
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2

    tts_wav = _make_wav_bytes(sample_rate=22050, duration_s=0.35)
    chunks = wav_bytes_to_pcm16_chunks(tts_wav, target_rate=8000, chunk_bytes=1600)
    assert len(chunks) >= 2
    assert sum(len(c) for c in chunks) % 320 == 0


def test_exotel_connect_voice_ai_dial_and_spending_cap(env, monkeypatch):
    import asyncio
    from app import telephony
    monkeypatch.setenv('MAASAATHI_PSTN_ENABLED', '1')
    monkeypatch.setenv('PSTN_PROVIDER', 'exotel')
    monkeypatch.setenv('EXOTEL_ACCOUNT_SID', 'ex_sid_test')
    monkeypatch.setenv('EXOTEL_API_KEY', 'ex_key_test')
    monkeypatch.setenv('EXOTEL_API_TOKEN', 'ex_tok_test')
    monkeypatch.setenv('EXOTEL_CALLER_ID', '08012345678')
    monkeypatch.setenv('EXOTEL_SUBDOMAIN', 'api.in.exotel.com')
    monkeypatch.setenv('TELEPHONY_WEBHOOK_BASE_URL', 'https://voice.maasaathi.org')
    monkeypatch.setenv('TELEPHONY_MAX_DAILY_OUTBOUND_CALLS', '2')
    monkeypatch.setenv('TELEPHONY_CALL_RECORDING', '0')

    captured = {}

    class FakeResp:
        status_code = 200
        headers = {'content-type': 'application/json'}
        text = '{"Call":{"Sid":"EX_CALL_123"}}'
        def json(self):
            return {'Call': {'Sid': 'EX_CALL_123'}}

    class FakeClient:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return None
        async def post(self, url, data=None, headers=None):
            captured['url'] = url
            captured['data'] = data
            captured['headers'] = headers
            return FakeResp()

    monkeypatch.setattr(telephony.httpx, 'AsyncClient', FakeClient)

    _, _, chk_id = _setup_test_patient()
    with core.db() as con:
        valid, reason, call_data = validate_pre_dial_compliance(con, chk_id)
        assert valid is True, reason
        res = asyncio.run(dial_outbound_call(con, call_data))

    assert res['provider'] == 'exotel'
    assert res['provider_call_sid'] == 'EX_CALL_123'
    assert res['recording_enabled'] is False
    assert captured['url'] == 'https://api.in.exotel.com/v1/Accounts/ex_sid_test/Calls/connect'
    assert captured['data']['From'] == '+919900001122'
    assert captured['data']['CallerId'] == '08012345678'
    assert captured['data']['Record'] == 'false'
    assert captured['data']['StreamUrl'].startswith('wss://voice.maasaathi.org/ws/telephony/exotel/media?')
    assert 'sample-rate=8000' in captured['data']['StreamUrl']

    # Spending safeguard: when daily count reaches limit, pre-dial blocks further calls
    monkeypatch.setenv('TELEPHONY_MAX_DAILY_OUTBOUND_CALLS', '1')
    _, _, chk_id2 = _setup_test_patient(name='Radha')
    with core.db() as con:
        valid2, reason2, _ = validate_pre_dial_compliance(con, chk_id2)
        assert valid2 is False
        assert 'spending safeguard' in reason2.lower()


def test_exotel_ws_auth_replay_and_shared_phone_privacy(env, monkeypatch):
    from app import telephony_media
    uid, pat_id, chk_id = _setup_test_patient(name='Meena', contact_method='shared_phone')
    call_id = core.new_id('CALL')
    tok, tok_hash = create_ws_stream_token(call_id)
    with core.db() as con:
        con.execute('''INSERT INTO call_records(id,checkin_id,patient_id,mother_user_id,provider,from_number,to_number_sealed,channel,call_status,ws_token_hash,created_at,updated_at)
            VALUES(?,?,?,?,'exotel','08012345678','sealed','shared_phone','QUEUED',?,?,?)''',
            (call_id, chk_id, pat_id, uid, tok_hash, core.now(), core.now()))

    # Invalid token rejected
    with pytest.raises(Exception):
        with env.websocket_connect(f'/ws/telephony/exotel/media?call_id={call_id}&token=bad.token.sig'):
            pass

    async def fake_stt(pcm, sr, lang):
        return 'No, wrong number, she is not here', 40

    async def fake_tts(text, lang, sr):
        return [_make_sine_pcm16(duration_s=0.1, sample_rate=sr)], 50

    monkeypatch.setattr(telephony_media, 'pstn_sarvam_stt', fake_stt)
    monkeypatch.setattr(telephony_media, 'pstn_sarvam_tts_pcm', fake_tts)

    # Valid token connects; wrong recipient denies identity -> privacy protected, socket closes
    with env.websocket_connect(f'/ws/telephony/exotel/media?call_id={call_id}&token={tok}&sample-rate=8000') as ws:
        ws.send_json({'event': 'connected'})
        ws.send_json({'event': 'start', 'stream_sid': 'MZ_TEST_1', 'start': {'call_sid': 'CA_TEST_1'}})
        welcome_media = ws.receive_json()
        assert welcome_media['event'] == 'media'

        # Send 500ms speech + 1300ms silence
        speech_b64 = base64.b64encode(_make_sine_pcm16(duration_s=0.5, sample_rate=8000, amp=12000)).decode()
        silence_b64 = base64.b64encode(b'\x00' * (8000 * 2 * 13 // 10)).decode()
        ws.send_json({'event': 'media', 'stream_sid': 'MZ_TEST_1', 'media': {'payload': speech_b64}})
        ws.send_json({'event': 'media', 'stream_sid': 'MZ_TEST_1', 'media': {'payload': silence_b64}})
        closing_media = _recv_next_media(ws)
        assert closing_media['event'] == 'media'

    with core.db() as con:
        cr = core.one(con, 'SELECT identity_confirmed, care_interaction_confirmed FROM call_records WHERE id=?', (call_id,))
        assert cr['identity_confirmed'] == 0
        assert cr['care_interaction_confirmed'] == 0

    # Replay attempt with the SAME single-use token must be rejected
    with pytest.raises(Exception):
        with env.websocket_connect(f'/ws/telephony/exotel/media?call_id={call_id}&token={tok}&sample-rate=8000'):
            pass


@pytest.mark.parametrize('lang_code,turns', [
    ('en', ['Yes, this is Kavya', 'Yes I am comfortable', 'I have felt tired for two days', 'I have severe chest pain']),
    ('kn', ['ಹೌದು ನಾನೇ ಕಾವ್ಯ', 'ಹೌದು ಆರಾಮವಾಗಿದ್ದೇನೆ', 'ನನಗೆ ಎರಡು ದಿನದಿಂದ ಆಯಾಸವಾಗಿದೆ', 'ನನಗೆ ಎದೆ ನೋವು ಇದೆ']),
])
def test_exotel_ws_bidirectional_en_and_kn_memory_and_handoff(env, monkeypatch, lang_code, turns):
    from app import telephony_media
    uid, pat_id, chk_id = _setup_test_patient(name='Kavya', lang=lang_code)
    call_id = core.new_id('CALL')
    tok, tok_hash = create_ws_stream_token(call_id)
    with core.db() as con:
        con.execute('''INSERT INTO call_records(id,checkin_id,patient_id,mother_user_id,provider,from_number,to_number_sealed,channel,call_status,ws_token_hash,created_at,updated_at)
            VALUES(?,?,?,?,'exotel','08012345678','sealed','personal_phone','QUEUED',?,?,?)''',
            (call_id, chk_id, pat_id, uid, tok_hash, core.now(), core.now()))

    turn_iter = iter(turns)

    async def fake_stt(pcm, sr, lang):
        return next(turn_iter, ''), 35

    async def fake_tts(text, lang, sr):
        return [_make_sine_pcm16(duration_s=0.1, sample_rate=sr)], 45

    monkeypatch.setattr(telephony_media, 'pstn_sarvam_stt', fake_stt)
    monkeypatch.setattr(telephony_media, 'pstn_sarvam_tts_pcm', fake_tts)

    speech_b64 = base64.b64encode(_make_sine_pcm16(duration_s=0.5, sample_rate=8000, amp=12000)).decode()
    silence_b64 = base64.b64encode(b'\x00' * (8000 * 2 * 13 // 10)).decode()

    with env.websocket_connect(f'/ws/telephony/exotel/media?call_id={call_id}&token={tok}&sample-rate=8000') as ws:
        ws.send_json({'event': 'connected'})
        ws.send_json({'event': 'start', 'stream_sid': 'MZ_LIVE', 'start': {'call_sid': 'CA_LIVE'}})
        assert ws.receive_json()['event'] == 'media'

        for _ in turns:
            ws.send_json({'event': 'media', 'stream_sid': 'MZ_LIVE', 'media': {'payload': speech_b64}})
            ws.send_json({'event': 'media', 'stream_sid': 'MZ_LIVE', 'media': {'payload': silence_b64}})
            assert _recv_next_media(ws)['event'] == 'media'

        ws.send_json({'event': 'stop'})

    with core.db() as con:
        cr = core.one(con, 'SELECT identity_confirmed, comfort_consent_granted, care_interaction_confirmed, session_id FROM call_records WHERE id=?', (call_id,))
        assert cr['identity_confirmed'] == 1
        assert cr['comfort_consent_granted'] == 1
        assert cr['care_interaction_confirmed'] == 1
        assert cr['session_id'] is not None
        case = core.one(con, "SELECT priority, reason FROM cases WHERE session_id=? AND priority='urgent'", (cr['session_id'],))
        assert case is not None
        assert case['reason'] == 'urgent_symptom'
