"""Comprehensive verification for Prompt 08:
Real Outbound AI Voice Calling & Indian PSTN Telephony Engine.

Verifies:
1. Real provider configuration diagnostics, regulatory notes (TRAI TCCCPR, DND, calling hours), and exact blocker detection.
2. Zero simulation: never claims calls succeeded or creates fake provider SIDs without authentic credentials.
3. Pre-dial compliance & safety validator:
   - Mothers without phone contacts (contact_method='none') are NEVER dialed (worker-visit alternative preserved).
   - Missing explicit maternal consent ('outbound_call'/'voice_call') blocks dialing.
   - Trusted-person calls require explicit 'trusted_person_contact' maternal consent.
   - Calling hours guard prevents nighttime dialing.
   - Duplicate dialing guard prevents concurrent calls for the same check-in.
4. IVR identity verification and comfort consent gates:
   - Call checks speaker identity first; terminates without health disclosure if not mother.
   - Call checks privacy/comfort consent before discussing postpartum health.
5. Authentic carrier webhook status transitions:
   - 'completed' carrier status updates check-in to DELIVERED with duration.
   - 'busy' / 'no-answer' carrier status updates check-in to MISSED and increments missed_count.
   - Repeated missed attempts (missed_count >= 2) trigger automated care coordination case.
6. Recovery Timeline integration: confirmed delivered calls appear with 'human_confirmed_action'.
7. Persistent background scheduler: due check-ins are evaluated safely with channel-specific handling.
"""
from __future__ import annotations
import datetime
from datetime import timedelta, timezone
from pathlib import Path
import shutil
import uuid
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import core
from app.reports import resolve_patient_for_user
from app.timeline import build_patient_timeline
from app.telephony import (check_telephony_status, validate_pre_dial_compliance,
                           handle_call_status_update, generate_ivr_welcome_twiml,
                           generate_ivr_comfort_consent_twiml)
from app.scheduler import check_and_execute_due_checkins


@pytest.fixture
def test_env(tmp_path, monkeypatch):
    """Isolated copy of real database for Prompt 08 tests."""
    db_path = tmp_path / 'test_p08.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)

    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('K' * 64))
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


