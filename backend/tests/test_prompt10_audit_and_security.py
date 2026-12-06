import hashlib
import hmac
import json
import shutil
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app import core
from app.main import app
from app.voice import safety, validate_generated_sentence


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / 'test_p10.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('P' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with core.db() as con:
        core.ensure_mother_profile_demographics(con)
        core.ensure_session_comfort_consent(con)
        core.ensure_unified_identity_schema(con)
        core.ensure_followup_and_trusted_contact_schema(con)
        core.ensure_telephony_schema(con)
    with TestClient(app) as client:
        yield client


def _make_mother(client, name='Anitha'):
    uid = core.new_id('MOTHER')
    with core.db() as con:
        con.execute(
            "INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?, 'mother',0,?,?)",
            (uid, f'sub:{uid}', f'{uid}@example.com', name, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO mother_profiles(user_id,full_name,age,preferred_language,delivery_date,contact_method,is_synthetic,created_at,updated_at) VALUES(?,?,27,'en','2026-10-15','personal_phone',0,?,?)",
            (uid, name, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?, 'ai_support',1,'2026-11-21','test',?)",
            (uid, core.now())
        )
        tok = core.create_session(con, uid)
    client.cookies.set('maasaathi_session', tok)
    client.cookies.set('maasaathi_csrf', core.csrf_for(tok))
    return uid, {'X-CSRF-Token': core.csrf_for(tok)}


def _make_staff(client, email, role):
    uid = core.new_id('STAFFU')
    sid = core.new_id('STAFF')
    with core.db() as con:
        con.execute(
            "INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?, 'staff',0,?,?)",
            (uid, f'staff:{uid}', email, email, core.now(), core.now())
        )
        con.execute(
            "INSERT INTO staff_accounts(id,user_id,email,role,status,created_via,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,'approved','bootstrap',0,?,?)",
            (sid, uid, email, role, core.now(), core.now())
        )
        tok = core.create_session(con, uid)
    return uid, sid, tok, {'X-CSRF-Token': core.csrf_for(tok)}


def test_negation_and_postpartum_psychosis_safety():
    # Negated symptoms must NOT falsely escalate
    assert safety("No, I am not having heavy bleeding.")[0] == 'CONTINUE'
    assert safety("I don't have chest pain or difficulty breathing.")[0] == 'CONTINUE'
    assert safety("ನನಗೆ ಎದೆ ನೋವಿಲ್ಲ ಮತ್ತು ರಕ್ತಸ್ರಾವವಿಲ್ಲ.")[0] == 'CONTINUE'

    # Active breathing difficulty & Kannada inability to breathe MUST still escalate
    assert safety("I can't breathe properly")[0] == 'URGENT_ESCALATION'
    assert safety("ನನಗೆ ಉಸಿರಾಡಲು ಆಗುತ್ತಿಲ್ಲ")[0] == 'URGENT_ESCALATION'

    # Postpartum psychosis & severe self-harm MUST escalate
    assert safety("I am hearing voices telling me things")[0] == 'URGENT_ESCALATION'
    assert safety("I am hallucinating and feel like this is not my baby")[0] == 'URGENT_ESCALATION'


def test_repeated_uncertainty_triggers_human_handoff(env):
    uid, headers = _make_mother(env)
    sid = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()['session_id']

    # First uncertain turn -> CLARIFY, no case
    r1 = env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': 'muffled audio', 'transcription_uncertain': True})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1['decision'] == 'CLARIFY'
    assert d1['case_id'] is None

    # Second uncertain turn -> ABSTAIN_AND_REFER with real human handoff case
    r2 = env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': 'still unclear', 'transcription_uncertain': True})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2['decision'] == 'ABSTAIN_AND_REFER'
    assert d2['decision_detail']['reason_code'] == 'repeated_uncertainty'
    assert d2['case_id'] is not None


def test_streaming_turn_endpoint_and_sentence_validation(env):
    uid, headers = _make_mother(env)
    sid = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()['session_id']

    # Urgent turn over /api/turn/stream delivers validated sentence events + done event
    res = env.post('/api/turn/stream', headers=headers, json={'session_id': sid, 'text': 'I have severe chest pain'})
    assert res.status_code == 200
    events = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    sentence_events = [e for e in events if e['type'] == 'sentence']
    done_events = [e for e in events if e['type'] == 'done']
    assert len(sentence_events) >= 1
    assert all(e.get('safety_validated') is True for e in sentence_events)
    assert len(done_events) == 1
    assert done_events[0]['decision'] == 'URGENT_ESCALATION'
    assert done_events[0]['case_id'] is not None

    # Per-sentence validator blocks false emergency-contact claims
    with pytest.raises(Exception):
        validate_generated_sentence("I have already called an ambulance for you.", "en-IN")


def test_security_hardening_telephony_and_fact_correction(env, monkeypatch):
    # 1. Mother cannot trigger global scheduled telephony or another mother's checkin
    uid1, headers1 = _make_mother(env, 'MotherOne')
    assert env.post('/api/telephony/trigger-scheduled', headers=headers1).status_code == 403

    uid2, headers2 = _make_mother(env, 'MotherTwo')
    chk_id = core.new_id('CHECKIN')
    with core.db() as con:
        con.execute(
            "INSERT INTO scheduled_checkins(id,mother_user_id,scheduled_for,language,status,channel,created_at) VALUES(?,?,?,'en','SCHEDULED','personal_phone',?)",
            (chk_id, uid2, '2026-12-01T10:00:00+00:00', core.now())
        )
    env.cookies.set('maasaathi_session', env.cookies.get('maasaathi_session'))
    # Switch back to MotherOne
    with core.db() as con:
        tok1 = core.create_session(con, uid1)
    env.cookies.set('maasaathi_session', tok1)
    env.cookies.set('maasaathi_csrf', core.csrf_for(tok1))
    assert env.post('/api/telephony/test-call', headers={'X-CSRF-Token': core.csrf_for(tok1)}, json={'checkin_id': chk_id}).status_code == 403

    # 2. Webhook signature verification when TELEPHONY_WEBHOOK_SECRET is configured
    monkeypatch.setenv('TELEPHONY_WEBHOOK_SECRET', 'super-secret-webhook-key')
    assert env.post('/api/telephony/webhook/status?call_id=CALL-1', json={'CallStatus': 'completed'}).status_code == 403

    # 3. Unassigned worker cannot correct medical facts for another worker's patient
    w1_uid, w1_id, w1_tok, w1_hdr = _make_staff(env, 'w1@example.com', 'health_worker')
    _, w2_id, w2_tok, w2_hdr = _make_staff(env, 'w2@example.com', 'health_worker')
    pat_id = core.new_id('PAT')
    rep_id = core.new_id('REP')
    fact_id = core.new_id('FACT')
    with core.db() as con:
        con.execute("INSERT INTO patients(id,full_name,preferred_language,contact_method,is_synthetic,created_at,updated_at) VALUES(?,'Lakshmi','en','none',0,?,?)", (pat_id, core.now(), core.now()))
        con.execute("INSERT INTO patient_worker_assignments(id,patient_id,staff_account_id,assigned_by,created_at) VALUES(?,?,?,?,?)", (core.new_id('PWA'), pat_id, w1_id, w1_uid, core.now()))
        con.execute("INSERT INTO reports(id,patient_id,uploader_user_id,original_name,storage_key,category,mime_type,size_bytes,sha256,status,scan_status,ocr_status,ai_summary_status,consent_version,sharing_state,is_synthetic,created_at,updated_at) VALUES(?,?,?,'r.pdf','key-1','lab_or_scan','application/pdf',10,?,'READY','CLEAN','COMPLETE','COMPLETE','2026-11-21','PRIVATE',0,?,?)", (rep_id, pat_id, w1_uid, 'a'*64, core.now(), core.now()))
        con.execute("INSERT INTO medical_facts(id,report_id,patient_id,fact_type,fact_name,fact_value,verification_status,created_at,updated_at) VALUES(?,?,?,'lab_result','hemoglobin','9.2','unverified',?,?)", (fact_id, rep_id, pat_id, core.now(), core.now()))

    env.cookies.set('maasaathi_session', w2_tok)
    env.cookies.set('maasaathi_csrf', core.csrf_for(w2_tok))
    assert env.patch(f'/api/reports/{rep_id}/facts/{fact_id}', headers=w2_hdr, json={'fact_value': '10.5', 'correction_note': 'typo'}).status_code == 403

    env.cookies.set('maasaathi_session', w1_tok)
    env.cookies.set('maasaathi_csrf', core.csrf_for(w1_tok))
    assert env.patch(f'/api/reports/{rep_id}/facts/{fact_id}', headers=w1_hdr, json={'fact_value': '10.5', 'correction_note': 'verified'}).status_code == 200


def test_off_topic_domain_scope_guard(env):
    from app.voice import is_off_topic_query
    assert is_off_topic_query("What is Python?") is True
    assert is_off_topic_query("Who is Elon Musk?") is True
    assert is_off_topic_query("ಪೈಥಾನ್ ಎಂದರೇನು?") is True
    assert is_off_topic_query("My baby is sleeping a lot, is that okay?") is False
    assert is_off_topic_query("I have a mild fever after delivery") is False

    uid, headers = _make_mother(env, 'Kavitha')
    sid = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()['session_id']
    # Confirm comfort consent
    env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': 'Yes I am comfortable'})
    res = env.post('/api/turn', headers=headers, json={'session_id': sid, 'text': 'Who is Elon Musk?'})
    assert res.status_code == 200
    assert 'postpartum recovery' in res.json()['reply'].lower()
    assert 'tesla' not in res.json()['reply'].lower() and 'spacex' not in res.json()['reply'].lower()
