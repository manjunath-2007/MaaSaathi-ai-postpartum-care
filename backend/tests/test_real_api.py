"""Isolated API contract/security tests. Fixture identities never enter the shipped DB."""
import base64
import os
import shutil
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app import core
from app.main import app

@pytest.fixture
def env(tmp_path,monkeypatch):
    db_path=tmp_path/'test_real.db'
    shutil.copy2(Path(__file__).parents[1]/'maasaathi_real.db',db_path)
    monkeypatch.setattr(core,'DB_PATH',db_path)
    monkeypatch.setattr(core,'STORAGE',tmp_path/'uploads')
    from app import reports
    monkeypatch.setattr(reports,'STORAGE',tmp_path/'uploads')
    monkeypatch.setenv('MAASAATHI_DB',str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES','0')
    monkeypatch.setenv('APP_SESSION_SECRET','only-for-test-fixture-'+('R'*64))
    monkeypatch.setenv('MAASAATHI_REPORT_ENCRYPTION_KEY',base64.urlsafe_b64encode(os.urandom(32)).decode())
    monkeypatch.setenv('OLLAMA_BASE_URL','http://127.0.0.1:11438')
    monkeypatch.setenv('COOKIE_SECURE','0')
    with TestClient(app) as client:yield client


def mother(client,email='person@example.invalid'):
    with core.db() as con:
        uid=core.new_id('MOTHER')
        con.execute('INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                  (uid,core.new_id('OIDC'),email,'Test fixture identity','mother',core.now(),core.now()))
        raw=core.create_session(con,uid,'test_fixture')
    client.cookies.set('maasaathi_session',raw)
    client.cookies.set('maasaathi_csrf',core.csrf_for(raw))
    return uid,{'X-CSRF-Token':core.csrf_for(raw)}


def profile(client,headers):
    return client.post('/api/mothers/profile',headers=headers,json={'name':'Test Mother','age':28,'preferred_language':'en','delivery_date':'2026-11-01',
      'contact_method':'none','ai_consent':True,'report_consent':True,'professional_consent':False,
      'not_safe_to_talk_now':False})


def test_health_real_and_unauthorized(env):
    assert env.get('/api/health').json()['data_mode']=='real'
    assert env.get('/api/mothers/profile').status_code==401
    assert env.get('/api/reports').status_code==401
    assert env.get('/api/cases').status_code==401


def test_profile_requires_and_returns_mother_demographics(env):
    _,headers=mother(env)
    response=profile(env,headers)
    assert response.status_code==200
    assert response.json()['name']=='Test Mother'
    assert response.json()['age']==28
    assert profile(env,headers).json()['age']==28
    invalid_age=env.post('/api/mothers/profile',headers=headers,json={
      'name':'Test Mother','age':9,'preferred_language':'en','delivery_date':'2026-11-01',
      'contact_method':'none','ai_consent':False,'report_consent':False,
      'professional_consent':False,'not_safe_to_talk_now':False})
    invalid_name=env.post('/api/mothers/profile',headers=headers,json={
      'name':'   ','age':28,'preferred_language':'en','delivery_date':'2026-11-01',
      'contact_method':'none','ai_consent':False,'report_consent':False,
      'professional_consent':False,'not_safe_to_talk_now':False})
    assert invalid_age.status_code==422
    assert invalid_name.status_code==422


def test_logout_revokes_session(env):
    _,headers=mother(env)
    response=env.post('/api/auth/logout',headers=headers)
    assert response.status_code==200 and response.json()['signed_out'] is True
    assert env.get('/api/auth/me').status_code==401


def test_staff_credentials_login_and_logout(env):
    from app.core import password_hash
    with core.db() as con:
        uid=core.new_id('STAFFUSER'); sid=core.new_id('STAFF')
        con.execute('INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                    (uid,core.new_id('STAFFSUB'),'worker@example.invalid','Worker tester','staff',core.now(),core.now()))
        con.execute('INSERT INTO staff_accounts(id,email,user_id,role,status,created_via,is_synthetic,approved_at,created_at,updated_at) VALUES(?,?,?,?,?,?,0,?,?,?)',
                    (sid,'worker@example.invalid',uid,'health_worker','approved','bootstrap',core.now(),core.now(),core.now()))
        con.execute('INSERT INTO staff_password_credentials(email,password_hash,updated_at) VALUES(?,?,?)',
                    ('worker@example.invalid',password_hash('Correct-Staff-Password-2026'),core.now()))
    response=env.post('/api/auth/staff/login',json={'email':'worker@example.invalid','password':'Correct-Staff-Password-2026'})
    assert response.status_code==200
    assert env.get('/api/auth/me').json()['role']=='worker'
    token=env.cookies.get('maasaathi_session')
    logout=env.post('/api/auth/logout',headers={'X-CSRF-Token':core.csrf_for(token)})
    assert logout.status_code==200
    assert env.get('/api/auth/me').status_code==401


def test_capabilities_report_local_model_unavailable(env):
    mother(env)
    response=env.get('/api/capabilities')
    assert response.status_code==200
    assert response.json()['ollama_available'] is False


def test_sarvam_transcription_is_authenticated_and_session_scoped(env,monkeypatch):
    from app import main
    env.cookies.clear()
    assert env.post('/api/stt',data={
        'session_id':'missing','language_code':'en-IN'
    },files={'file':('recording.webm',b'audio','audio/webm')}).status_code==401
    _,headers=mother(env)
    profile(env,headers)
    session=env.post('/api/sessions',headers=headers,json={'language':'en-IN'}).json()

    class FakeResponse:
        status_code=200
        def json(self):
            return {'transcript':'I feel tired today.'}

    class FakeClient:
        def __init__(self,**kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): return None
        async def post(self,url,**kwargs):
            assert url=='https://api.sarvam.ai/speech-to-text'
            assert kwargs['data']['language_code']=='en-IN'
            assert kwargs['files']['file'][2]=='audio/webm'
            return FakeResponse()

    monkeypatch.setattr(main,'httpx',type('Httpx',(),{'AsyncClient':FakeClient}))
    response=env.post('/api/stt',headers=headers,data={
        'session_id':session['session_id'],'language_code':'en-IN'
    },files={'file':('recording.webm',b'audio','audio/webm')})
    assert response.status_code==200,response.text
    stt_data=response.json()
    assert stt_data['transcript']=='I feel tired today.'
    assert stt_data['language_code']=='en-IN'
    assert isinstance(stt_data.get('stt_ms'),int)


def test_profile_consent_and_encrypted_urgent_turn(env):
    uid,headers=mother(env)
    assert profile(env,headers).status_code==200
    created=env.post('/api/sessions',headers=headers,json={'language':'en-IN'})
    assert created.status_code==200,created.text
    sid=created.json()['session_id']
    # No LLM dependency is used in the independent urgent safety path.
    result=env.post('/api/turn',headers=headers,json={'session_id':sid,'text':'I have chest pain'})
    assert result.status_code==200,result.text
    body=result.json()
    assert body['decision']=='URGENT_ESCALATION' and body['case_id']
    messages=env.get('/api/sessions/'+sid+'/messages').json()
    assert any(m['text']=='I have chest pain' for m in messages)
    with core.db() as con:
        stored=core.one(con,'SELECT text FROM messages WHERE session_id=? AND role=?',(sid,'mother'))['text']
        assert stored.startswith('enc:') and 'chest pain' not in stored
        c=core.one(con,'SELECT is_synthetic FROM cases WHERE id=?',(body['case_id'],))
        assert c['is_synthetic']==0
    revoke=env.post('/api/mothers/consents',headers=headers,json={'consent_type':'ai_support','granted':False})
    assert revoke.status_code==200
    blocked=env.post('/api/sessions',headers=headers,json={'language':'kn-IN'})
    assert blocked.status_code==403


def test_csrf_owner_isolation_and_report_quarantine(env, monkeypatch):
    monkeypatch.setenv('MAASAATHI_MALWARE_SCANNER', 'none')
    uid,h=mother(env)
    assert profile(env,h).status_code==200
    assert env.post('/api/sessions',json={'language':'en-IN'}).status_code==403
    # Real PDF bytes are encrypted; absent malware scanner is not a success.
    result=env.post('/api/reports',headers=h,data={'category':'discharge_summary'},
        files={'file':('report.pdf',b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF','application/pdf')})
    assert result.status_code==200,result.text
    report=result.json()
    assert report['isSynthetic'] is False
    assert report['status']=='QUARANTINED' and not report['downloadable']
    assert env.post('/api/reports/'+report['id']+'/process',headers=h).status_code==403  # separate AI consent
    with core.db() as con:
        path=core.STORAGE/core.one(con,'SELECT storage_key FROM reports WHERE id=?',(report['id'],))['storage_key']
    assert path.is_file() and b'%PDF-' not in path.read_bytes()
    assert env.post('/api/reports/'+report['id']+'/download-url',headers=h).status_code==409
    # A second mother's login cannot view any first mother's records.
    mother(env,'second@example.invalid')
    assert env.get('/api/reports').json()==[]
    assert env.post('/api/reports/'+report['id']+'/download-url',headers={'X-CSRF-Token':env.cookies.get('maasaathi_csrf')}).status_code==404


def test_staff_login_rate_limit_persists(env):
    from app.core import password_hash
    with core.db() as con:
        uid=core.new_id('STAFFUSER'); sid=core.new_id('STAFF')
        con.execute('INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                  (uid,core.new_id('STAFFSUB'),'staff@example.invalid','Staff tester','staff',core.now(),core.now()))
        con.execute('INSERT INTO staff_accounts(id,email,user_id,role,status,created_via,is_synthetic,approved_at,created_at,updated_at) VALUES(?,?,?,?,?,?,0,?,?,?)',
                    (sid,'staff@example.invalid',uid,'health_worker','approved','bootstrap',core.now(),core.now(),core.now()))
        con.execute('INSERT INTO staff_password_credentials(email,password_hash,updated_at) VALUES(?,?,?)',
                    ('staff@example.invalid',password_hash('Strong-Test-Password-2026'),core.now()))
    for n in range(5):
        r=env.post('/api/auth/staff/login',json={'email':'staff@example.invalid','password':'wrong'})
        assert r.status_code==401
    with core.db() as con:
        attempts=core.one(con,'SELECT failed_attempts,locked_until FROM staff_password_credentials WHERE email=?',('staff@example.invalid',))
    assert attempts['failed_attempts']==5 and attempts['locked_until']
    assert env.post('/api/auth/staff/login',json={'email':'staff@example.invalid','password':'Strong-Test-Password-2026'}).status_code==429


def test_comfort_consent_lifecycle_and_non_repetition(env, monkeypatch):
    uid, headers = mother(env)
    profile(env, headers)

    # 1. New English session greeting
    sess_en = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    assert sess_en['greeting'] == "Hi, I'm MaaSaathi. Is this a good time to talk? Are you somewhere comfortable?"
    with core.db() as con:
        row = core.one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (sess_en['session_id'],))
        assert row['comfort_consent'] == 'pending'

    # 2. Mother declines
    decline_res = env.post('/api/turn', headers=headers, json={'session_id': sess_en['session_id'], 'text': 'Not now, I am busy.'})
    assert decline_res.status_code == 200
    assert "reschedule" in decline_res.json()['reply'].lower()
    with core.db() as con:
        row = core.one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (sess_en['session_id'],))
        assert row['comfort_consent'] == 'declined'

    # 3. New session where mother affirms
    sess2 = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    affirm_res = env.post('/api/turn', headers=headers, json={'session_id': sess2['session_id'], 'text': 'Yes, I am.'})
    assert affirm_res.status_code == 200
    assert affirm_res.json()['reply'] == "I'm glad to hear that. How are you feeling today?"
    with core.db() as con:
        row = core.one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (sess2['session_id'],))
        assert row['comfort_consent'] == 'granted'

    # 4. Turn 2 in the same session does not repeat consent question
    from app import main
    async def fake_ollama(*args, **kwargs):
        return "Oh, that sounds exhausting. Have you been able to rest at all today?"
    monkeypatch.setattr(main, 'ollama_chat', fake_ollama)

    turn2 = env.post('/api/turn', headers=headers, json={'session_id': sess2['session_id'], 'text': 'I could not sleep yesterday.'})
    assert turn2.status_code == 200
    assert "comfortable" not in turn2.json()['reply'].lower()
    assert "good time to talk" not in turn2.json()['reply'].lower()
    assert turn2.json()['reply'] == "Oh, that sounds exhausting. Have you been able to rest at all today?"


def test_emergency_interruption_bypasses_consent_on_new_session(env):
    uid, headers = mother(env)
    profile(env, headers)
    sess = env.post('/api/sessions', headers=headers, json={'language': 'en-IN'}).json()
    with core.db() as con:
        row = core.one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (sess['session_id'],))
        assert row['comfort_consent'] == 'pending'

    # Send emergency without ever giving comfort consent
    res = env.post('/api/turn', headers=headers, json={'session_id': sess['session_id'], 'text': 'I have heavy bleeding and severe headache'})
    assert res.status_code == 200
    body = res.json()
    assert body['decision'] == 'URGENT_ESCALATION'
    assert 'call 112' in body['reply'] or 'immediate medical help' in body['reply']
    assert body['case_id'] is not None


def test_kannada_comfort_consent_and_decline(env):
    uid, headers = mother(env)
    profile(env, headers)
    sess_kn = env.post('/api/sessions', headers=headers, json={'language': 'kn-IN'}).json()
    assert sess_kn['greeting'] == 'ನಮಸ್ಕಾರ, ನಾನು ಮಾಸಾಥಿ. ಮಾತನಾಡಲು ಇದು ಸರಿಯಾದ ಸಮಯವೇ? ನೀವು ಆರಾಮದಾಯಕವಾದ ಸ್ಥಳದಲ್ಲಿದ್ದೀರಾ?'

    # Mother declines in Kannada
    res = env.post('/api/turn', headers=headers, json={'session_id': sess_kn['session_id'], 'text': 'ಈಗ ಬೇಡ, ಆಮೇಲೆ'})
    assert res.status_code == 200
    assert 'ಮರುನಿಗದಿಪಡಿಸಬೇಕೆ' in res.json()['reply']
    with core.db() as con:
        row = core.one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (sess_kn['session_id'],))
        assert row['comfort_consent'] == 'declined'


def test_voice_helper_logic_and_coding_guard():
    from app.voice import is_comfort_declined, is_simple_affirmation
    assert is_comfort_declined("No, I'm busy right now") is True
    assert is_comfort_declined("not a good time") is True
    assert is_comfort_declined("ಬೇಡ, ನಂತರ") is True
    assert is_comfort_declined("I couldn't sleep") is False

    assert is_simple_affirmation("yes") is True
    assert is_simple_affirmation("Sure.") is True
    assert is_simple_affirmation("ಹೌದು") is True
    assert is_simple_affirmation("Yes, but my back hurts") is False


def test_mother_signup_login_and_remember_me(env):
    env.cookies.clear()
    # 1. Sign up with remember_me=False -> session cookie (no Max-Age)
    r_signup = env.post('/api/auth/mother/signup', json={
        'name': 'Priya', 'email': 'priya@example.com', 'password': 'Password123!', 'remember_me': False
    })
    assert r_signup.status_code == 200, r_signup.text
    assert r_signup.json() == {'signed_in': True, 'needs_profile': True}
    set_cookie_header = '; '.join(r_signup.headers.get_list('set-cookie'))
    assert 'max-age=' not in set_cookie_header.lower()
    assert env.get('/api/auth/me').status_code == 200

    # 2. Duplicate signup rejected
    r_dup = env.post('/api/auth/mother/signup', json={
        'name': 'Priya', 'email': 'priya@example.com', 'password': 'Password123!', 'remember_me': False
    })
    assert r_dup.status_code == 409

    # 3. Wrong password rejected
    env.cookies.clear()
    assert env.post('/api/auth/mother/login', json={
        'email': 'priya@example.com', 'password': 'WrongPassword1', 'remember_me': False
    }).status_code == 401

    # 4. Login with remember_me=True -> 30-day Max-Age cookie (2592000s)
    r_login = env.post('/api/auth/mother/login', json={
        'email': 'priya@example.com', 'password': 'Password123!', 'remember_me': True
    })
    assert r_login.status_code == 200, r_login.text
    set_cookie_remember = '; '.join(r_login.headers.get_list('set-cookie'))
    assert 'max-age=2592000' in set_cookie_remember.lower()
    assert env.get('/api/auth/me').json()['email'] == 'priya@example.com'