def _create_mother(client, name="Shobha Devi", lang="en", contact_method="personal_phone", phone="+919876543210"):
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
               VALUES (?, ?, 24, ?, '2026-11-02', ?, 0, ?, ?)''',
            (user_id, name, lang, contact_method, core.now(), core.now())
        )
        for ctype in ('ai_support', 'report_storage', 'report_ai_processing', 'human_report_review', 'outbound_call', 'voice_call'):
            con.execute(
                '''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
                   VALUES (?, ?, 1, '2026-11-21', 'test', ?)''',
                (user_id, ctype, core.now())
            )
        pat = resolve_patient_for_user(con, user_id)
        if pat:
            ep = core.one(con, "SELECT id FROM pregnancy_episodes WHERE patient_id=? AND status='active'", (pat['id'],))
            if not ep:
                con.execute('''INSERT INTO pregnancy_episodes (id, patient_id, episode_type, delivery_date, status, created_at, updated_at)
                    VALUES (?, ?, 'postpartum', '2026-11-02', 'active', ?, ?)''',
                    (core.new_id('EPISODE'), pat['id'], core.now(), core.now()))
            if phone:
                con.execute("UPDATE patients SET contact_phone_sealed=? WHERE id=?",
                            (core.seal_text(phone, associated='patient:'+pat['id']), pat['id']))
        token = core.create_session(con, user_id)

    client.cookies.set('maasaathi_session', token)
    client.cookies.set('maasaathi_csrf', core.csrf_for(token))
    return {
        'user_id': user_id,
        'email': email,
        'token': token,
        'csrf': core.csrf_for(token),
        'patient_id': pat['id'] if pat else None,
        'phone': phone
    }


def test_telephony_status_diagnostics_and_blockers(test_env, monkeypatch):
    """When credentials or public webhook URLs are missing, the system reports exact blockers rather than faking readiness."""
    client = test_env

    # 1. Without credentials
    monkeypatch.delenv('TWILIO_ACCOUNT_SID', raising=False)
    monkeypatch.delenv('EXOTEL_ACCOUNT_SID', raising=False)
    monkeypatch.delenv('TELEPHONY_WEBHOOK_BASE_URL', raising=False)

    res = client.get('/api/telephony/status')
    assert res.status_code == 200
    diag = res.json()
    assert diag['is_configured'] is False
    assert diag['can_dial'] is False
    assert diag['pstn_discontinued'] is True
    assert diag['browser_calling_enabled'] is True
    assert diag['blockers'] == []
    assert any('discontinued' in n.lower() for n in diag['regulatory_and_carrier_notes'])

    # 2. Configured Twilio but missing HTTPS base URL
    monkeypatch.setenv('MAASAATHI_PSTN_ENABLED', '1')
    monkeypatch.setenv('PSTN_PROVIDER', 'twilio')
    monkeypatch.setenv('TWILIO_ACCOUNT_SID', 'AC' + 'x' * 32)
    monkeypatch.setenv('TWILIO_AUTH_TOKEN', 'token_' + 'x' * 32)
    monkeypatch.setenv('TWILIO_CALLER_ID', '+918012345678')
    monkeypatch.setenv('TELEPHONY_WEBHOOK_BASE_URL', 'http://insecure-http.com')

    res2 = client.get('/api/telephony/status')
    diag2 = res2.json()
    assert diag2['is_configured'] is False
    assert any('https' in b.lower() for b in diag2['blockers'])

    # 3. Fully configured Twilio with public HTTPS tunnel
    monkeypatch.setenv('TELEPHONY_WEBHOOK_BASE_URL', 'https://telephony.maasaathi.org')
    res3 = client.get('/api/telephony/status')
    diag3 = res3.json()
    assert diag3['is_configured'] is True
    assert diag3['can_dial'] is True
    assert len(diag3['blockers']) == 0


def test_predial_safety_blocks_mother_without_phone(test_env):
    """Mothers with contact_method='none' are strictly blocked from phone dialing; worker-visit alternative preserved."""
    client = test_env
    mother_no_phone = _create_mother(client, name="Kamalamma", contact_method="none", phone="")

    # Create scheduled check-in
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'kn',
        'channel': 'worker_visit'
    }, headers={'X-CSRF-Token': mother_no_phone['csrf']})
    chk_id = res.json()['id']

    with core.db() as con:
        valid, reason, data = validate_pre_dial_compliance(con, chk_id)
        assert valid is False
        assert 'worker visit' in reason.lower() or 'no phone' in reason.lower()
        assert data is None


def test_predial_safety_blocks_missing_outbound_consent(test_env):
    """If mother revokes or has not granted outbound calling consent, dialing is strictly blocked."""
    client = test_env
    mother = _create_mother(client, name="Rekha")

    # Revoke outbound_call and voice_call consent
    client.post('/api/mothers/consents', json={'consent_type': 'outbound_call', 'granted': False}, headers={'X-CSRF-Token': mother['csrf']})
    client.post('/api/mothers/consents', json={'consent_type': 'voice_call', 'granted': False}, headers={'X-CSRF-Token': mother['csrf']})

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    chk_id = res.json()['id']

    with core.db() as con:
        valid, reason, data = validate_pre_dial_compliance(con, chk_id)
        assert valid is False
        assert 'consent' in reason.lower()


def test_trusted_person_dialing_requires_explicit_consent(test_env):
    """Scheduling or dialing via trusted person requires explicit maternal 'trusted_person_contact' consent."""
    client = test_env
    mother = _create_mother(client, name="Sujatha")

    # Manually insert checkin with trusted_person without granting consent
    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    chk_id = core.new_id('CHK')
    with core.db() as con:
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, patient_id, scheduled_for, language, status, channel, trusted_person_name, trusted_person_phone, created_at)
            VALUES (?, ?, ?, ?, 'en', 'SCHEDULED', 'trusted_person', 'Anil', '+919988776655', ?)''',
            (chk_id, mother['user_id'], mother['patient_id'], future_time, core.now()))

        valid, reason, data = validate_pre_dial_compliance(con, chk_id)
        assert valid is False
        assert 'trusted person' in reason.lower()

        # Grant trusted_person_contact consent
        con.execute('''INSERT INTO consent_events (mother_user_id, consent_type, granted, consent_version, source, created_at)
            VALUES (?, 'trusted_person_contact', 1, '2026-11-21', 'test', ?)''', (mother['user_id'], core.now()))

        valid2, reason2, data2 = validate_pre_dial_compliance(con, chk_id)
        assert valid2 is True
        assert data2['target_name'] == 'Anil'
        assert data2['target_phone'] == '+919988776655'


