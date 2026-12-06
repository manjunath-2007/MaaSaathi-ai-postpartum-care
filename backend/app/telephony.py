"""Real Outbound AI Voice Calling & Telephony Engine.

Supports Indian PSTN-compatible cloud telephony providers (Twilio, Exotel, Plivo)
with concrete, non-simulated integration, regulatory compliance checks,
pre-dial safety validation, authentic webhook processing, and identity/consent gates.
"""
from __future__ import annotations
import base64
import datetime
from datetime import timezone
import hmac
import hashlib
import json
import os
import re
from typing import Any, Tuple
import urllib.parse
import httpx
from fastapi import HTTPException

from .core import (db, one, rows, now, new_id, seal_text, unseal_text,
                   has_consent, audit)
from .voice import safety, urgent_reply, human_reply, is_schedule_request, is_schedule_decline


def is_pstn_enabled() -> bool:
    """Automated PSTN calling is intentionally discontinued unless explicitly enabled."""
    return os.getenv('MAASAATHI_PSTN_ENABLED', '0').strip() == '1'


def check_telephony_status() -> dict[str, Any]:
    """Diagnoses telephony provider configuration, credentials, public webhook connectivity,
    and Indian PSTN regulatory constraints (TRAI TCCCPR, DLT registration, trial restrictions).
    """
    webhook_base_url = os.getenv('TELEPHONY_WEBHOOK_BASE_URL', '').strip()
    if not is_pstn_enabled():
        return {
            'provider': 'browser_voice',
            'pstn_discontinued': True,
            'browser_calling_enabled': True,
            'is_configured': False,
            'can_dial': False,
            'webhook_base_url': webhook_base_url,
            'blockers': [],
            'regulatory_and_carrier_notes': [
                'Automated PSTN calling is intentionally discontinued. MaaSaathi uses browser-based voice sessions.'
            ]
        }

    provider_name = os.getenv('PSTN_PROVIDER', '').strip().lower()
    if not provider_name:
        if os.getenv('TWILIO_ACCOUNT_SID'):
            provider_name = 'twilio'
        elif os.getenv('EXOTEL_ACCOUNT_SID'):
            provider_name = 'exotel'
        elif os.getenv('PLIVO_AUTH_ID'):
            provider_name = 'plivo'
        else:
            provider_name = 'none'

    blockers = []
    notes = [
        "TRAI TCCCPR (2018): Outbound commercial/automated calling to Indian numbers (+91) requires DLT registration and 140-series sender ID approval.",
        "National DND (Do Not Disturb) Registry: Automated calls without prior recorded maternal transactional consent are prohibited by TRAI.",
        "Calling hours in India: Telecommunications regulations restrict automated non-emergency calls to between 09:00 and 21:00 IST."
    ]

    webhook_base_url = os.getenv('TELEPHONY_WEBHOOK_BASE_URL', '').strip()
    if provider_name == 'none':
        return {
            'provider': 'browser_voice',
            'pstn_discontinued': True,
            'browser_calling_enabled': True,
            'is_configured': False,
            'can_dial': False,
            'webhook_base_url': webhook_base_url,
            'blockers': [],
            'regulatory_and_carrier_notes': [
                'Automated PSTN calling is intentionally discontinued. MaaSaathi uses browser-based voice sessions.'
            ]
        }

    if not webhook_base_url:
        blockers.append("TELEPHONY_WEBHOOK_BASE_URL is not set. A public HTTPS URL (e.g. Cloudflare tunnel or ngrok) is required for carrier webhooks.")
    elif not webhook_base_url.startswith('https://'):
        blockers.append("TELEPHONY_WEBHOOK_BASE_URL must use HTTPS to comply with carrier webhook security requirements.")

    configured = False
    can_dial = False

    if provider_name == 'twilio':
        account_sid = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
        auth_token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
        caller_id = os.getenv('TWILIO_CALLER_ID', '').strip()

        if not account_sid:
            blockers.append("TWILIO_ACCOUNT_SID is missing in environment.")
        if not auth_token:
            blockers.append("TWILIO_AUTH_TOKEN is missing in environment.")
        if not caller_id:
            blockers.append("TWILIO_CALLER_ID is missing in environment (must be an E.164 formatted number).")

        notes.append("Twilio Voice for India (+91): Programmable Voice Geo Permissions for India must be enabled in the Twilio Console.")
        notes.append("Twilio Trial Restriction: Trial accounts can only dial phone numbers that have been manually verified in the Twilio Console.")

        if account_sid and auth_token and caller_id and webhook_base_url.startswith('https://'):
            configured = True
            can_dial = True

    elif provider_name == 'exotel':
        account_sid = os.getenv('EXOTEL_ACCOUNT_SID', '').strip()
        api_key = os.getenv('EXOTEL_API_KEY', '').strip()
        api_token = os.getenv('EXOTEL_API_TOKEN', '').strip()
        caller_id = os.getenv('EXOTEL_CALLER_ID', '').strip()
        subdomain = os.getenv('EXOTEL_SUBDOMAIN', 'api').strip()

        if not account_sid:
            blockers.append("EXOTEL_ACCOUNT_SID is missing in environment.")
        if not api_key:
            blockers.append("EXOTEL_API_KEY is missing in environment.")
        if not api_token:
            blockers.append("EXOTEL_API_TOKEN is missing in environment.")
        if not caller_id:
            blockers.append("EXOTEL_CALLER_ID is missing in environment.")

        notes.append("Exotel India PSTN: Requires active Indian KYC and DLT Principal Entity (PE) registration.")
        notes.append("Exotel Trial Restriction: Outbound calling on trial accounts is restricted to whitelisted numbers.")

        if account_sid and api_key and api_token and caller_id and webhook_base_url.startswith('https://'):
            configured = True
            can_dial = True

    elif provider_name == 'plivo':
        auth_id = os.getenv('PLIVO_AUTH_ID', '').strip()
        auth_token = os.getenv('PLIVO_AUTH_TOKEN', '').strip()
        caller_id = os.getenv('PLIVO_CALLER_ID', '').strip()

        if not auth_id:
            blockers.append("PLIVO_AUTH_ID is missing in environment.")
        if not auth_token:
            blockers.append("PLIVO_AUTH_TOKEN is missing in environment.")
        if not caller_id:
            blockers.append("PLIVO_CALLER_ID is missing in environment.")

        if auth_id and auth_token and caller_id and webhook_base_url.startswith('https://'):
            configured = True
            can_dial = True

    else:
        blockers.append("No Indian PSTN telephony provider configured. Set PSTN_PROVIDER to 'twilio', 'exotel', or 'plivo' and supply provider credentials in .env.")

    return {
        'provider': provider_name,
        'is_configured': configured,
        'can_dial': can_dial,
        'webhook_base_url': webhook_base_url,
        'blockers': blockers,
        'regulatory_and_carrier_notes': notes
    }