def test_ivr_identity_confirmation_and_comfort_consent_gate(test_env):
    """IVR calls require speaker identity verification and comfort consent before health info is discussed."""
    client = test_env
    mother = _create_mother(client, name="Deepa", lang="kn")

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'kn',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    chk_id = res.json()['id']
    call_id = core.new_id('CALL')

    with core.db() as con:
        con.execute('''INSERT INTO call_records (id, checkin_id, patient_id, mother_user_id, provider, from_number, to_number_sealed, channel, call_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'twilio', '+918012345678', 'sealed', 'personal_phone', 'RINGING', ?, ?)''',
            (call_id, chk_id, mother['patient_id'], mother['user_id'], core.now(), core.now()))

    # 1. Step 1: Welcome & Identity check
    res_welcome = client.post(f'/api/telephony/twiml/welcome?checkin_id={chk_id}&call_id={call_id}')
    assert res_welcome.status_code == 200
    assert 'xml' in res_welcome.headers.get('content-type', '')
    assert 'Deepa' in res_welcome.text
    assert 'ಗೌಪ್ಯತೆ' in res_welcome.text or 'privacy' in res_welcome.text.lower()

    # 2. Step 1 Declined: Person says "No / not Deepa"
    res_id_declined = client.post(f'/api/telephony/twiml/identity-response?call_id={call_id}&checkin_id={chk_id}&lang=kn', data={'Digits': '2', 'SpeechResult': 'No, she is not here'})
    assert res_id_declined.status_code == 200
    # Must NOT disclose personal medical details
    assert 'ಗೌಪ್ಯತೆಯನ್ನು ಕಾಪಾಡಲು' in res_id_declined.text or 'protect' in res_id_declined.text
    assert 'Hangup' in res_id_declined.text

    with core.db() as con:
        call = core.one(con, 'SELECT identity_confirmed FROM call_records WHERE id=?', (call_id,))
        assert call['identity_confirmed'] == 0

    # 3. Step 1 Confirmed: Person confirms "ಹೌದು, ನಾನೇ Deepa"
    res_id_confirmed = client.post(f'/api/telephony/twiml/identity-response?call_id={call_id}&checkin_id={chk_id}&lang=kn', data={'Digits': '1', 'SpeechResult': 'ಹೌದು'})
    assert res_id_confirmed.status_code == 200
    # Proceeds to Comfort Consent check
    assert 'ಆರಾಮದಾಯಕವಾದ ಸ್ಥಳವೇ' in res_id_confirmed.text or 'comfortable' in res_id_confirmed.text

    # 4. Step 2 Confirmed: Comfort consent granted -> starts AI conversation
    res_comfort_ok = client.post(f'/api/telephony/twiml/comfort-response?call_id={call_id}&checkin_id={chk_id}&lang=kn', data={'Digits': '1'})
    assert res_comfort_ok.status_code == 200
    assert 'ಚೇತರಿಕೆ' in res_comfort_ok.text or 'recovery' in res_comfort_ok.text