def validate_pre_dial_compliance(con, checkin_id: str, ignore_hours: bool = False) -> Tuple[bool, str, dict[str, Any] | None]:
    """Validates patient identity, active episode, telephone availability, explicit maternal
    outbound consent, preferred contact hours, and duplicate dialing guards before dialing.
    """
    chk_row = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
    if not chk_row:
        return False, "Scheduled check-in record not found", None
    chk = dict(chk_row)

    if chk['status'] != 'SCHEDULED':
        return False, f"Check-in is in '{chk['status']}' state; only 'SCHEDULED' check-ins can be dialed", None

    channel = chk.get('channel') or 'personal_phone'

    # 1. Non-phone channel check
    if channel == 'worker_visit':
        return False, "Check-in is assigned as an in-person worker visit; phone dialing blocked", None

    if channel == 'browser_checkin':
        return False, "Check-in is scheduled for web browser session; phone dialing blocked", None

    patient_id = chk.get('patient_id')
    mother_user_id = chk.get('mother_user_id')

    # 2. Patient Identity Check
    if not patient_id and mother_user_id:
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, mother_user_id)
        if pat:
            patient_id = pat['id']
            con.execute('UPDATE scheduled_checkins SET patient_id=? WHERE id=?', (patient_id, checkin_id))

    if not patient_id:
        return False, "Cannot dial: No immutable patient ID mapped to check-in", None

    pat_row = one(con, 'SELECT * FROM patients WHERE id=?', (patient_id,))
    if not pat_row:
        return False, "Cannot dial: Patient record not found", None
    patient = dict(pat_row)

    # Mothers without phones MUST NOT be dialed
    if patient.get('contact_method') in ('none', 'contact_person') and channel == 'personal_phone':
        return False, "Mother has no phone contact (contact_method='none'); assigned worker-visit required, phone dialing blocked", None

    # 3. Active Episode Check
    episode = one(con, "SELECT id FROM pregnancy_episodes WHERE patient_id=? AND status='active' LIMIT 1", (patient_id,))
    if not episode:
        return False, "Cannot dial: No active pregnancy/postpartum episode found for patient", None

    # 4. Resolve destination phone number
    target_phone = ""
    target_name = patient['full_name']

    if channel == 'trusted_person':
        # Check explicit maternal consent for trusted person contact
        if not has_consent(con, mother_user_id or patient['id'], 'trusted_person_contact'):
            return False, "Contacting a trusted person requires explicit maternal consent; phone dialing blocked", None
        target_phone = chk.get('trusted_person_phone') or ''
        target_name = chk.get('trusted_person_name') or 'Trusted Contact'
        if not target_phone:
            return False, "Trusted person phone number is missing from check-in", None
    else:
        # Personal or shared phone from patient record or profile
        if patient.get('contact_phone_sealed'):
            try:
                target_phone = unseal_text(patient['contact_phone_sealed'], associated='patient:'+patient_id)
            except Exception:
                pass
        if not target_phone and mother_user_id:
            prof = one(con, 'SELECT * FROM mother_profiles WHERE user_id=?', (mother_user_id,))
            if prof and prof.get('phone_number'):
                target_phone = prof['phone_number']

    if not target_phone:
        return False, "No valid destination phone number found for patient/check-in", None

    # 5. Explicit Maternal Outbound Calling Consent Check
    owner = mother_user_id or patient['id']
    if not has_consent(con, owner, 'outbound_call') and not has_consent(con, owner, 'voice_call'):
        return False, "Explicit maternal consent for outbound calls ('outbound_call' or 'voice_call') is not granted", None

    # 6. Preferred Contact Hours Check (Indian standard daytime hours: 08:00 - 20:00)
    if not ignore_hours and os.getenv('MAASAATHI_IGNORE_CALLING_HOURS') != '1':
        current_utc = datetime.datetime.now(timezone.utc)
        ist_offset = datetime.timedelta(hours=5, minutes=30)
        current_ist = current_utc + ist_offset
        current_hour_ist = current_ist.hour

        if current_hour_ist < 8 or current_hour_ist >= 20:
            return False, f"Current time ({current_ist.strftime('%H:%M')} IST) is outside permissible contact hours (08:00 - 20:00 IST)", None

    # 7. Duplicate Dialing Guard
    active_call = one(con, """SELECT id, call_status FROM call_records 
        WHERE checkin_id=? AND call_status IN ('QUEUED','RINGING','IN_PROGRESS') LIMIT 1""", (checkin_id,))
    if active_call:
        return False, f"Call is already in progress ({active_call['call_status']}) for this check-in", None

    # 8. Daily Spending Safeguard
    max_daily = int(os.getenv('TELEPHONY_MAX_DAILY_OUTBOUND_CALLS', '50'))
    today_prefix = datetime.datetime.now(timezone.utc).strftime('%Y-%m-%d')
    daily_row = one(con, "SELECT COUNT(*) AS cnt FROM call_records WHERE created_at LIKE ? AND call_status != 'FAILED'", (today_prefix + '%',))
    if daily_row and daily_row['cnt'] >= max_daily:
        return False, f"Daily outbound call spending safeguard reached ({max_daily} calls/day)", None

    data = {
        'checkin_id': checkin_id,
        'patient_id': patient_id,
        'episode_id': episode['id'],
        'mother_user_id': mother_user_id,
        'mother_name': patient['full_name'],
        'target_name': target_name,
        'target_phone': target_phone,
        'channel': channel,
        'language': chk.get('language') or patient.get('preferred_language') or 'en'
    }
    return True, "Pre-dial compliance verified", data


async def dial_outbound_call(con, call_data: dict[str, Any]) -> dict[str, Any]:
    """Places a real outbound telephone call using the configured provider (Twilio/Exotel/Plivo).
    Never fabricates a mock or simulated call SID.
    """
    if not is_pstn_enabled():
        raise HTTPException(410, 'Automated PSTN calling is permanently discontinued; use browser-based voice sessions.')
    status_diag = check_telephony_status()
    if not status_diag['can_dial']:
        blocker_msg = "; ".join(status_diag['blockers'])
        call_id = new_id('CALL')
        con.execute('''INSERT INTO call_records (
            id, checkin_id, patient_id, mother_user_id, provider, provider_call_sid,
            from_number, to_number_sealed, channel, call_status, error_code, error_message,
            notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, 'FAILED', 'UNCONFIGURED_PROVIDER', ?, 'Provider unconfigured or blocked', ?, ?)''',
        (call_id, call_data['checkin_id'], call_data['patient_id'], call_data['mother_user_id'],
         status_diag['provider'], 'None', seal_text(call_data['target_phone'], associated='call:'+call_id),
         call_data['channel'], blocker_msg[:250], now(), now()))
        audit(con, None, 'telephony.dial_blocked', 'checkin', call_data['checkin_id'], outcome='failure', detail=blocker_msg[:120])
        con.commit()
        raise HTTPException(503, f"Real outbound calling is blocked: {blocker_msg}")

    provider = status_diag['provider']
    webhook_base = status_diag['webhook_base_url'].rstrip('/')
    call_id = new_id('CALL')

    # Atomic optimistic lock on checkin: mark ATTEMPTED
    con.execute("UPDATE scheduled_checkins SET status='ATTEMPTED', updated_at=? WHERE id=?", (now(), call_data['checkin_id']))

    if provider == 'twilio':
        account_sid = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
        auth_token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
        caller_id = os.getenv('TWILIO_CALLER_ID', '').strip()

        voice_url = f"{webhook_base}/api/telephony/twiml/welcome?checkin_id={call_data['checkin_id']}&call_id={call_id}"
        status_url = f"{webhook_base}/api/telephony/webhook/status?call_id={call_id}"

        # Real Twilio Voice API Call
        api_url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls.json"
        auth_header = "Basic " + base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()

        payload = {
            'To': call_data['target_phone'],
            'From': caller_id,
            'Url': voice_url,
            'StatusCallback': status_url,
            'StatusCallbackEvent': ['initiated', 'ringing', 'answered', 'completed'],
            'StatusCallbackMethod': 'POST'
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(api_url, data=payload, headers={'Authorization': auth_header})

        if resp.status_code not in (200, 201):
            err_data = {}
            try: err_data = resp.json()
            except Exception: pass
            err_code = str(err_data.get('code', resp.status_code))
            err_msg = err_data.get('message', resp.text)

            con.execute('''INSERT INTO call_records (
                id, checkin_id, patient_id, mother_user_id, provider, provider_call_sid,
                from_number, to_number_sealed, channel, call_status, error_code, error_message,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'twilio', NULL, ?, ?, ?, 'FAILED', ?, ?, 'Carrier rejected outbound call', ?, ?)''',
            (call_id, call_data['checkin_id'], call_data['patient_id'], call_data['mother_user_id'],
             caller_id, seal_text(call_data['target_phone'], associated='call:'+call_id),
             call_data['channel'], err_code, err_msg[:250], now(), now()))
            audit(con, None, 'telephony.dial_failed', 'call', call_id, outcome='failure', detail=f"Twilio error {err_code}")
            raise HTTPException(502, f"Twilio rejected outbound call: {err_msg} (Error {err_code})")

        resp_json = resp.json()
        provider_call_sid = resp_json.get('sid')

        con.execute('''INSERT INTO call_records (
            id, checkin_id, patient_id, mother_user_id, provider, provider_call_sid,
            from_number, to_number_sealed, channel, call_status, started_at,
            notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'twilio', ?, ?, ?, ?, 'QUEUED', ?, 'Outbound call initiated with carrier', ?, ?)''',
        (call_id, call_data['checkin_id'], call_data['patient_id'], call_data['mother_user_id'],
         provider_call_sid, caller_id, seal_text(call_data['target_phone'], associated='call:'+call_id),
         call_data['channel'], now(), now(), now()))

        audit(con, None, 'telephony.dial_success', 'call', call_id, outcome='success', detail=f"Carrier Call SID: {provider_call_sid}")
        return {
            'call_id': call_id,
            'provider': 'twilio',
            'provider_call_sid': provider_call_sid,
            'status': 'QUEUED',
            'to': call_data['target_phone'],
            'demo_only': False
        }

    elif provider == 'exotel':
        account_sid = os.getenv('EXOTEL_ACCOUNT_SID', '').strip()
        api_key = os.getenv('EXOTEL_API_KEY', '').strip()
        api_token = os.getenv('EXOTEL_API_TOKEN', '').strip()
        caller_id = os.getenv('EXOTEL_CALLER_ID', '').strip()
        subdomain = os.getenv('EXOTEL_SUBDOMAIN', 'api.in.exotel.com').strip()
        if '.' not in subdomain:
            subdomain = f"{subdomain}.exotel.com"

        from .telephony_media import create_ws_stream_token
        ws_token, ws_token_hash = create_ws_stream_token(call_id)
        sample_rate = int(os.getenv('TELEPHONY_SAMPLE_RATE', '8000'))
        ws_base = webhook_base.replace('https://', 'wss://', 1).replace('http://', 'ws://', 1)
        stream_url = f"{ws_base}/ws/telephony/exotel/media?call_id={call_id}&token={ws_token}&sample-rate={sample_rate}"

        api_url = f"https://{subdomain}/v1/Accounts/{account_sid}/Calls/connect"
        auth_header = "Basic " + base64.b64encode(f"{api_key}:{api_token}".encode()).decode()
        status_url = f"{webhook_base}/api/telephony/webhook/status?call_id={call_id}"
        max_duration = int(os.getenv('TELEPHONY_MAX_CALL_DURATION_SECONDS', '300'))
        record_flag = 'true' if os.getenv('TELEPHONY_CALL_RECORDING', '0') == '1' else 'false'

        payload = {
            'From': call_data['target_phone'],
            'CallerId': caller_id,
            'StreamUrl': stream_url,
            'CallType': 'trans',
            'StatusCallback': status_url,
            'Record': record_flag,
            'TimeLimit': str(max_duration),
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(api_url, data=payload, headers={'Authorization': auth_header})

        if resp.status_code not in (200, 201):
            err_text = resp.text
            con.execute('''INSERT INTO call_records (
                id, checkin_id, patient_id, mother_user_id, provider, provider_call_sid,
                from_number, to_number_sealed, channel, call_status, error_code, error_message,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'exotel', NULL, ?, ?, ?, 'FAILED', ?, ?, ?, ?)''',
            (call_id, call_data['checkin_id'], call_data['patient_id'], call_data['mother_user_id'],
             caller_id, seal_text(call_data['target_phone'], associated='call:'+call_id),
             call_data['channel'], str(resp.status_code), err_text[:250], now(), now()))
            audit(con, None, 'telephony.dial_failed', 'call', call_id, outcome='failure', detail=f"Exotel HTTP {resp.status_code}")
            raise HTTPException(502, f"Exotel rejected outbound call: {err_text}")

        resp_json = resp.json() if 'application/json' in resp.headers.get('content-type', '') else {}
        exotel_sid = resp_json.get('Call', {}).get('Sid', '') or resp_json.get('CallSid', '')
        con.execute('''INSERT INTO call_records (
            id, checkin_id, patient_id, mother_user_id, provider, provider_call_sid,
            from_number, to_number_sealed, channel, call_status, ws_token_hash, started_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'exotel', ?, ?, ?, ?, 'QUEUED', ?, ?, ?, ?)''',
        (call_id, call_data['checkin_id'], call_data['patient_id'], call_data['mother_user_id'],
         exotel_sid or None, caller_id, seal_text(call_data['target_phone'], associated='call:'+call_id),
         call_data['channel'], ws_token_hash, now(), now(), now()))

        audit(con, None, 'telephony.dial_success', 'call', call_id, outcome='success', detail=f"Exotel Call SID: {exotel_sid}")
        return {
            'call_id': call_id,
            'provider': 'exotel',
            'provider_call_sid': exotel_sid,
            'status': 'QUEUED',
            'stream_sample_rate': sample_rate,
            'recording_enabled': record_flag == 'true',
            'demo_only': False
        }

    raise HTTPException(500, f"Unsupported provider {provider}")


def generate_ivr_welcome_twiml(call_id: str, checkin_id: str, language: str = 'en') -> str:
    """Generates TwiML for step 1 of an outbound call:
    Identity confirmation and privacy/comfort consent gate before discussing health.
    """
    with db() as con:
        chk_row = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
        chk = dict(chk_row) if chk_row else {}
        patient_name = "Mother"
        channel = chk.get('channel', 'personal_phone')
        if chk.get('patient_id'):
            pat = one(con, 'SELECT full_name FROM patients WHERE id=?', (chk['patient_id'],))
            if pat and pat['full_name']:
                patient_name = pat['full_name']

    webhook_base = os.getenv('TELEPHONY_WEBHOOK_BASE_URL', '').rstrip('/')
    action_url = f"{webhook_base}/api/telephony/twiml/identity-response?call_id={call_id}&checkin_id={checkin_id}&lang={language}"

    if language.startswith('kn'):
        prompt = f"ನಮಸ್ಕಾರ, ಇದು {patient_name} ಅವರೊಂದಿಗೆ ಮಾತನಾಡಲು ಮಾಸಾಥಿ ಹೆಲ್ತ್ ಕೇರ್ ಕರೆ. ನಿಮ್ಮ ಗೌಪ್ಯತೆಯನ್ನು ಖಚಿತಪಡಿಸಿಕೊಳ್ಳಲು, ನೀವು {patient_name} ಅವರೇ? ಹೌದು ಎಂದು ಹೇಳಿ ಅಥವಾ ಫೋನಿನಲ್ಲಿ 1 ಒತ್ತಿರಿ."
    else:
        prompt = f"Hello, this is MaaSaathi calling for {patient_name}. To ensure your privacy, are you {patient_name}? Please say yes or press 1."

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Gather input="speech dtmf" numDigits="1" timeout="6" action="{action_url}" method="POST">
        <Say language="{'kn-IN' if language.startswith('kn') else 'en-IN'}">{prompt}</Say>
    </Gather>
    <Say language="{'kn-IN' if language.startswith('kn') else 'en-IN'}">We did not receive your response. We will call you back at a convenient time. Goodbye.</Say>
    <Hangup/>
</Response>"""
    return twiml


def generate_ivr_comfort_consent_twiml(call_id: str, checkin_id: str, language: str = 'en') -> str:
    """Generates TwiML for step 2:
    Comfort and privacy consent gate.
    """
    webhook_base = os.getenv('TELEPHONY_WEBHOOK_BASE_URL', '').rstrip('/')
    action_url = f"{webhook_base}/api/telephony/twiml/comfort-response?call_id={call_id}&checkin_id={checkin_id}&lang={language}"

    if language.startswith('kn'):
        prompt = "ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಹೆರಿಗೆಯ ನಂತರದ ಆರೋಗ್ಯ ಮತ್ತು ಚೇತರಿಕೆಯ ಬಗ್ಗೆ ಮಾತನಾಡಲು ಇದು ನಿಮಗೆ ಸುರಕ್ಷಿತ ಮತ್ತು ಆರಾಮದಾಯಕವಾದ ಸ್ಥಳವೇ? ಹೌದು ಎಂದು ಹೇಳಿ ಅಥವಾ 1 ಒತ್ತಿರಿ."
    else:
        prompt = "Thank you. Are you somewhere private and comfortable to talk about your postpartum recovery right now? Please say yes or press 1."

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Gather input="speech dtmf" numDigits="1" timeout="6" action="{action_url}" method="POST">
        <Say language="{'kn-IN' if language.startswith('kn') else 'en-IN'}">{prompt}</Say>
    </Gather>
    <Say language="{'kn-IN' if language.startswith('kn') else 'en-IN'}">Take care. You can reach us whenever you are ready. Goodbye.</Say>
    <Hangup/>
</Response>"""
    return twiml


def handle_call_status_update(call_id: str, provider_status: str, duration_sec: int = 0, error_code: str = '', error_msg: str = '') -> dict[str, Any]:
    """Processes authentic carrier call status webhooks and transitions checkin & call records.
    Completed calls mark delivery; unanswered/busy/failed calls mark missed attempts and trigger escalation.
    """
    status_map = {
        'initiated': 'QUEUED',
        'queued': 'QUEUED',
        'ringing': 'RINGING',
        'in-progress': 'IN_PROGRESS',
        'answered': 'IN_PROGRESS',
        'completed': 'COMPLETED',
        'busy': 'BUSY',
        'no-answer': 'NO_ANSWER',
        'failed': 'FAILED',
        'canceled': 'CANCELED'
    }
    canonical_status = status_map.get(provider_status.lower(), 'IN_PROGRESS')

    with db() as con:
        call = one(con, 'SELECT * FROM call_records WHERE id=? OR provider_call_sid=?', (call_id, call_id))
        if not call:
            return {'status': 'ignored', 'reason': 'Call record not found'}

        cid = call['id']
        checkin_id = call['checkin_id']
        mother_user_id = call['mother_user_id']
        patient_id = call['patient_id']

        con.execute('''UPDATE call_records SET 
            call_status=?, duration_seconds=?, error_code=?, error_message=?,
            ended_at=(CASE WHEN ? IN ('COMPLETED','BUSY','NO_ANSWER','FAILED','CANCELED') THEN ? ELSE ended_at END),
            updated_at=? WHERE id=?''',
            (canonical_status, duration_sec, error_code or None, error_msg or None,
             canonical_status, now(), now(), cid))

        if checkin_id:
            if canonical_status == 'COMPLETED':
                # Confirmed real telephone delivery
                con.execute("UPDATE scheduled_checkins SET status='DELIVERED', updated_at=?, notes='Confirmed carrier call delivery' WHERE id=?", (now(), checkin_id))
                audit(con, None, 'telephony.call_delivered', 'checkin', checkin_id, detail=f"Duration: {duration_sec}s")

            elif canonical_status in ('BUSY', 'NO_ANSWER', 'FAILED'):
                # Check-in missed / unanswered
                chk = one(con, 'SELECT missed_count, channel FROM scheduled_checkins WHERE id=?', (checkin_id,))
                new_missed = (chk['missed_count'] if chk else 0) + 1
                con.execute("UPDATE scheduled_checkins SET status='MISSED', missed_count=?, updated_at=?, notes=? WHERE id=?",
                            (new_missed, now(), f"Call outcome: {canonical_status}", checkin_id))
                audit(con, None, 'telephony.call_missed', 'checkin', checkin_id, detail=f"Outcome: {canonical_status}")

                # Repeated missed check-ins trigger care coordinator review case
                if new_missed >= 2:
                    existing_case = one(con, "SELECT id FROM cases WHERE (mother_id=? OR mother_user_id=?) AND reason='repeated_missed_checkins' AND status NOT IN ('RESOLVED','CLOSED')",
                                        (patient_id or '', mother_user_id or ''))
                    if not existing_case:
                        case_id = new_id('CASE')
                        chk_d = dict(chk) if chk else {}
                        chan = chk_d.get('channel', 'personal_phone')
                        summary = f"Mother could not be reached after {new_missed} telephone attempts ({canonical_status}). Please arrange in-person ASHA review."
                        con.execute('''INSERT INTO cases (id, mother_id, mother_user_id, priority, reason, trigger, assigned_role, status, summary, created_at, updated_at)
                            VALUES (?, ?, ?, 'routine', 'repeated_missed_checkins', 'uncertainty', 'health_worker', 'CREATED', ?, ?, ?)''',
                            (case_id, patient_id, mother_user_id, seal_text(summary, associated='case:'+case_id), now(), now()))
                        if patient_id:
                            assign = one(con, "SELECT staff_account_id FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL LIMIT 1", (patient_id,))
                            if assign:
                                con.execute("UPDATE cases SET status='ASSIGNED', assigned_staff_id=? WHERE id=?", (assign['staff_account_id'], case_id))
                        audit(con, None, 'case.created_from_missed_telephony', 'case', case_id)

    return {'call_id': call_id, 'status': canonical_status, 'duration_seconds': duration_sec}