def test_carrier_webhook_status_completed_and_missed_handling(test_env):
    """Authentic carrier status webhooks update call_records and scheduled_checkins."""
    client = test_env
    mother = _create_mother(client, name="Sunitha")

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    chk_id = res.json()['id']
    call_id = core.new_id('CALL')

    with core.db() as con:
        con.execute('''INSERT INTO call_records (id, checkin_id, patient_id, mother_user_id, provider, from_number, to_number_sealed, channel, call_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'twilio', '+918012345678', 'sealed', 'personal_phone', 'IN_PROGRESS', ?, ?)''',
            (call_id, chk_id, mother['patient_id'], mother['user_id'], core.now(), core.now()))

    # 1. Carrier sends 'completed' status with 120s duration
    res_complete = client.post(f'/api/telephony/webhook/status?call_id={call_id}', data={
        'CallStatus': 'completed',
        'CallDuration': '120'
    })
    assert res_complete.status_code == 200

    with core.db() as con:
        chk = core.one(con, 'SELECT status, notes FROM scheduled_checkins WHERE id=?', (chk_id,))
        assert chk['status'] == 'DELIVERED'
        call = core.one(con, 'SELECT call_status, duration_seconds FROM call_records WHERE id=?', (call_id,))
        assert call['call_status'] == 'COMPLETED'
        assert call['duration_seconds'] == 120

    # 2. Timeline includes completed carrier call with human_confirmed_action
    timeline_res = client.get('/api/recovery/timeline', headers={'X-CSRF-Token': mother['csrf']})
    assert timeline_res.status_code == 200
    call_events = [e for e in timeline_res.json() if 'Carrier Telephone' in e['label']]
    assert len(call_events) >= 1
    assert call_events[0]['source'] == 'human_confirmed_action'
    assert '120s' in call_events[0]['detail']

    # 3. Repeated missed carrier call test: 2 busy/no-answer events trigger care team escalation
    call2_id = core.new_id('CALL2')
    chk2_id = core.new_id('CHK2')
    with core.db() as con:
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, patient_id, scheduled_for, language, status, channel, missed_count, created_at)
            VALUES (?, ?, ?, ?, 'en', 'ATTEMPTED', 'personal_phone', 1, ?)''',
            (chk2_id, mother['user_id'], mother['patient_id'], future_time, core.now()))
        con.execute('''INSERT INTO call_records (id, checkin_id, patient_id, mother_user_id, provider, from_number, to_number_sealed, channel, call_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'twilio', '+918012345678', 'sealed', 'personal_phone', 'RINGING', ?, ?)''',
            (call2_id, chk2_id, mother['patient_id'], mother['user_id'], core.now(), core.now()))

    # Carrier reports 'busy' -> missed_count becomes 2 -> triggers case!
    client.post(f'/api/telephony/webhook/status?call_id={call2_id}', data={'CallStatus': 'busy'})

    with core.db() as con:
        chk2 = core.one(con, 'SELECT status, missed_count FROM scheduled_checkins WHERE id=?', (chk2_id,))
        assert chk2['status'] == 'MISSED'
        assert chk2['missed_count'] == 2
        case = core.one(con, "SELECT id, reason, priority FROM cases WHERE mother_user_id=? AND reason='repeated_missed_checkins'", (mother['user_id'],))
        assert case is not None


def test_persistent_scheduler_due_checkin_execution(test_env):
    """Background scheduler processes due check-ins safely, respecting channels and reporting blockers."""
    client = test_env
    mother = _create_mother(client, name="Latha", contact_method="none")

    # Due worker visit checkin in the past
    past_time = (datetime.datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    chk_id = core.new_id('DUE_CHK')
    with core.db() as con:
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, patient_id, scheduled_for, language, status, channel, created_at)
            VALUES (?, ?, ?, ?, 'kn', 'SCHEDULED', 'worker_visit', ?)''',
            (chk_id, mother['user_id'], mother['patient_id'], past_time, core.now()))

    # Execute scheduler check as authorized care_coordinator (mothers cannot trigger global scheduler)
    assert client.post('/api/telephony/trigger-scheduled', headers={'X-CSRF-Token': mother['csrf']}).status_code == 403
    coord_uid = core.new_id('COORD_U')
    coord_sid = core.new_id('COORD_S')
    with core.db() as con:
        con.execute("INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,'Coord','staff',0,?,?)",
                    (coord_uid, f'staff:{coord_uid}', 'coord_p08@example.com', core.now(), core.now()))
        con.execute("INSERT INTO staff_accounts(id,user_id,email,role,status,created_via,is_synthetic,created_at,updated_at) VALUES(?,?,?,'care_coordinator','approved','bootstrap',0,?,?)",
                    (coord_sid, coord_uid, 'coord_p08@example.com', core.now(), core.now()))
        coord_tok = core.create_session(con, coord_uid)
    client.cookies.set('maasaathi_session', coord_tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(coord_tok))
    executed = client.post('/api/telephony/trigger-scheduled', headers={'X-CSRF-Token': core.csrf_for(coord_tok)})
    assert executed.status_code == 200
    data = executed.json()
    assert data['count'] >= 1
    # Worker visit was safely preserved, not dialed
    matching = [x for x in data['executed'] if x.get('checkin_id') == chk_id]
    assert len(matching) == 1
    assert matching[0]['action'] == 'worker_visit_preserved'


def test_test_call_endpoint_rejects_unconfigured_without_simulation(test_env, monkeypatch):
    """The /api/telephony/test-call endpoint rejects unconfigured providers with HTTP 503 and never fabricates a fake call."""
    client = test_env
    monkeypatch.setenv('MAASAATHI_PSTN_ENABLED', '1')
    monkeypatch.delenv('TWILIO_ACCOUNT_SID', raising=False)
    monkeypatch.delenv('EXOTEL_ACCOUNT_SID', raising=False)
    mother = _create_mother(client, name="Girija")

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    chk_id = res.json()['id']

    # Trigger test call -> must return 503 because real provider credentials are not set
    call_res = client.post('/api/telephony/test-call', json={'checkin_id': chk_id}, headers={'X-CSRF-Token': mother['csrf']})
    assert call_res.status_code in (410, 503)
    assert any(k in call_res.json()['detail'].lower() for k in ('blocked', 'provider', 'discontinued'))

    # Verify no fake provider call SID was stored
    with core.db() as con:
        calls = core.rows(con, 'SELECT provider_call_sid, call_status, error_code FROM call_records WHERE checkin_id=?', (chk_id,))
        assert len(calls) == 1
        assert calls[0]['provider_call_sid'] is None
        assert calls[0]['call_status'] == 'FAILED'
        assert calls[0]['error_code'] == 'UNCONFIGURED_PROVIDER'


def test_calling_hours_compliance_guards_nighttime(test_env, monkeypatch):
    """Calling hours guard strictly prevents automated outbound calls outside 08:00 - 20:00 IST."""
    client = test_env
    # Enforce hours check specifically in this test
    monkeypatch.delenv('MAASAATHI_IGNORE_CALLING_HOURS', raising=False)
    mother = _create_mother(client, name="Chaitra")

    future_time = (datetime.datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    res = client.post('/api/calls/schedule', json={
        'scheduled_for': future_time,
        'language': 'en',
        'channel': 'personal_phone'
    }, headers={'X-CSRF-Token': mother['csrf']})
    chk_id = res.json()['id']

    # When testing outside permissible daytime hours (08:00-20:00 IST)
    current_utc = datetime.datetime.now(timezone.utc)
    current_ist = current_utc + datetime.timedelta(hours=5, minutes=30)
    current_hour_ist = current_ist.hour

    with core.db() as con:
        valid, reason, _ = validate_pre_dial_compliance(con, chk_id, ignore_hours=False)
        if current_hour_ist < 8 or current_hour_ist >= 20:
            assert valid is False
            assert 'permissible contact hours' in reason.lower()
        else:
            assert valid is True
