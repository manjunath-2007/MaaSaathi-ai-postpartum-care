"""MaaSaathi real-service API matching the supplied React frontend's wire contracts.

No mock data, no synthetic records and no provider success substituted for an error.
"""
from __future__ import annotations
import asyncio
import base64
import hashlib
import io
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request, HTTPException, WebSocket, WebSocketDisconnect, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from .core import (actor, db, one, rows, audit, now, date_after, new_id, check_db, seal_text,
    unseal_text, has_consent, require_consent, blocked_for_deletion, permissions, role_name,
    session_payload, csrf_for, digest, clear_cookies, seal, unseal,
    ensure_mother_profile_demographics, ensure_session_comfort_consent, ensure_unified_identity_schema,
    ensure_followup_and_trusted_contact_schema, ensure_telephony_schema, ensure_mother_auth_schema,
    ensure_emotional_concerns_schema, ensure_prompt12_schema, ensure_prompt16_schema, normalize_indian_mobile)
from .auth import router as auth_router
from .voice import (ollama_chat, ollama_chat_stream, split_conversational_sentences, safety, urgent_reply, human_reply,
    is_comfort_declined, is_comfort_affirmed, is_simple_affirmation, comfort_declined_reply,
    comfort_affirmation_reply, resume_pre_consent_reply, comfort_recheck_reply, consent_reminder_reply,
    hypothetical_safety_reply, is_closure_request, closure_reply,
    is_schedule_request, is_schedule_decline, is_schedule_reschedule_or_postpone, extract_time_intent, extract_session_clinical_concerns,
    is_off_topic_query, off_topic_reply, sync_session_emotional_concerns, get_proactive_emotional_followup,
    is_husband_communication_request, is_husband_suggestion_declined)
from .telephony import (check_telephony_status, validate_pre_dial_compliance, dial_outbound_call,
    generate_ivr_welcome_twiml, generate_ivr_comfort_consent_twiml, handle_call_status_update, is_pstn_enabled)
from .scheduler import start_scheduler, stop_scheduler, check_and_execute_due_checkins

app=FastAPI(title='MaaSaathi Real Backend',version='1.0.0',docs_url=None,redoc_url=None)
allowed=[os.getenv('FRONTEND_BASE_URL','http://127.0.0.1:3000').rstrip('/')]
allowed += [s.strip().rstrip('/') for s in os.getenv('MAASAATHI_ALLOWED_ORIGINS','').split(',') if s.strip()]
app.add_middleware(CORSMiddleware,allow_origins=allowed,allow_credentials=True,
    allow_headers=['Content-Type','X-CSRF-Token','Idempotency-Key','If-Match'],allow_methods=['GET','POST','PUT','PATCH','DELETE'])
app.include_router(auth_router)

@app.on_event('startup')
def startup():
    check_db()
    ensure_mother_profile_demographics()
    ensure_session_comfort_consent()
    ensure_unified_identity_schema()
    ensure_followup_and_trusted_contact_schema()
    ensure_telephony_schema()
    ensure_mother_auth_schema()
    ensure_emotional_concerns_schema()
    ensure_prompt12_schema()
    ensure_prompt16_schema()
    if os.getenv('MAASAATHI_RUN_SCHEDULER') == '1':
        start_scheduler()
    from .core import STORAGE
    STORAGE.mkdir(parents=True,exist_ok=True)

@app.on_event('shutdown')
def shutdown():
    stop_scheduler()

@app.middleware('http')
async def csrf_check(request: Request,call_next):
    # Session-bound double submit + allowed Origin; /login and OAuth initiation do not have sessions.
    if request.method in ('POST','PATCH','PUT','DELETE'):
        origin=request.headers.get('origin')
        req_host=(request.headers.get('x-forwarded-host') or request.headers.get('host') or '').split(',')[0].strip().lower()
        same_origin_tunnel = (
            os.getenv('MAASAATHI_ENV', 'development') != 'production'
            and origin is not None
            and req_host.endswith('.trycloudflare.com')
            and origin.rstrip('/').lower() == f'https://{req_host}'
        )
        if origin and origin.rstrip('/') not in allowed and not same_origin_tunnel:
            return Response(status_code=403,content='Forbidden origin')
        if request.url.path not in ('/api/auth/staff/login','/api/auth/mother/login','/api/auth/mother/signup') and not request.url.path.startswith('/api/telephony/webhook') and not request.url.path.startswith('/api/telephony/twiml'):
            raw=request.cookies.get('maasaathi_session','')
            if raw and (request.cookies.get('maasaathi_csrf')!=csrf_for(raw)
                        or request.headers.get('x-csrf-token')!=csrf_for(raw)):
                return Response(status_code=403,content='CSRF validation failed')
    resp=await call_next(request)
    resp.headers['Cache-Control']='no-store'
    resp.headers['X-Content-Type-Options']='nosniff'
    resp.headers['Referrer-Policy']='no-referrer'
    return resp

@app.get('/api/health')
async def health():
    model=os.getenv('OLLAMA_MODEL','').strip()
    url=os.getenv('OLLAMA_BASE_URL','http://127.0.0.1:11434').rstrip('/')
    live_verified=False
    if model and url.startswith(('http://127.0.0.1:','http://localhost:')):
        try:
            async with httpx.AsyncClient(timeout=2,trust_env=False) as client:
                response=await client.get(url+'/api/tags')
                live_verified=response.status_code==200 and any(
                    isinstance(item,dict) and item.get('name')==model
                    for item in response.json().get('models',[])
                )
        except Exception:
            live_verified=False
    return {'status':'ok','demo_only':False,'data_mode':'real',
        'llm_configured':bool(model),
        'llm_live_verified':live_verified,'browser_speech_support':'browser-dependent'}

@app.get('/api/capabilities')
async def capabilities(request: Request):
    user=actor(request)
    url=os.getenv('OLLAMA_BASE_URL','http://127.0.0.1:11434').rstrip('/')
    model=os.getenv('OLLAMA_MODEL','qwen2.5:7b-instruct')
    local_ready=False
    try:
        if url.startswith(('http://127.0.0.1:','http://localhost:')):
            async with httpx.AsyncClient(timeout=2,trust_env=False) as c:
                reply=await c.get(url+'/api/tags')
                local_ready=reply.status_code==200 and any(
                    isinstance(item,dict) and item.get('name')==model
                    for item in reply.json().get('models',[]))
    except Exception: pass
    return {'data_mode':'real','ollama_model':model,'ollama_available':local_ready,
            'sarvam_configured':bool(os.getenv('KANNADA_TTS_API_KEY','')),
            'report_encryption_configured':bool(os.getenv('MAASAATHI_REPORT_ENCRYPTION_KEY',''))}

class ProfileInput(BaseModel):
    name:str = Field(min_length=1,max_length=120)
    age:int = Field(ge=10,le=120)
    preferred_language:str
    delivery_date:str
    contact_method:str
    phone:str=''
    alt_phone:str=''
    contact_ownership:str='personal'
    preferred_contact_time:str='morning'
    locality:str=''
    followup_consent:bool|None=None
    ai_consent:bool=False
    report_consent:bool=False
    professional_consent:bool=False
    not_safe_to_talk_now:bool=False

CONSENT_TYPES=('ai_support','report_storage','report_ai_processing','human_report_review',
 'voice_call','outbound_call','call_recording','call_transcript_storage',
 'sms_notification','whatsapp_notification','email_notification','data_storage_retention',
 'trusted_person_contact')
CONSENT_VERSION='2026-11-21'


def profile_payload(con,user_id):
    r=one(con,'SELECT * FROM mother_profiles WHERE user_id=?',(user_id,))
    if not r:raise HTTPException(404,'Profile not created')
    rd = dict(r)
    phone = ''
    if rd.get('phone_sealed'):
        try: phone = unseal_text(rd['phone_sealed'], associated='mother-phone:'+user_id)
        except Exception: phone = ''
    alt_phone = ''
    if rd.get('alt_phone_sealed'):
        try: alt_phone = unseal_text(rd['alt_phone_sealed'], associated='mother-alt-phone:'+user_id)
        except Exception: alt_phone = ''
    return {'id':rd['user_id'],'name':rd['full_name'],'age':rd['age'],
      'preferredLanguage':rd['preferred_language'],'deliveryDate':rd['delivery_date'],
      'contactMethod':rd['contact_method'],
      'phone':phone,'altPhone':alt_phone,
      'contactOwnership':rd.get('contact_ownership') or 'personal',
      'preferredContactTime':rd.get('preferred_contact_time') or 'morning',
      'phoneVerificationStatus':rd.get('phone_verification_status') or ('user_provided' if phone else 'unverified'),
      'locality':rd.get('locality') or '',
      'consent':{
        'storeReports':has_consent(con,user_id,'report_storage'),
        'aiContact':has_consent(con,user_id,'ai_support'),
        'professionalSharing':has_consent(con,user_id,'human_report_review'),
        'followupContact':has_consent(con,user_id,'voice_call')},'demo_only':False}

@app.get('/api/mothers/profile')
def get_profile(request: Request):
    u=actor(request,mother=True)
    with db() as con: return profile_payload(con,u['user_id'])

@app.post('/api/mothers/profile')
def save_profile(payload:ProfileInput,request:Request):
    u=actor(request,mother=True)
    name=payload.name.strip()
    if not name:raise HTTPException(422,'Enter your name')
    if payload.preferred_language not in ('kn','en') or payload.contact_method not in ('personal_phone','shared_phone','contact_person','none'):
        raise HTTPException(422,'Invalid language or contact method')
    if payload.contact_ownership not in ('personal','shared_family','trusted_person','none'):
        raise HTTPException(422,'Invalid contact ownership')
    if payload.preferred_contact_time not in ('morning','afternoon','evening','anytime'):
        raise HTTPException(422,'Invalid preferred contact time')
    try:
        norm_phone = normalize_indian_mobile(payload.phone)
        norm_alt = normalize_indian_mobile(payload.alt_phone)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    try:
        date=datetime.strptime(payload.delivery_date,'%Y-%m-%d').date()
        if date>datetime.now(timezone.utc).date(): raise ValueError()
    except ValueError:raise HTTPException(422,'Choose a valid delivery date')
    verif_status = 'user_provided' if norm_phone else 'unverified'
    sealed_phone = seal_text(norm_phone, associated='mother-phone:'+u['user_id']) if norm_phone else ''
    sealed_alt = seal_text(norm_alt, associated='mother-alt-phone:'+u['user_id']) if norm_alt else ''
    with db() as con:
        blocked_for_deletion(con,u['user_id'])
        con.execute('''INSERT INTO mother_profiles(user_id,full_name,age,preferred_language,delivery_date,contact_method,not_safe_to_talk_now,
            phone_sealed,alt_phone_sealed,contact_ownership,preferred_contact_time,phone_verification_status,locality,is_synthetic,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?) ON CONFLICT(user_id) DO UPDATE SET full_name=excluded.full_name,age=excluded.age,
           preferred_language=excluded.preferred_language,delivery_date=excluded.delivery_date,
           contact_method=excluded.contact_method,not_safe_to_talk_now=excluded.not_safe_to_talk_now,
           phone_sealed=excluded.phone_sealed,alt_phone_sealed=excluded.alt_phone_sealed,
           contact_ownership=excluded.contact_ownership,preferred_contact_time=excluded.preferred_contact_time,
           phone_verification_status=excluded.phone_verification_status,locality=excluded.locality,updated_at=excluded.updated_at''',
           (u['user_id'],name,payload.age,payload.preferred_language,payload.delivery_date,payload.contact_method,int(payload.not_safe_to_talk_now),
            sealed_phone,sealed_alt,payload.contact_ownership,payload.preferred_contact_time,verif_status,payload.locality.strip()[:120],now(),now()))
        pat = one(con, 'SELECT id FROM patients WHERE claimed_user_id=? AND is_synthetic=0', (u['user_id'],))
        if pat:
            p_phone = seal_text(norm_phone, associated='patient-phone:'+pat['id']) if norm_phone else ''
            p_alt = seal_text(norm_alt, associated='patient-alt-phone:'+pat['id']) if norm_alt else ''
            con.execute('''UPDATE patients SET full_name=?, age=?, preferred_language=?, contact_method=?, contact_phone_sealed=?,
                alt_phone_sealed=?, contact_ownership=?, preferred_contact_time=?, phone_verification_status=?, locality=?, updated_at=? WHERE id=?''',
                (name, payload.age, payload.preferred_language, payload.contact_method, p_phone, p_alt,
                 payload.contact_ownership, payload.preferred_contact_time, verif_status, payload.locality.strip()[:120], now(), pat['id']))
        else:
            from .reports import resolve_patient_for_user
            pat = resolve_patient_for_user(con, u['user_id'])
            if pat:
                p_phone = seal_text(norm_phone, associated='patient-phone:'+pat['id']) if norm_phone else ''
                p_alt = seal_text(norm_alt, associated='patient-alt-phone:'+pat['id']) if norm_alt else ''
                con.execute('''UPDATE patients SET full_name=?, age=?, preferred_language=?, contact_method=?, contact_phone_sealed=?,
                    alt_phone_sealed=?, contact_ownership=?, preferred_contact_time=?, phone_verification_status=?, locality=?, updated_at=? WHERE id=?''',
                    (name, payload.age, payload.preferred_language, payload.contact_method, p_phone, p_alt,
                     payload.contact_ownership, payload.preferred_contact_time, verif_status, payload.locality.strip()[:120], now(), pat['id']))
        for typ,val in [('ai_support',payload.ai_consent),('report_storage',payload.report_consent),('human_report_review',payload.professional_consent)]:
            if not one(con,'SELECT 1 FROM consent_events WHERE mother_user_id=? AND consent_type=?',(u['user_id'],typ)):
                con.execute('INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?,?,?,?,?,?)',
                  (u['user_id'],typ,int(val),CONSENT_VERSION,'mother_app',now()))
        if payload.followup_consent is not None:
            con.execute('INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?,?,?,?,?,?)',
              (u['user_id'],'voice_call',int(payload.followup_consent),CONSENT_VERSION,'mother_app',now()))
        audit(con,u,'mother.profile.save','mother',u['user_id'])
        return profile_payload(con,u['user_id'])


class SelectWorkerInput(BaseModel):
    staff_account_id: str


@app.get('/api/mothers/assigned-worker')
def get_mother_assigned_worker(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        pat = one(con, 'SELECT id FROM patients WHERE claimed_user_id=? AND is_synthetic=0', (u['user_id'],))
        if not pat:
            return {'assigned': None}
        row = one(con, '''SELECT pwa.id AS assignment_id, pwa.created_at AS assigned_at,
                s.id, s.email, s.role, s.full_name, s.locality, s.availability_status, s.work_phone_sealed, u.display_name
            FROM patient_worker_assignments pwa
            JOIN staff_accounts s ON s.id = pwa.staff_account_id
            JOIN auth_users u ON u.id = s.user_id
            WHERE pwa.patient_id=? AND pwa.ended_at IS NULL AND s.status='approved' AND s.is_synthetic=0''', (pat['id'],))
        if not row:
            return {'assigned': None}
        rd = dict(row)
        phone = ''
        if rd.get('work_phone_sealed') and rd.get('availability_status') != 'unavailable':
            try: phone = unseal_text(rd['work_phone_sealed'], associated='staff-phone:' + rd['id'])
            except Exception: phone = ''
        return {'assigned': {
            'id': rd['id'],
            'name': (rd.get('full_name') or rd.get('display_name') or rd['email']).strip(),
            'role': rd['role'],
            'locality': rd.get('locality') or '',
            'availability_status': rd.get('availability_status') or 'available',
            'work_phone': phone or None,
            'assigned_at': rd['assigned_at'],
        }}


@app.post('/api/mothers/select-worker')
def mother_select_worker(body: SelectWorkerInput, request: Request):
    u = actor(request, mother=True)
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        if not pat:
            raise HTTPException(404, 'Mother patient record not found; save your profile first')
        staff = one(con, '''SELECT id, role, status, locality, availability_status, max_active_patients, is_synthetic
            FROM staff_accounts WHERE id=? AND status='approved' AND is_synthetic=0''', (body.staff_account_id,))
        if not staff or staff['role'] not in ('health_worker', 'care_coordinator', 'clinician'):
            raise HTTPException(404, 'Eligible active staff member not found')
        if (staff['availability_status'] if 'availability_status' in staff.keys() else 'available') == 'unavailable':
            raise HTTPException(422, 'Selected staff member is currently unavailable')
        max_cap = staff['max_active_patients'] if 'max_active_patients' in staff.keys() and staff['max_active_patients'] else 30
        active_cnt = one(con, 'SELECT COUNT(*) AS cnt FROM patient_worker_assignments WHERE staff_account_id=? AND ended_at IS NULL', (body.staff_account_id,))['cnt']
        if active_cnt >= max_cap:
            raise HTTPException(409, 'Selected worker has reached active caseload capacity')
        m_loc = (pat.get('locality') or '').strip().lower()
        w_loc = (staff['locality'] if 'locality' in staff.keys() and staff['locality'] else '').strip().lower()
        if not m_loc and staff['role'] == 'health_worker' and w_loc:
            raise HTTPException(422, 'Set your locality in your profile before selecting a locality-based ASHA worker')
        if m_loc and (not w_loc or (m_loc not in w_loc and w_loc not in m_loc)):
            raise HTTPException(422, 'Selected worker does not serve your locality')
        existing = one(con, 'SELECT id, staff_account_id FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL', (pat['id'],))
        if existing and existing['staff_account_id'] == body.staff_account_id:
            return {'status': 'already_assigned', 'patient_id': pat['id'], 'staff_account_id': body.staff_account_id}
        con.execute('UPDATE patient_worker_assignments SET ended_at=?, revocation_reason="mother_reselected" WHERE patient_id=? AND ended_at IS NULL',
                    (now(), pat['id']))
        con.execute('INSERT INTO patient_worker_assignments(id, patient_id, staff_account_id, assigned_by, created_at) VALUES(?,?,?,?,?)',
                    (new_id('PWA'), pat['id'], body.staff_account_id, u['user_id'], now()))
        audit(con, u, 'mother.worker.selected', 'patient', pat['id'], detail=f'staff={body.staff_account_id}')
        return {'status': 'assigned', 'patient_id': pat['id'], 'staff_account_id': body.staff_account_id}

@app.get('/api/mothers/consents')
def consents(request:Request):
    u=actor(request,mother=True)
    with db() as con:
        items=rows(con,'SELECT consent_type,granted,consent_version,source,created_at FROM consent_events WHERE mother_user_id=? ORDER BY id',(u['user_id'],))
    latest={}
    for item in items: latest[item['consent_type']]=dict(item)
    return {'version':CONSENT_VERSION,'current':{
        t:{'granted':bool(latest[t]['granted']) if t in latest else False,'version':latest[t]['consent_version'] if t in latest else None,
           'updated_at':latest[t]['created_at'] if t in latest else None,
           'needs_renewal': t in latest and latest[t]['consent_version']!=CONSENT_VERSION} for t in CONSENT_TYPES},
        'history':[dict(x) | {'granted':bool(x['granted'])} for x in reversed(items)]}

class ConsentChange(BaseModel):
    consent_type:str
    granted:bool

@app.post('/api/mothers/consents')
def change_consent(body:ConsentChange,request:Request):
    u=actor(request,mother=True)
    if body.consent_type not in CONSENT_TYPES: raise HTTPException(422,'Unknown consent type')
    with db() as con:
        blocked_for_deletion(con,u['user_id'])
        previous=has_consent(con,u['user_id'],body.consent_type)
        con.execute('INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?,?,?,?,?,?)',
           (u['user_id'],body.consent_type,int(body.granted),CONSENT_VERSION,'mother_app',now()))
        if not body.granted and body.consent_type=='human_report_review':
            con.execute('UPDATE report_shares SET revoked_at=?,revoked_by=? WHERE report_id IN (SELECT id FROM reports WHERE mother_user_id=?) AND revoked_at IS NULL',
                (now(),u['user_id'],u['user_id']))
            con.execute("UPDATE reports SET sharing_state='PRIVATE' WHERE mother_user_id=?",(u['user_id'],))
        if not body.granted and body.consent_type=='trusted_person_contact':
            con.execute("UPDATE scheduled_checkins SET status='DECLINED', notes='Cancelled due to trusted person consent revocation', updated_at=? WHERE mother_user_id=? AND channel='trusted_person' AND status='SCHEDULED'",
                (now(),u['user_id']))
        if not body.granted and body.consent_type in ('voice_call', 'outbound_call'):
            con.execute("UPDATE scheduled_checkins SET status='DECLINED', notes='Cancelled due to follow-up contact consent withdrawal', updated_at=? WHERE mother_user_id=? AND status='SCHEDULED'",
                (now(),u['user_id']))
        audit(con,u,'consent.changed','consent',body.consent_type)
    return {'changed':previous!=body.granted}

@app.get('/api/recovery/timeline')
def timeline(request:Request):
    u=actor(request,mother=True)
    with db() as con:
        # Resolve authoritative patient record for this mother
        from .reports import resolve_patient_for_user
        from .timeline import build_patient_timeline
        pat = resolve_patient_for_user(con, u['user_id'])
        if not pat:
            return []
        return build_patient_timeline(con, pat['id'])


class Checkin(BaseModel):
    scheduled_for: str
    language: str
    channel: str = 'personal_phone'
    trusted_person_name: str | None = None
    trusted_person_phone: str | None = None
    notes: str = ''

class CheckinStatusUpdate(BaseModel):
    status: str
    rescheduled_for: str | None = None
    notes: str = ''

VALID_CHANNELS = ('personal_phone', 'shared_phone', 'trusted_person', 'worker_visit', 'browser_checkin')
VALID_CHECKIN_STATUSES = ('SCHEDULED', 'ATTEMPTED', 'DELIVERED', 'DECLINED', 'MISSED', 'RESCHEDULED', 'COMPLETED', 'SUPERSEDED')

@app.get('/api/calls/schedule')
def checkins(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        records = rows(con, 'SELECT * FROM scheduled_checkins WHERE mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?) ORDER BY scheduled_for DESC',
                       (u['user_id'], pat['id'] if pat else ''))
    return [{
        'id': r['id'],
        'scheduledFor': r['scheduled_for'],
        'language': r['language'],
        'status': r['status'],
        'channel': r.get('channel') or 'personal_phone',
        'trustedPersonName': r.get('trusted_person_name'),
        'missedCount': r.get('missed_count') or 0,
        'notes': r.get('notes') or '',
        'patientId': r.get('patient_id'),
        'episodeId': r.get('episode_id'),
        'demo_only': False
    } for r in records]


class SixMonthScheduleBody(BaseModel):
    language: str = 'en'
    preferred_hour: int = Field(default=10, ge=8, le=20)
    frequency: str = 'standard'
    timezone_name: str = 'Asia/Kolkata'
    replace_existing: bool = True


class CompleteBrowserCallBody(BaseModel):
    session_id: str | None = None
    notes: str = ''


class BrowserCallStateBody(BaseModel):
    state: str
    session_id: str | None = None


def _six_month_offsets(frequency: str) -> list[int]:
    if frequency == 'daily':
        return [d for d in range(1, 181, 1)]
    if frequency == 'every_2_days':
        return [d for d in range(2, 181, 2)]
    if frequency == 'every_3_days':
        return [d for d in range(3, 181, 3)]
    if frequency == 'weekly':
        return [d for d in range(7, 181, 7)]
    if frequency == 'biweekly':
        return [d for d in range(14, 181, 14)]
    if frequency == 'monthly':
        return [30, 60, 90, 120, 150, 180]
    if frequency == 'standard':
        return [7, 14, 30, 60, 90, 120, 150, 180]
    raise HTTPException(422, 'Frequency must be standard, daily, every_2_days, every_3_days, weekly, biweekly, or monthly')


@app.post('/api/calls/schedule-six-months')
def schedule_six_months(body: SixMonthScheduleBody, request: Request):
    from zoneinfo import ZoneInfo
    u = actor(request, mother=True)
    if body.language not in ('en', 'kn'):
        raise HTTPException(422, 'Invalid language')
    try:
        tz = ZoneInfo(body.timezone_name)
    except Exception:
        if body.timezone_name in ('Asia/Kolkata', 'Asia/Calcutta'):
            tz = timezone(timedelta(hours=5, minutes=30))
        else:
            raise HTTPException(422, 'Invalid timezone')
    offsets_days = _six_month_offsets(body.frequency)
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        require_consent(con, u['user_id'], 'ai_support')
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        existing = rows(con, '''SELECT id, scheduled_for, channel, notes FROM scheduled_checkins
            WHERE (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?)) AND status='SCHEDULED' AND notes LIKE '6-month%'
            ORDER BY scheduled_for ASC''', (u['user_id'], pat['id'] if pat else ''))
        if existing and not body.replace_existing:
            return {'scheduled': [{'id': r['id'], 'scheduledFor': r['scheduled_for'], 'channel': r['channel']} for r in existing], 'channel': 'browser_checkin', 'deduplicated': True}
        if existing and body.replace_existing:
            con.execute('''UPDATE scheduled_checkins SET status='SUPERSEDED', updated_at=?
                WHERE (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?)) AND status='SCHEDULED' AND notes LIKE '6-month%' ''',
                (now(), u['user_id'], pat['id'] if pat else ''))

        ep = one(con, "SELECT id, delivery_date FROM pregnancy_episodes WHERE patient_id=? AND status='active' ORDER BY created_at DESC LIMIT 1", (pat['id'],)) if pat else None
        prof = one(con, 'SELECT delivery_date FROM mother_profiles WHERE user_id=?', (u['user_id'],))
        now_utc = datetime.now(timezone.utc)
        anchor_local = now_utc.astimezone(tz)
        raw_dd = (ep['delivery_date'] if ep and ep['delivery_date'] else (prof['delivery_date'] if prof and prof['delivery_date'] else None))
        if raw_dd:
            try:
                anchor_local = datetime.fromisoformat(raw_dd).replace(tzinfo=tz)
            except Exception:
                anchor_local = now_utc.astimezone(tz)
        created = []
        for idx, d in enumerate(offsets_days, start=1):
            local_dt = (anchor_local + timedelta(days=d)).replace(hour=body.preferred_hour, minute=0, second=0, microsecond=0)
            target_utc = local_dt.astimezone(timezone.utc)
            if target_utc <= now_utc:
                # Late registration: skip past milestones relative to delivery_date
                continue
            chk_id = new_id('CHECKIN')
            con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, missed_count, notes, updated_at)
                VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, 'browser_checkin', 0, ?, ?)''',
                (chk_id, u['user_id'], target_utc.isoformat(), body.language, now(), pat['id'] if pat else None, ep['id'] if ep else None,
                 f'6-month {body.frequency} browser outreach milestone #{idx} (Day {d})', now()))
            created.append({'id': chk_id, 'scheduledFor': target_utc.isoformat(), 'channel': 'browser_checkin', 'milestoneDay': d})
        if not created:
            # All delivery-anchored milestones were >180 days ago: schedule 6 monthly check-ins starting +7d
            for idx, d in enumerate([7, 30, 60, 90, 120, 150, 180], start=1):
                local_dt = (now_utc.astimezone(tz) + timedelta(days=d)).replace(hour=body.preferred_hour, minute=0, second=0, microsecond=0)
                target_utc = local_dt.astimezone(timezone.utc)
                chk_id = new_id('CHECKIN')
                con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, missed_count, notes, updated_at)
                    VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, 'browser_checkin', 0, ?, ?)''',
                    (chk_id, u['user_id'], target_utc.isoformat(), body.language, now(), pat['id'] if pat else None, ep['id'] if ep else None,
                     f'6-month {body.frequency} browser outreach milestone #{idx} (Day {d})', now()))
                created.append({'id': chk_id, 'scheduledFor': target_utc.isoformat(), 'channel': 'browser_checkin', 'milestoneDay': d})
        audit(con, u, 'checkin.schedule_six_months', 'checkin', pat['id'] if pat else u['user_id'], detail=f'freq={body.frequency},count={len(created)}')
        return {'scheduled': created, 'channel': 'browser_checkin', 'frequency': body.frequency, 'timezone': body.timezone_name}


@app.get('/api/browser-calls/due')
def mother_due_browser_calls(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        now_iso = datetime.now(timezone.utc).isoformat()
        items = rows(con, '''SELECT id, scheduled_for, language, status, channel, notes
            FROM scheduled_checkins
            WHERE (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?)) AND status='SCHEDULED'
            ORDER BY scheduled_for ASC LIMIT 30''', (u['user_id'], pat['id'] if pat else ''))
        return [{
            'id': r['id'],
            'scheduledFor': r['scheduled_for'],
            'language': r['language'],
            'status': r['status'],
            'channel': r['channel'] or 'browser_checkin',
            'notes': r['notes'] or '',
            'isDue': r['scheduled_for'] <= now_iso,
            'isOverdue': r['scheduled_for'] < now_iso,
        } for r in items]


@app.post('/api/browser-calls/{checkin_id}/state')
def update_browser_call_state(checkin_id: str, body: BrowserCallStateBody, request: Request):
    u = actor(request, mother=True)
    valid_states = {'invitation_accepted', 'consent_confirmed', 'conversation_started', 'interrupted'}
    if body.state not in valid_states:
        raise HTTPException(422, f'Invalid state; must be one of {sorted(valid_states)}')
    with db() as con:
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        chk = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
        if not chk or (chk['mother_user_id'] != u['user_id'] and chk['patient_id'] != (pat['id'] if pat else None)):
            raise HTTPException(404, 'Scheduled check-in not found')
        if chk['status'] != 'SCHEDULED':
            raise HTTPException(409, f"Check-in is already {chk['status']}")
        con.execute('UPDATE scheduled_checkins SET outcome=?, updated_at=? WHERE id=?', (body.state, now(), checkin_id))
        audit(con, u, f'browser_call.{body.state}', 'checkin', checkin_id, detail=f'session_id={body.session_id or ""}')
        return {'id': checkin_id, 'status': 'SCHEDULED', 'outcome': body.state}


@app.post('/api/browser-calls/{checkin_id}/complete')
def complete_mother_browser_call(checkin_id: str, body: CompleteBrowserCallBody, request: Request):
    u = actor(request, mother=True)
    with db() as con:
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        chk = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
        if not chk or (chk['mother_user_id'] != u['user_id'] and chk['patient_id'] != (pat['id'] if pat else None)):
            raise HTTPException(404, 'Scheduled check-in not found')
        if chk['status'] != 'SCHEDULED':
            raise HTTPException(409, f"Check-in is already {chk['status']}")
        has_meaningful_session = False
        mother_cnt = 0
        if body.session_id:
            sess = one(con, 'SELECT id, comfort_consent FROM sessions WHERE id=? AND owner_id=?', (body.session_id, u['user_id']))
            if sess:
                mother_cnt = one(con, "SELECT COUNT(*) AS cnt FROM messages WHERE session_id=? AND role='mother'", (body.session_id,))['cnt']
                assistant_cnt = one(con, "SELECT COUNT(*) AS cnt FROM messages WHERE session_id=? AND role='assistant'", (body.session_id,))['cnt']
                # Require meaningful participation (>= 2 mother turns + >= 2 assistant turns + consent granted)
                has_meaningful_session = (sess['comfort_consent'] == 'granted' and mother_cnt >= 2 and assistant_cnt >= 2)
                if not has_meaningful_session and len(body.notes.strip()) < 5:
                    con.execute("UPDATE scheduled_checkins SET outcome='interrupted', updated_at=? WHERE id=?", (now(), checkin_id))
                    audit(con, u, 'browser_call.interrupted', 'checkin', checkin_id, detail=f'mother_turns={mother_cnt}')
                    return {'id': checkin_id, 'status': 'SCHEDULED', 'outcome': 'interrupted', 'session_id': body.session_id}
        if not has_meaningful_session and len(body.notes.strip()) < 5:
            raise HTTPException(422, 'Provide a meaningful conversation session (at least 2 mother turns after consent) or a documented outcome note')
        outcome = 'meaningful_participation' if has_meaningful_session else 'completed'
        note = body.notes.strip()[:200] or f'Completed via browser voice session {body.session_id}'
        con.execute("UPDATE scheduled_checkins SET status='COMPLETED', outcome=?, notes=?, updated_at=? WHERE id=?", (outcome, note, now(), checkin_id))
        audit(con, u, 'browser_call.completed', 'checkin', checkin_id, detail=f'outcome={outcome}')
        return {'id': checkin_id, 'status': 'COMPLETED', 'outcome': outcome, 'session_id': body.session_id}

@app.post('/api/calls/schedule')
def schedule_checkin(body: Checkin, request: Request):
    u = actor(request, mother=True)
    if body.language not in ('en', 'kn'):
        raise HTTPException(422, 'Invalid language')
    if body.channel not in VALID_CHANNELS:
        raise HTTPException(422, f'Invalid channel. Must be one of {VALID_CHANNELS}')
    try:
        when = datetime.fromisoformat(body.scheduled_for.replace('Z', '+00:00'))
        if when.tzinfo is None or when <= datetime.now(timezone.utc):
            raise ValueError()
    except ValueError:
        raise HTTPException(422, 'Choose a future date and time')

    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])

        channel = body.channel
        # Channel 1: trusted_person requires explicit maternal consent
        if channel == 'trusted_person':
            if not has_consent(con, u['user_id'], 'trusted_person_contact'):
                raise HTTPException(403, 'Contacting a trusted person requires explicit maternal consent in Privacy & Consent')
            if not body.trusted_person_name or not body.trusted_person_name.strip():
                raise HTTPException(422, 'Trusted person name is required for trusted_person channel')

        # Channel 2: No-phone rural mothers receive assigned worker-visit tasks rather than fabricated phone appointments
        if pat and pat.get('contact_method') in ('none', 'contact_person') and channel == 'personal_phone':
            channel = 'worker_visit'

        ep = one(con, "SELECT id FROM pregnancy_episodes WHERE patient_id=? AND status='active' LIMIT 1", (pat['id'],)) if pat else None

        # Prevent duplicate scheduling: supersede prior active check-ins
        con.execute('UPDATE scheduled_checkins SET status="SUPERSEDED", updated_at=? WHERE (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?)) AND status="SCHEDULED"',
                    (now(), u['user_id'], pat['id'] if pat else ''))

        item = new_id('CHECKIN')
        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, trusted_person_name, trusted_person_phone, missed_count, notes, updated_at)
            VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, ?, ?, ?, 0, ?, ?)''',
            (item, u['user_id'], when.isoformat(), body.language, now(), pat['id'] if pat else None, ep['id'] if ep else None, channel, body.trusted_person_name, body.trusted_person_phone, body.notes, now()))
        audit(con, u, 'checkin.scheduled', 'checkin', item)

    return {
        'id': item,
        'scheduledFor': when.isoformat(),
        'language': body.language,
        'status': 'SCHEDULED',
        'channel': channel,
        'trustedPersonName': body.trusted_person_name,
        'patientId': pat['id'] if pat else None,
        'episodeId': ep['id'] if ep else None,
        'demo_only': False
    }

@app.patch('/api/calls/schedule/{checkin_id}')
def update_checkin_status(checkin_id: str, body: CheckinStatusUpdate, request: Request):
    user = actor(request)
    if body.status not in VALID_CHECKIN_STATUSES:
        raise HTTPException(422, f'Invalid status. Must be one of {VALID_CHECKIN_STATUSES}')

    with db() as con:
        chk = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
        if not chk:
            raise HTTPException(404, 'Checkin not found')

        # Authorization check: mother herself or staff with case/patient permissions
        if user['account_type'] == 'mother':
            if chk['mother_user_id'] != user['user_id']:
                raise HTTPException(403, 'Access denied')
        else:
            perms = set(permissions(user))
            if not ({'case.update.assigned', 'case.update.any', 'case.review', 'case.read.assigned', 'case.read.all'} & perms):
                raise HTTPException(403, 'Permission denied to manage follow-up checkins')

        new_status = body.status
        missed_count = chk['missed_count'] or 0

        if new_status == 'RESCHEDULED':
            if not body.rescheduled_for:
                raise HTTPException(422, 'rescheduled_for is required when rescheduling')
            try:
                resched_dt = datetime.fromisoformat(body.rescheduled_for.replace('Z', '+00:00'))
                if resched_dt.tzinfo is None or resched_dt <= datetime.now(timezone.utc):
                    raise ValueError()
            except ValueError:
                raise HTTPException(422, 'Choose a valid future date and time for rescheduling')

            con.execute('UPDATE scheduled_checkins SET status="RESCHEDULED", updated_at=?, notes=? WHERE id=?',
                        (now(), body.notes or chk['notes'], checkin_id))
            new_item = new_id('CHECKIN')
            con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, trusted_person_name, trusted_person_phone, missed_count, notes, updated_at)
                VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, ?, ?, ?, 0, ?, ?)''',
                (new_item, chk['mother_user_id'], resched_dt.isoformat(), chk['language'], now(), chk['patient_id'], chk['episode_id'], chk['channel'], chk['trusted_person_name'], chk['trusted_person_phone'], body.notes, now()))
            audit(con, user, 'checkin.rescheduled', 'checkin', new_item)
            return {'id': new_item, 'scheduledFor': resched_dt.isoformat(), 'status': 'SCHEDULED', 'supersededId': checkin_id}

        if new_status == 'MISSED':
            missed_count += 1
            con.execute('UPDATE scheduled_checkins SET status="MISSED", missed_count=?, updated_at=?, notes=? WHERE id=?',
                        (missed_count, now(), body.notes or chk['notes'], checkin_id))
            audit(con, user, 'checkin.missed', 'checkin', checkin_id)

            # Repeated missed check-ins trigger consent-aware care coordinator review
            if missed_count >= 2:
                existing_case = one(con, "SELECT id FROM cases WHERE (mother_id=? OR mother_user_id=?) AND reason='repeated_missed_checkins' AND status NOT IN ('RESOLVED','CLOSED')",
                                    (chk['patient_id'] or '', chk['mother_user_id'] or ''))
                if not existing_case:
                    cid = new_id('CASE')
                    summary = f"Mother has missed {missed_count} scheduled follow-ups via {chk['channel']}. Please review well-being and arrange in-person/alternative check-in."
                    con.execute('''INSERT INTO cases (id, mother_id, mother_user_id, priority, reason, trigger, assigned_role, status, summary, created_at, updated_at)
                        VALUES (?, ?, ?, 'routine', 'repeated_missed_checkins', 'uncertainty', 'health_worker', 'CREATED', ?, ?, ?)''',
                        (cid, chk['patient_id'], chk['mother_user_id'], seal_text(summary, associated='case:'+cid), now(), now()))
                    if chk['patient_id']:
                        assign = one(con, "SELECT staff_account_id FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL LIMIT 1", (chk['patient_id'],))
                        if assign:
                            con.execute("UPDATE cases SET status='ASSIGNED', assigned_staff_id=? WHERE id=?", (assign['staff_account_id'], cid))
                            con.execute("INSERT INTO case_events (case_id, actor_id, event_type, old_status, new_status, note, created_at) VALUES (?, ?, 'assign', 'CREATED', 'ASSIGNED', 'Assigned to primary health worker due to repeated missed check-ins', ?)",
                                        (cid, 'system', now()))
                    audit(con, user, 'case.created_from_missed_checkins', 'case', cid)
            return {'id': checkin_id, 'status': 'MISSED', 'missedCount': missed_count}

        con.execute('UPDATE scheduled_checkins SET status=?, updated_at=?, notes=? WHERE id=?',
                    (new_status, now(), body.notes or chk['notes'], checkin_id))
        audit(con, user, f'checkin.{new_status.lower()}', 'checkin', checkin_id)
        return {'id': checkin_id, 'status': new_status, 'missedCount': missed_count}


class StartVoice(BaseModel):
    language:str='en-IN'

@app.post('/api/sessions')
def start_session(body:StartVoice,request:Request):
    u=actor(request,mother=True)
    if body.language not in ('en-IN','kn-IN'):raise HTTPException(422,'Unsupported language')
    greeting='ನಮಸ್ಕಾರ, ನಾನು ಮಾಸಾಥಿ. ಮಾತನಾಡಲು ಇದು ಸರಿಯಾದ ಸಮಯವೇ? ನೀವು ಆರಾಮದಾಯಕವಾದ ಸ್ಥಳದಲ್ಲಿದ್ದೀರಾ?' if body.language=='kn-IN' else "Hi, I'm MaaSaathi. Is this a good time to talk? Are you somewhere comfortable?"
    with db() as con:
        blocked_for_deletion(con,u['user_id'])
        require_consent(con,u['user_id'],'ai_support')
        # Clear any abandoned pre-consent concern from prior incomplete sessions
        con.execute('UPDATE sessions SET pre_consent_concern="" WHERE owner_id=? AND comfort_consent="pending"', (u['user_id'],))
        sid=new_id('VOICE')
        con.execute('INSERT INTO sessions(id,synthetic_mother_id,owner_id,language,comfort_consent,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                    (sid,u['user_id'],u['user_id'],body.language,'pending',now(),now()))
        con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',
                    (sid,'assistant',seal_text(greeting,associated='message:'+sid),now()))
    return {'session_id':sid,'mother_id':u['user_id'],'language':body.language,'greeting':greeting}

class Turn(BaseModel):
    session_id:str
    text:str=Field(min_length=1,max_length=2500)
    transcription_uncertain:bool=False

def _unseal_staff_phone(staff_row) -> str:
    if not staff_row or not (staff_row['work_phone_sealed'] or '').strip():
        return ''
    try:
        return unseal_text(staff_row['work_phone_sealed'], associated='staff-phone:' + staff_row['id'])
    except Exception:
        return ''


def _resolve_handoff_contacts(con, mother_user_id: str, patient_id: str | None) -> tuple[dict | None, dict | None]:
    """Resolves verified, consenting primary and optional secondary healthcare contacts from DB."""
    valid_roles = ('health_worker', 'care_coordinator', 'clinician')
    primary = None
    if patient_id:
        assigned = one(con, '''SELECT s.id, s.full_name, s.email, s.role, s.availability_status, s.work_phone_sealed, s.referral_consent, s.status
            FROM patient_worker_assignments a
            JOIN staff_accounts s ON s.id = a.staff_account_id
            WHERE a.patient_id=? AND a.ended_at IS NULL
            ORDER BY a.id DESC LIMIT 1''', (patient_id,))
        if assigned and assigned['status'] == 'approved' and assigned['role'] in valid_roles and assigned['availability_status'] != 'unavailable' and int(assigned['referral_consent'] or 0) == 1:
            ph = _unseal_staff_phone(assigned)
            if ph:
                primary = {
                    'staff_account_id': assigned['id'],
                    'name': assigned['full_name'] or 'Assigned Healthcare Worker',
                    'role': assigned['role'],
                    'phone': ph,
                    'availability_status': assigned['availability_status'],
                    'verified_role': True,
                    'referral_consent': True,
                }
    if not primary:
        desig = one(con, '''SELECT id, full_name, email, role, availability_status, work_phone_sealed, referral_consent, status
            FROM staff_accounts
            WHERE is_primary_designated=1 AND status='approved' AND role IN ('health_worker', 'care_coordinator', 'clinician')
              AND availability_status<>'unavailable' AND referral_consent=1 AND work_phone_sealed<>''
            ORDER BY id ASC LIMIT 1''')
        if desig:
            ph = _unseal_staff_phone(desig)
            if ph:
                primary = {
                    'staff_account_id': desig['id'],
                    'name': desig['full_name'] or 'Assigned Healthcare Worker',
                    'role': desig['role'],
                    'phone': ph,
                    'availability_status': desig['availability_status'],
                    'verified_role': True,
                    'referral_consent': True,
                }

    secondary = None
    sec = one(con, '''SELECT id, full_name, email, role, availability_status, work_phone_sealed, referral_consent, status
        FROM staff_accounts
        WHERE is_secondary_designated=1 AND status='approved' AND role IN ('clinician', 'care_coordinator', 'health_worker')
          AND availability_status<>'unavailable' AND referral_consent=1 AND work_phone_sealed<>''
        ORDER BY id ASC LIMIT 1''')
    if sec and (not primary or sec['id'] != primary['staff_account_id']):
        ph2 = _unseal_staff_phone(sec)
        if ph2:
            secondary = {
                'staff_account_id': sec['id'],
                'name': sec['full_name'] or 'Secondary Healthcare Contact',
                'role': sec['role'],
                'phone': ph2,
                'availability_status': sec['availability_status'],
                'verified_role': True,
                'referral_consent': True,
            }
    return primary, secondary


def _handoff_explanation(reason: str, decision: str, language: str) -> str:
    is_kn = language == 'kn-IN'
    if decision == 'URGENT_ESCALATION':
        return ('ತುರ್ತು ವೈದ್ಯಕೀಯ ಲಕ್ಷಣಗಳು ಕಂಡುಬಂದಿರುವುದರಿಂದ ತಕ್ಷಣದ ಮಾನವ ವೈದ್ಯಕೀಯ ಸಹಾಯವನ್ನು ಶಿಫಾರಸು ಮಾಡಲಾಗಿದೆ.'
                if is_kn else 'Immediate human medical assistance is recommended because urgent warning symptoms were reported.')
    if reason == 'emotional_distress':
        return ('ನಿಮ್ಮ ಭಾವನಾತ್ಮಕ ಕ್ಷೇಮಕ್ಕಾಗಿ ತರಬೇತಿ ಪಡೆದ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರು ಅಥವಾ ಸಮಾಲೋಚಕರೊಂದಿಗೆ ಮಾತನಾಡುವುದು ಸಹಾಯಕವಾಗಿರುತ್ತದೆ.'
                if is_kn else 'Speaking directly with a trained healthcare worker or counsellor is recommended to support your emotional wellbeing.')
    if reason == 'persistent_concern':
        return ('ಲಕ್ಷಣಗಳು ಮುಂದುವರಿಯುತ್ತಿರುವುದರಿಂದ ಅಥವಾ ಹೆಚ್ಚಾಗುತ್ತಿರುವುದರಿಂದ ನೇರ ಆರೋಗ್ಯ ವೃತ್ತಿಪರರ ಪರಿಶೀಲನೆಯನ್ನು ಶಿಫಾರಸು ಮಾಡಲಾಗಿದೆ.'
                if is_kn else 'Because your symptoms are persisting or worsening, direct review with a healthcare worker is recommended.')
    return ('ನಿಮಗೆ ವೈಯಕ್ತಿಕವಾಗಿ ಸಹಾಯ ಮಾಡಲು ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರೊಂದಿಗೆ ನೇರ ಸಂಪರ್ಕವನ್ನು ಶಿಫಾರಸು ಮಾಡಲಾಗಿದೆ.'
            if is_kn else 'Direct human support from your assigned healthcare worker is recommended to assist you personally.')


def _build_handoff_payload(con, case_id: str | None, decision: str, reason: str, priority: str, language: str, mother_user_id: str, patient_id: str | None) -> dict | None:
    if not case_id:
        return None
    primary, secondary = _resolve_handoff_contacts(con, mother_user_id, patient_id)
    return {
        'case_id': case_id,
        'reason': reason,
        'priority': priority,
        'explanation': _handoff_explanation(reason, decision, language),
        'primary_contact': primary,
        'secondary_contact': secondary,
        'tele_manas_number': '14416' if (reason in ('emotional_distress', 'human_requested') or decision == 'URGENT_ESCALATION') else None,
        'emergency_number': '112',
    }


def _resolve_voice_session(con, u: dict, session_id: str) -> tuple[dict, str, str | None]:
    """Authorize either a mother's own session or an assigned worker's assisted home-visit session."""
    sess = one(con, 'SELECT * FROM sessions WHERE id=?', (session_id,))
    if not sess:
        raise HTTPException(404, 'Conversation not found')
    sd = dict(sess)
    if u.get('account_type') == 'mother':
        if sd['owner_id'] != u['user_id'] or sd.get('assisted_by_staff_id'):
            raise HTTPException(404, 'Conversation not found')
        blocked_for_deletion(con, u['user_id'])
        require_consent(con, u['user_id'], 'ai_support')
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        return sd, u['user_id'], (pat['id'] if pat else None)
    if u.get('account_type') == 'staff' and u.get('staff_account_id') and sd.get('assisted_by_staff_id') == u['staff_account_id'] and sd.get('patient_id'):
        from .staff import _verify_worker_patient_access
        pat = _verify_worker_patient_access(con, u, sd['patient_id'])
        if pat.get('consent_basis') == 'withdrawn':
            raise HTTPException(403, 'Patient consent has been withdrawn')
        if pat.get('assisted_voice_consent', 1) == 0:
            raise HTTPException(403, 'Assisted voice session consent has been withdrawn')
        return sd, (pat.get('claimed_user_id') or u['user_id']), pat['id']
    raise HTTPException(403, 'Access denied to this conversation')


@app.post('/api/turn')
async def turn(body:Turn,request:Request):
    turn_start = time.perf_counter()
    u=actor(request)
    msg=body.text.strip()
    if not msg:raise HTTPException(422,'Empty conversation turn')
    safety_start = time.perf_counter()
    llm_metrics = {'ttft_ms': 0, 'first_sentence_ms': 0, 'llm_total_ms': 0}
    with db() as con:
        session, effective_owner, assisted_patient_id = _resolve_voice_session(con, u, body.session_id)
        decision,reason=safety(msg,body.transcription_uncertain)
        safety_ms = int((time.perf_counter() - safety_start) * 1000)
        if decision=='URGENT_ESCALATION':
            reply=urgent_reply(session['language']); priority='urgent'; handoff=True
        elif decision=='ABSTAIN_AND_REFER':
            reply=human_reply(session['language'], reason=reason); priority='routine'; handoff=True
        elif decision=='CLARIFY':
            prior_clarifies = 0
            for prev_m in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="assistant"', (body.session_id,)):
                try:
                    pt = unseal_text(prev_m['text'], associated='message:'+body.session_id)
                    if 'misheard you' in pt or 'ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ' in pt:
                        prior_clarifies += 1
                except Exception:
                    pass
            if prior_clarifies >= 1:
                decision = 'ABSTAIN_AND_REFER'
                reason = 'repeated_uncertainty'
                reply = human_reply(session['language'], reason='repeated_uncertainty')
                priority = 'routine'; handoff = True
            else:
                reply=('ನನಗೆ ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಬಹುದೇ?' if session['language']=='kn-IN' else 'I may have misheard you. Could you say that again?')
                priority='routine';handoff=False
        elif decision=='HYPOTHETICAL_SAFETY_CHECK':
            reply=hypothetical_safety_reply(msg,session['language']); priority='routine'; handoff=False
        else:
            priority='routine';handoff=False
            consent_state=session['comfort_consent'] if 'comfort_consent' in session.keys() else 'pending'
            if consent_state=='pending':
                # Clear pre-consent concern if session was abandoned or expired (> 2 hours)
                try:
                    sess_dt = datetime.fromisoformat(session['created_at'])
                    if (datetime.now(timezone.utc) - sess_dt).total_seconds() > 7200:
                        con.execute('UPDATE sessions SET pre_consent_concern="", updated_at=? WHERE id=?', (now(), body.session_id))
                        session['pre_consent_concern'] = ''
                except Exception:
                    pass
                if is_comfort_declined(msg):
                    # Immediately clear temporary pre-consent concern on refusal
                    con.execute('UPDATE sessions SET comfort_consent="declined", pre_consent_concern="", updated_at=? WHERE id=?', (now(), body.session_id))
                    reply=comfort_declined_reply(session['language'])
                elif is_comfort_affirmed(msg):
                    pre_concern = (session['pre_consent_concern'] or '').strip() if 'pre_consent_concern' in session.keys() else ''
                    # Clear temporary pre-consent concern immediately upon granting consent
                    con.execute('UPDATE sessions SET comfort_consent="granted", pre_consent_concern="", updated_at=? WHERE id=?', (now(), body.session_id))
                    if pre_concern:
                        reply=resume_pre_consent_reply(pre_concern, session['language'])
                    else:
                        # If mother is purely affirming consent without bringing up a specific clinical symptom yet
                        if is_simple_affirmation(msg) or not any(w in msg.lower() for w in ['pain', 'sleep', 'fever', 'tired', 'bleed', 'help', 'anxious', 'anxiety', 'problem', 'question']):
                            reply = get_proactive_emotional_followup(con, effective_owner, body.session_id, session['language'], patient_id=assisted_patient_id) or comfort_affirmation_reply(session['language'])
                        else:
                            reply=None
                else:
                    # Enforce privacy consent: do not discuss health before consent
                    # Only preserve as pre_consent_concern if mother actually expressed a clinical symptom/concern
                    has_concern = any(w in msg.lower() for w in ['pain', 'sleep', 'fever', 'tired', 'exhaust', 'weak', 'bleed', 'help', 'anxious', 'anxiety', 'problem', 'sick', 'hurt', 'headache', 'terrible', 'bad', 'chill', 'breast', 'cramp', 'ನೋವು', 'ಜ್ವರ', 'ಆತಂಕ', 'ದಣಿವು', 'ನಿದ್ರೆ'])
                    if has_concern:
                        con.execute('UPDATE sessions SET pre_consent_concern=?, updated_at=? WHERE id=?', (msg, now(), body.session_id))
                    reply=consent_reminder_reply(session['language'])
            elif consent_state=='declined':
                if is_comfort_affirmed(msg):
                    con.execute('UPDATE sessions SET comfort_consent="granted", updated_at=? WHERE id=?', (now(), body.session_id))
                    if is_simple_affirmation(msg):
                        reply = get_proactive_emotional_followup(con, effective_owner, body.session_id, session['language'], patient_id=assisted_patient_id) or comfort_affirmation_reply(session['language'])
                    else:
                        reply=None
                else:
                    reply=comfort_recheck_reply(session['language'])
            else:
                # Consent granted: check closure, scheduling decline, reschedule/schedule, off-topic
                if is_closure_request(msg):
                    reply=closure_reply(session['language'])
                elif is_off_topic_query(msg):
                    reply=off_topic_reply(session['language'])
                elif is_husband_suggestion_declined(msg):
                    if u.get('account_type') == 'mother':
                        con.execute('UPDATE mother_profiles SET husband_suggestion_declined=1, updated_at=? WHERE user_id=?', (now(), u['user_id']))
                    reply = ('Understood, I will keep this completely private and will not suggest sharing with your husband.'
                             if session['language'] != 'kn-IN'
                             else 'ತಿಳಿಯಿತು, ನಾನು ಇದನ್ನು ಸಂಪೂರ್ಣವಾಗಿ ಖಾಸಗಿಯಾಗಿಡುತ್ತೇನೆ ಮತ್ತು ಗಂಡನೊಂದಿಗೆ ಹಂಚಿಕೊಳ್ಳಲು ಸೂಚಿಸುವುದಿಲ್ಲ.')
                elif is_husband_communication_request(msg) and u.get('account_type') == 'mother':
                    prof_dec = one(con, 'SELECT husband_suggestion_declined FROM mother_profiles WHERE user_id=?', (u['user_id'],))
                    if prof_dec and prof_dec['husband_suggestion_declined']:
                        reply = ('I am here to listen and support you privately whenever you need.'
                                 if session['language'] != 'kn-IN'
                                 else 'ನಿಮಗೆ ಬೇಕಾದಾಗ ಖಾಸಗಿಯಾಗಿ ಕೇಳಲು ಮತ್ತು ಬೆಂಬಲಿಸಲು ನಾನು ಇಲ್ಲಿದ್ದೇನೆ.')
                    else:
                        hc = one(con, 'SELECT id FROM husband_contacts WHERE mother_user_id=? AND sharing_enabled=1 AND withdrawn_at IS NULL', (u['user_id'],))
                        if hc:
                            draft_id = new_id('HSHR')
                            draft_text = f"I wanted to share how I have been feeling: {msg[:300]}. Some extra rest and quiet support at home would help."
                            con.execute(
                                '''INSERT INTO husband_shares(id, mother_user_id, husband_contact_id, source_type, source_id, summary_sealed,
                                   language, content_version, status, created_at, updated_at)
                                   VALUES(?,?,?,'voice_draft',?,?,?,1,'DRAFT',?,?)''',
                                (draft_id, u['user_id'], hc['id'], body.session_id, seal_text(draft_text, associated='husband-share:' + draft_id),
                                 'kn' if session['language'] == 'kn-IN' else 'en', now(), now()),
                            )
                        reply = ('I can help put your feelings into words. I saved a private draft in your Family Support page—nothing is shared unless you review and approve it there.'
                                 if session['language'] != 'kn-IN'
                                 else 'ನಿಮ್ಮ ಭಾವನೆಗಳನ್ನು ಪದಗಳಲ್ಲಿ ಬರೆಯಲು ನಾನು ಸಹಾಯ ಮಾಡಬಲ್ಲೆ. ಕುಟುಂಬ ಬೆಂಬಲ ಪುಟದಲ್ಲಿ ಖಾಸಗಿ ಕರಡು ಉಳಿಸಿದ್ದೇನೆ—ನೀವು ಪರಿಶೀಲಿಸಿ ಅನುಮೋದಿಸುವವರೆಗೆ ಏನನ್ನೂ ಹಂಚಿಕೊಳ್ಳಲಾಗುವುದಿಲ್ಲ.')
                elif is_schedule_decline(msg):
                    con.execute('UPDATE scheduled_checkins SET status="DECLINED", notes="Declined by mother during conversation", updated_at=? WHERE mother_user_id=? AND status="SCHEDULED"', (now(), u['user_id']))
                    audit(con, u, 'checkin.declined', 'checkin', '')
                    reply = ("Understood, I have cancelled the scheduled check-in. You can always reach out whenever you need support. Take care!"
                             if session['language'] != 'kn-IN'
                             else "ತಿಳಿಯಿತು, ನಾನು ನಿಗದಿತ ಸಂಭಾಷಣೆಯನ್ನು ರದ್ದುಗೊಳಿಸಿದ್ದೇನೆ. ನಿಮಗೆ ಸಹಾಯ ಬೇಕಾದಾಗ ನೀವು ಯಾವಾಗಲೂ ನನ್ನನ್ನು ಸಂಪರ್ಕಿಸಬಹುದು. ಕಾಳಜಿ ವಹಿಸಿ!")
                elif is_schedule_reschedule_or_postpone(msg) or is_schedule_request(msg):
                    time_tuple=extract_time_intent(msg)
                    if time_tuple:
                        hour,minute=time_tuple
                        is_today = bool(re.search(r'\btoday\b|ಇಂದು', msg, re.I))
                        days_ahead = 0 if is_today else 1
                        now_utc = datetime.now(timezone.utc)
                        target_dt = (now_utc + timedelta(days=days_ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
                        if is_today and target_dt <= now_utc:
                            target_dt += timedelta(days=1)
                            is_today = False

                        from .reports import resolve_patient_for_user
                        pat = resolve_patient_for_user(con, u['user_id'])
                        channel = 'personal_phone'
                        if pat and pat.get('contact_method') in ('none', 'contact_person'):
                            channel = 'worker_visit'

                        ep = one(con, "SELECT id FROM pregnancy_episodes WHERE patient_id=? AND status='active' LIMIT 1", (pat['id'],)) if pat else None

                        # Prevent duplicate scheduling: supersede prior active check-ins
                        con.execute('UPDATE scheduled_checkins SET status="SUPERSEDED", updated_at=? WHERE (mother_user_id=? OR (patient_id IS NOT NULL AND patient_id=?)) AND status="SCHEDULED"',
                                    (now(), u['user_id'], pat['id'] if pat else ''))
                        item=new_id('CHECKIN')
                        lang_code='kn' if session['language']=='kn-IN' else 'en'
                        con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, missed_count, notes, updated_at)
                            VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, ?, 0, '', ?)''',
                            (item, u['user_id'], target_dt.isoformat(), lang_code, now(), pat['id'] if pat else None, ep['id'] if ep else None, channel, now()))
                        audit(con, u, 'checkin.scheduled', 'checkin', item)
                        time_str=target_dt.strftime('%I:%M %p')
                        day_str = "today" if is_today else "tomorrow"
                        day_kn = "ಇಂದು" if is_today else "ನಾಳೆ"
                        if channel == 'worker_visit':
                            reply = (f"I have arranged for your healthcare worker to check in with you in person {day_str} around {time_str}. Take care until then!" 
                                     if session['language'] != 'kn-IN' 
                                     else f"ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆಯು {day_kn} ಸುಮಾರು {time_str} ಕ್ಕೆ ನಿಮ್ಮನ್ನು ಭೇಟಿ ಮಾಡಲು ವ್ಯವಸ್ಥೆ ಮಾಡಿದ್ದೇನೆ. ಅಲ್ಲಿಯವರೆಗೆ ಕಾಳಜಿ ವಹಿಸಿ!")
                        else:
                            reply = (f"I have scheduled our check-in for {day_str} at {time_str}. Take care until then!" 
                                     if session['language'] != 'kn-IN' 
                                     else f"{day_kn} {time_str} ಕ್ಕೆ ನಮ್ಮ ಸಂಭಾಷಣೆಯನ್ನು ನಿಗದಿಪಡಿಸಿದ್ದೇನೆ. ಅಲ್ಲಿಯವರೆಗೆ ಕಾಳಜಿ ವಹಿಸಿ!")
                    else:
                        reply = ("I would be glad to check in with you tomorrow. What time works best for you?" 
                                 if session['language'] != 'kn-IN' 
                                 else "ನಾಳೆ ನಿಮ್ಮೊಂದಿಗೆ ಮಾತನಾಡಲು ಸಂತೋಷವಾಗುತ್ತದೆ. ಯಾವ ಸಮಯ ನಿಮಗೆ ಅನುಕೂಲಕರ?")
                else:
                    reply=None
    if reply is None:
        # No fabricated fallback output: if Ollama is offline, return HTTP 503, not a fake success.
        llm_t0 = time.perf_counter()
        reply_res = await ollama_chat(effective_owner,body.session_id,session['language'],msg, return_metrics=True, patient_id=assisted_patient_id)
        if isinstance(reply_res, tuple):
            reply, llm_metrics = reply_res
        else:
            reply = reply_res
            llm_metrics['llm_total_ms'] = int((time.perf_counter() - llm_t0) * 1000)
        # Separate post-generation protection: urgent language in model reply should never claim care was contacted.
        if re.search(r'\b(i (have|already) (called|contacted|booked)|ambulance is on its way)\b',reply,re.I):
            raise HTTPException(502,'Generated response did not pass safety validation')
    case_id=None
    with db() as con:
        if u.get('account_type') == 'mother':
            blocked_for_deletion(con,u['user_id'])
        # Store encrypted patient speech; caller's earlier messages are owner-scoped.
        con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',(body.session_id,'mother',seal_text(msg,associated='message:'+body.session_id),now()))
        con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)',(body.session_id,'assistant',seal_text(reply,associated='message:'+body.session_id),now()))
        # Only persist routine clinical/emotional concerns after comfort consent is granted (or on urgent escalation)
        sess_after = one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (body.session_id,))
        if (sess_after and sess_after['comfort_consent'] == 'granted') or decision == 'URGENT_ESCALATION':
            raw_msgs = []
            for r in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="mother"', (body.session_id,)):
                try: raw_msgs.append(unseal_text(r['text'], associated='message:'+body.session_id))
                except Exception: pass
            concerns_summary = extract_session_clinical_concerns(raw_msgs)
            con.execute('UPDATE sessions SET open_concern=?, updated_at=? WHERE id=?',(concerns_summary,now(),body.session_id))
            sync_session_emotional_concerns(con, effective_owner, body.session_id, raw_msgs, assisted_patient_id)
        if handoff:
            case_id=new_id('CASE')
            patient_id = assisted_patient_id or u['user_id']
            
            # Determine appropriate qualified role based on symptom severity or distress
            if decision == 'URGENT_ESCALATION':
                assigned_role = 'clinician'
                trigger_type = 'urgency'
            elif reason == 'emotional_distress':
                assigned_role = 'clinician'
                trigger_type = 'human_request'
            elif reason == 'persistent_concern':
                assigned_role = 'clinician'
                trigger_type = 'uncertainty'
            else:
                assigned_role = 'care_coordinator' if reason == 'repeated_uncertainty' else 'clinician'
                trigger_type = 'uncertainty' if reason == 'repeated_uncertainty' else 'human_request'

            con.execute('''INSERT INTO cases(id,session_id,mother_id,mother_user_id,priority,reason,trigger,summary,assigned_role,status,is_synthetic,created_at,updated_at)
                         VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?)''',
                         (case_id,body.session_id,patient_id,u['user_id'],priority,reason,
                          trigger_type,
                          seal_text(msg[:1000],associated='case:'+case_id),assigned_role,'CREATED',now(),now()))
            con.execute('INSERT INTO case_events(case_id,action,actor,detail,from_status,to_status,created_at) VALUES(?,?,?,?,?,?,?)',
                        (case_id,'created','system',f'Safety/handoff workflow: {reason}','', 'CREATED',now()))
            audit(con,u,'case.created','case',case_id)
        handoff_payload = _build_handoff_payload(con, case_id, decision, reason, priority, session['language'], effective_owner, assisted_patient_id)

    if case_id: await notify_cases(case_id,'case_created')
    total_turn_ms = int((time.perf_counter() - turn_start) * 1000)
    latency_breakdown = {
        'safety_ms': safety_ms,
        'llm_ttft_ms': llm_metrics.get('ttft_ms', 0),
        'llm_total_ms': llm_metrics.get('llm_total_ms', 0),
        'first_sentence_ms': llm_metrics.get('first_sentence_ms', 0),
        'total_turn_ms': total_turn_ms
    }
    return {'reply':reply,'decision':decision,'decision_detail':{'reason_code':reason,'priority':priority,
        'llm_status':'local_ollama' if decision=='CONTINUE' else 'safety_engine','handoff_required':handoff},
        'case_id':case_id,'handoff':handoff_payload,'disclaimer':'', 'latency': latency_breakdown,
        'safety_ms': safety_ms, 'llm_ttft_ms': llm_metrics.get('ttft_ms', 0),
        'llm_total_ms': llm_metrics.get('llm_total_ms', 0),
        'first_sentence_ms': llm_metrics.get('first_sentence_ms', 0),
        'total_turn_ms': total_turn_ms}


@app.post('/api/turn/stream')
async def turn_stream(body: Turn, request: Request):
    """Streaming NDJSON turn endpoint: yields each safety-validated sentence as soon as Ollama produces it."""
    turn_start = time.perf_counter()
    u = actor(request)
    msg = body.text.strip()
    if not msg:
        raise HTTPException(422, 'Empty conversation turn')
    safety_start = time.perf_counter()
    with db() as con:
        session, effective_owner, assisted_patient_id = _resolve_voice_session(con, u, body.session_id)
        decision, reason = safety(msg, body.transcription_uncertain)
        safety_ms = int((time.perf_counter() - safety_start) * 1000)

        priority = 'routine'
        handoff = False
        static_reply: str | None = None
        if decision == 'URGENT_ESCALATION':
            static_reply = urgent_reply(session['language']); priority = 'urgent'; handoff = True
        elif decision == 'ABSTAIN_AND_REFER':
            static_reply = human_reply(session['language'], reason=reason); handoff = True
        elif decision == 'CLARIFY':
            prior_clarifies = 0
            for prev_m in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="assistant"', (body.session_id,)):
                try:
                    pt = unseal_text(prev_m['text'], associated='message:' + body.session_id)
                    if 'misheard you' in pt or 'ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ' in pt:
                        prior_clarifies += 1
                except Exception:
                    pass
            if prior_clarifies >= 1:
                decision = 'ABSTAIN_AND_REFER'; reason = 'repeated_uncertainty'
                static_reply = human_reply(session['language'], reason='repeated_uncertainty'); handoff = True
            else:
                static_reply = ('ನನಗೆ ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಬಹುದೇ?' if session['language'] == 'kn-IN'
                                else 'I may have misheard you. Could you say that again?')
        elif decision == 'HYPOTHETICAL_SAFETY_CHECK':
            static_reply = hypothetical_safety_reply(msg, session['language'])
        else:
            consent_state = session['comfort_consent'] if 'comfort_consent' in session.keys() else 'pending'
            if consent_state == 'pending':
                if is_comfort_declined(msg):
                    con.execute('UPDATE sessions SET comfort_consent="declined", pre_consent_concern="", updated_at=? WHERE id=?', (now(), body.session_id))
                    static_reply = comfort_declined_reply(session['language'])
                elif is_comfort_affirmed(msg):
                    pre_concern = (session['pre_consent_concern'] or '').strip() if 'pre_consent_concern' in session.keys() else ''
                    con.execute('UPDATE sessions SET comfort_consent="granted", pre_consent_concern="", updated_at=? WHERE id=?', (now(), body.session_id))
                    if pre_concern:
                        static_reply = resume_pre_consent_reply(pre_concern, session['language'])
                    elif is_simple_affirmation(msg) or not any(w in msg.lower() for w in ['pain', 'sleep', 'fever', 'tired', 'bleed', 'help', 'anxious', 'anxiety', 'problem', 'question']):
                        static_reply = get_proactive_emotional_followup(con, effective_owner, body.session_id, session['language'], patient_id=assisted_patient_id) or comfort_affirmation_reply(session['language'])
                else:
                    has_concern = any(w in msg.lower() for w in ['pain', 'sleep', 'fever', 'tired', 'exhaust', 'weak', 'bleed', 'help', 'anxious', 'anxiety', 'problem', 'sick', 'hurt', 'headache', 'terrible', 'bad', 'chill', 'breast', 'cramp', 'ನೋವು', 'ಜ್ವರ', 'ಆತಂಕ', 'ದಣಿವು', 'ನಿದ್ರೆ'])
                    if has_concern:
                        con.execute('UPDATE sessions SET pre_consent_concern=?, updated_at=? WHERE id=?', (msg, now(), body.session_id))
                    static_reply = consent_reminder_reply(session['language'])
            elif consent_state == 'declined':
                if is_comfort_affirmed(msg):
                    con.execute('UPDATE sessions SET comfort_consent="granted", updated_at=? WHERE id=?', (now(), body.session_id))
                    if is_simple_affirmation(msg):
                        static_reply = get_proactive_emotional_followup(con, effective_owner, body.session_id, session['language'], patient_id=assisted_patient_id) or comfort_affirmation_reply(session['language'])
                else:
                    static_reply = comfort_recheck_reply(session['language'])
            else:
                if is_closure_request(msg):
                    static_reply = closure_reply(session['language'])
                elif is_off_topic_query(msg):
                    static_reply = off_topic_reply(session['language'])
                elif is_schedule_decline(msg):
                    con.execute('UPDATE scheduled_checkins SET status="DECLINED", notes="Declined by mother during conversation", updated_at=? WHERE mother_user_id=? AND status="SCHEDULED"', (now(), u['user_id']))
                    audit(con, u, 'checkin.declined', 'checkin', '')
                    static_reply = ("Understood, I have cancelled the scheduled check-in. You can always reach out whenever you need support. Take care!"
                                    if session['language'] != 'kn-IN'
                                    else "ತಿಳಿಯಿತು, ನಾನು ನಿಗದಿತ ಸಂಭಾಷಣೆಯನ್ನು ರದ್ದುಗೊಳಿಸಿದ್ದೇನೆ. ನಿಮಗೆ ಸಹಾಯ ಬೇಕಾದಾಗ ನೀವು ಯಾವಾಗಲೂ ನನ್ನನ್ನು ಸಂಪರ್ಕಿಸಬಹುದು. ಕಾಳಜಿ ವಹಿಸಿ!")

    async def event_stream():
        llm_metrics = {'ttft_ms': 0, 'first_sentence_ms': 0, 'llm_total_ms': 0}
        final_reply = static_reply
        if final_reply is not None:
            for idx, sent in enumerate(split_conversational_sentences(final_reply)):
                yield json.dumps({'type': 'sentence', 'index': idx, 'text': sent, 'safety_validated': True}) + '\n'
        else:
            async for ev in ollama_chat_stream(effective_owner, body.session_id, session['language'], msg, patient_id=assisted_patient_id):
                if ev[0] == 'sentence':
                    yield json.dumps({'type': 'sentence', 'index': ev[1], 'text': ev[2], 'safety_validated': True}) + '\n'
                elif ev[0] == 'done':
                    final_reply = ev[1]
                    llm_metrics = ev[2]

        case_id = None
        with db() as con:
            if u.get('account_type') == 'mother':
                blocked_for_deletion(con, u['user_id'])
            con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)', (body.session_id, 'mother', seal_text(msg, associated='message:' + body.session_id), now()))
            con.execute('INSERT INTO messages(session_id,role,text,created_at) VALUES(?,?,?,?)', (body.session_id, 'assistant', seal_text(final_reply or '', associated='message:' + body.session_id), now()))
            sess_after = one(con, 'SELECT comfort_consent FROM sessions WHERE id=?', (body.session_id,))
            if (sess_after and sess_after['comfort_consent'] == 'granted') or decision == 'URGENT_ESCALATION':
                raw_msgs = []
                for r in rows(con, 'SELECT text FROM messages WHERE session_id=? AND role="mother"', (body.session_id,)):
                    try: raw_msgs.append(unseal_text(r['text'], associated='message:' + body.session_id))
                    except Exception: pass
                con.execute('UPDATE sessions SET open_concern=?, updated_at=? WHERE id=?', (extract_session_clinical_concerns(raw_msgs), now(), body.session_id))
                sync_session_emotional_concerns(con, effective_owner, body.session_id, raw_msgs, assisted_patient_id)
            if handoff:
                case_id = new_id('CASE')
                patient_id = assisted_patient_id or u['user_id']
                assigned_role = 'care_coordinator' if reason == 'repeated_uncertainty' else 'clinician'
                trigger_type = 'urgency' if decision == 'URGENT_ESCALATION' else ('uncertainty' if reason in ('persistent_concern', 'repeated_uncertainty') else 'human_request')
                con.execute('''INSERT INTO cases(id,session_id,mother_id,mother_user_id,priority,reason,trigger,summary,assigned_role,status,is_synthetic,created_at,updated_at)
                             VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?)''',
                            (case_id, body.session_id, patient_id, effective_owner, priority, reason, trigger_type,
                             seal_text(msg[:1000], associated='case:' + case_id), assigned_role, 'CREATED', now(), now()))
                con.execute('INSERT INTO case_events(case_id,action,actor,detail,from_status,to_status,created_at) VALUES(?,?,?,?,?,?,?)',
                            (case_id, 'created', 'system', f'Safety/handoff workflow: {reason}', '', 'CREATED', now()))
                audit(con, u, 'case.created', 'case', case_id)
            handoff_payload = _build_handoff_payload(con, case_id, decision, reason, priority, session['language'], effective_owner, assisted_patient_id)
        if case_id:
            await notify_cases(case_id, 'case_created')
        total_turn_ms = int((time.perf_counter() - turn_start) * 1000)
        latency_breakdown = {
            'safety_ms': safety_ms,
            'llm_ttft_ms': llm_metrics.get('ttft_ms', 0),
            'llm_total_ms': llm_metrics.get('llm_total_ms', 0),
            'first_sentence_ms': llm_metrics.get('first_sentence_ms', 0),
            'total_turn_ms': total_turn_ms
        }
        yield json.dumps({
            'type': 'done', 'reply': final_reply or '', 'decision': decision,
            'decision_detail': {'reason_code': reason, 'priority': priority, 'llm_status': 'local_ollama' if decision == 'CONTINUE' else 'safety_engine', 'handoff_required': handoff},
            'case_id': case_id, 'handoff': handoff_payload, 'disclaimer': '', 'latency': latency_breakdown
        }) + '\n'

    return StreamingResponse(event_stream(), media_type='application/x-ndjson')

@app.get('/api/sessions/{session_id}/messages')
def session_messages(session_id:str,request:Request):
    u=actor(request)
    with db() as con:
        _resolve_voice_session(con, u, session_id)
        return [{'role':r['role'],'text':unseal_text(r['text'],associated='message:'+session_id),'created_at':r['created_at']}
         for r in rows(con,'SELECT role,text,created_at FROM messages WHERE session_id=? ORDER BY id',(session_id,))]

class TTSInput(BaseModel):
    text:str=Field(min_length=1,max_length=1600)
    language_code:str

@app.post('/api/stt')
async def stt(request:Request, session_id:str=Form(...), language_code:str=Form(...), file:UploadFile=File(...)):
    stt_start = time.perf_counter()
    u=actor(request)
    if language_code not in ('en-IN','kn-IN'):raise HTTPException(422,'Unsupported speech language')
    if not file.filename or len(file.filename)>120:raise HTTPException(422,'Invalid audio filename')
    audio=await file.read(10*1024*1024+1)
    if not 0<len(audio)<=10*1024*1024:raise HTTPException(413,'Audio must be 10 MB or smaller')
    supported_types={'audio/webm','audio/ogg','audio/mp4','audio/mpeg','audio/wav','audio/x-wav',
                     'audio/aac','audio/flac','audio/3gpp','video/mp4'}
    media_type=(file.content_type or '').split(';',1)[0].strip().lower()
    if media_type not in supported_types:raise HTTPException(415,'Unsupported audio format')
    with db() as con:
        _resolve_voice_session(con, u, session_id)
    key=os.getenv('KANNADA_TTS_API_KEY','')
    if not key:raise HTTPException(503,'Sarvam speech service is not configured')
    base=os.getenv('KANNADA_TTS_BASE_URL','https://api.sarvam.ai').rstrip('/')
    if not base.startswith('https://'):raise HTTPException(503,'Sarvam API must use HTTPS')
    suffix={'audio/webm':'webm','audio/ogg':'ogg','audio/mp4':'mp4','video/mp4':'mp4',
            'audio/mpeg':'mp3','audio/wav':'wav','audio/x-wav':'wav',
            'audio/aac':'aac','audio/flac':'flac','audio/3gpp':'3gp'}[media_type]
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response=await client.post(base+'/speech-to-text',
                headers={'api-subscription-key':key},
                data={'model':'saaras:v4','mode':'transcribe','language_code':language_code},
                files={'file':(file.filename or 'recording.'+suffix,audio,media_type)})
            if response.status_code>=400:raise HTTPException(502,'Sarvam speech transcription failed')
            transcript=response.json().get('transcript')
            if not isinstance(transcript,str):
                raise HTTPException(502,'Sarvam returned no speech transcript')
    except httpx.RequestError as exc:
        raise HTTPException(502,'Sarvam speech service is unreachable') from exc
    stt_ms = int((time.perf_counter() - stt_start) * 1000)
    return {'transcript':transcript.strip()[:5000],'language_code':language_code, 'stt_ms': stt_ms}

@app.post('/api/tts')
async def tts(body:TTSInput,request:Request):
    tts_start = time.perf_counter()
    u = actor(request)
    if u.get('account_type') != 'mother' and u.get('staff_role') not in ('health_worker', 'care_coordinator', 'clinician'):
        raise HTTPException(403, 'Access denied')
    key=os.getenv('KANNADA_TTS_API_KEY','')
    if not key: raise HTTPException(503,'Sarvam voice key not configured')
    if body.language_code not in ('en-IN','kn-IN'):raise HTTPException(422,'Unsupported language')
    model=os.getenv('KANNADA_TTS_KN_MODEL','bulbul:v3') if body.language_code=='kn-IN' else os.getenv('KANNADA_TTS_MODEL','bulbul:v4-flash')
    speaker=os.getenv('KANNADA_TTS_KN_SPEAKER','neha') if body.language_code=='kn-IN' else os.getenv('KANNADA_TTS_EN_SPEAKER','aparna_en_companion')
    base=os.getenv('KANNADA_TTS_BASE_URL','https://api.sarvam.ai').rstrip('/')
    if not base.startswith('https://'):raise HTTPException(503,'Sarvam API must use HTTPS')
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            res=await client.post(base+'/text-to-speech',headers={'api-subscription-key':key},json={
                'text':body.text,'language_code':body.language_code,'model':model,'speaker':speaker,
                'enable_preprocessing':True})
            if res.status_code>=400:raise HTTPException(502,'Sarvam TTS request failed')
            items=res.json().get('audios',[])
            if not items:raise HTTPException(502,'Sarvam returned no audio')
            audio=base64.b64decode(items[0],validate=True)
            # REST returns base64 audio (typically WAV); reject empty result.
            if len(audio)<64:raise HTTPException(502,'Sarvam returned empty audio')
    except httpx.RequestError as exc:raise HTTPException(502,'Sarvam TTS service is unreachable') from exc
    tts_ms = int((time.perf_counter() - tts_start) * 1000)
    return Response(content=audio,media_type='audio/wav', headers={'X-TTS-Duration-Ms': str(tts_ms)})

# Case routing and websocket subscribers: notifications only, not the source of truth.
connections:set[WebSocket]=set()
async def notify_cases(case_id:str,event_type:str):
    for ws in list(connections):
        try: await ws.send_json({'type':event_type})
        except Exception: connections.discard(ws)

@app.websocket('/ws/cases')
async def cases_ws(ws:WebSocket):
    try:
        user=session_payload(ws)
        if not ({'case.read.all','case.read.assigned'} & set(permissions(user))):
            await ws.close(code=1008);return
        origin=ws.headers.get('origin','')
        if origin and origin.rstrip('/') not in allowed:await ws.close(code=1008);return
        await ws.accept();connections.add(ws)
        while True:await ws.receive_text()
    except (WebSocketDisconnect,HTTPException):pass
    finally:connections.discard(ws)

TRANSITIONS={
 'CREATED':['ASSIGNED','ACKNOWLEDGED','ESCALATED','UNAVAILABLE'],
 'ASSIGNED':['ACKNOWLEDGED','ESCALATED','UNAVAILABLE'],
 'ACKNOWLEDGED':['CONTACT_ATTEMPTED','REVIEW_REQUESTED','ESCALATED'],
 'CONTACT_ATTEMPTED':['REVIEW_IN_PROGRESS','ESCALATED','RESOLVED'],
 'REVIEW_REQUESTED':['REVIEW_IN_PROGRESS','ESCALATED'],
 'REVIEW_IN_PROGRESS':['RESOLVED','ESCALATED'],
 'ESCALATED':['CONTACT_ATTEMPTED','RESOLVED'],
 'UNAVAILABLE':['ASSIGNED','ESCALATED'],
 'RESOLVED':['CLOSED'], 'CLOSED':[]}


def visible_case(con,u,case_id):
    c=one(con,'SELECT * FROM cases WHERE id=? AND is_synthetic=0',(case_id,))
    if not c:raise HTTPException(404,'Case not found')
    p=set(permissions(u))
    if 'case.read.all' not in p:
        if 'case.read.assigned' not in p:raise HTTPException(403,'Case access denied')
        if not one(con,'''SELECT 1 FROM care_assignments WHERE case_id=? AND staff_account_id=? AND ended_at IS NULL''',
                 (case_id,u['staff_account_id'])):
            raise HTTPException(403,'Case is not assigned to this staff member')
    return c


def case_payload(c):
    return {**{k:c[k] for k in ('id','session_id','priority','reason','status','assigned_role','created_at','updated_at')},
      'mother_id':c['mother_id'],'summary':unseal_text(c['summary'],associated='case:'+c['id'])}

@app.get('/api/cases')
def cases(request:Request):
    u=actor(request)
    p=set(permissions(u))
    if not ({'case.read.all','case.read.assigned'}&p):raise HTTPException(403,'Case access denied')
    with db() as con:
        if 'case.read.all' in p:
            items=rows(con,'SELECT * FROM cases WHERE is_synthetic=0 ORDER BY created_at DESC LIMIT 200')
        else:
            items=rows(con,'''SELECT c.* FROM cases c JOIN care_assignments a ON a.case_id=c.id AND a.ended_at IS NULL
             WHERE a.staff_account_id=? AND c.is_synthetic=0 ORDER BY c.created_at DESC LIMIT 200''',(u['staff_account_id'],))
        audit(con,u,'cases.list','case')
        return [case_payload(r) for r in items]


@app.get('/api/cases/assignable-staff')
def assignable_staff(request:Request):
    actor(request,permission='case.assign')
    with db() as con:
        return [{'id':r['id'],'email':r['email'],'role':r['role']} for r in rows(con,
           "SELECT id,email,role FROM staff_accounts WHERE status='approved' AND is_synthetic=0 AND role NOT IN ('auditor', 'admin') ORDER BY email")]

@app.get('/api/cases/{case_id}')
def case_detail(case_id:str,request:Request):
    u=actor(request)
    with db() as con:
        c=visible_case(con,u,case_id)
        return case_payload(c)|{'version':c['version'],'is_synthetic':False,'allowed_transitions':TRANSITIONS.get(c['status'],[])}

@app.get('/api/cases/{case_id}/audit')
def case_audit(case_id:str,request:Request):
    u=actor(request)
    with db() as con:
        visible_case(con,u,case_id)
        return [{**dict(r), 'detail':unseal_text(r['detail'],associated='case-event:'+case_id) if r['detail'].startswith('enc:') else r['detail']} for r in rows(con,'SELECT action,actor,detail,created_at FROM case_events WHERE case_id=? ORDER BY id',(case_id,))]

class CaseUpdate(BaseModel):
    status:str
    detail:str=''

@app.patch('/api/cases/{case_id}')
async def case_update(case_id:str,body:CaseUpdate,request:Request):
    u=actor(request)
    if not ({'case.update.any','case.update.assigned'} & set(permissions(u))):raise HTTPException(403,'Status update denied')
    with db() as con:
        c=visible_case(con,u,case_id)
        if body.status not in TRANSITIONS.get(c['status'],[]):raise HTTPException(409,'Invalid case state transition')
        provided=request.headers.get('If-Match')
        if provided and provided!=str(c['version']): raise HTTPException(409,'Case changed; refresh and retry')
        con.execute('UPDATE cases SET status=?,version=version+1,updated_at=? WHERE id=?', (body.status,now(),case_id))
        # Administrative notes shouldn't contain medical details; prohibit long free text in audit.
        detail=seal_text(body.detail[:200],associated='case-event:'+case_id) if body.detail.strip() else 'Status updated'
        con.execute('INSERT INTO case_events(case_id,action,actor,detail,from_status,to_status,created_at) VALUES(?,?,?,?,?,?,?)',
            (case_id,'status_updated',u['user_id'],detail,c['status'],body.status,now()))
        audit(con,u,'case.updated','case',case_id)
    await notify_cases(case_id,'case_updated')
    return {'id':case_id,'status':body.status,'demo_only':False}

class CaseAssign(BaseModel):
    staff_account_id:str

@app.post('/api/cases/{case_id}/assign')
async def assign_case(case_id:str,body:CaseAssign,request:Request):
    u=actor(request,permission='case.assign')
    with db() as con:
        c=visible_case(con,u,case_id)
        staff=one(con,"SELECT id, role FROM staff_accounts WHERE id=? AND status='approved' AND is_synthetic=0",(body.staff_account_id,))
        if not staff:raise HTTPException(404,'Approved staff account not found')
        if (c['reason'] in ('emotional_distress', 'urgent_symptom', 'persistent_concern') or c['priority'] == 'urgent') and staff['role'] in ('lactation_professional', 'health_worker'):
            raise HTTPException(422, 'Mental health and urgent clinical cases must be assigned to a qualified clinician or care coordinator')
        con.execute('UPDATE care_assignments SET ended_at=? WHERE case_id=? AND ended_at IS NULL',(now(),case_id))
        con.execute('INSERT INTO care_assignments(id,staff_account_id,mother_user_id,case_id,assigned_by,created_at) VALUES(?,?,?,?,?,?)',
                (new_id('ASSIGN'),body.staff_account_id,c['mother_user_id'],case_id,u['user_id'],now()))
        if c['status'] in ('CREATED','UNAVAILABLE'):
            con.execute('UPDATE cases SET status=?,version=version+1,updated_at=? WHERE id=?',('ASSIGNED',now(),case_id))
        con.execute('INSERT INTO case_events(case_id,action,actor,detail,from_status,to_status,created_at) VALUES(?,?,?,?,?,?,?)',
                    (case_id,'assigned',u['user_id'],'Assigned to approved account',c['status'],'ASSIGNED',now()))
        audit(con,u,'case.assigned','case',case_id)
    await notify_cases(case_id,'case_updated')
    return {'id':case_id,'status':'ASSIGNED','staff_account_id':body.staff_account_id}

# Separate routers register only concrete endpoints; unsupported telephony is not simulated.
from .reports import router as reports_router
from .staff import router as staff_router
from .family_support import family_router
app.include_router(reports_router)
app.include_router(staff_router)
app.include_router(family_router)

@app.post('/api/cases/{case_id}/escalate')
def escalate_case(case_id: str, request: Request, timeout_hours: int = 4):
    """Escalates a case if unacknowledged within the timeout threshold or upon explicit staff escalation."""
    u = actor(request)
    with db() as con:
        c = visible_case(con, u, case_id)
        if c['status'] not in ('CREATED', 'ASSIGNED', 'ACKNOWLEDGED', 'CONTACT_ATTEMPTED', 'REVIEW_REQUESTED', 'REVIEW_IN_PROGRESS', 'UNAVAILABLE'):
            raise HTTPException(409, 'Case cannot be escalated from current status')
        
        con.execute("UPDATE cases SET status='ESCALATED', version=version+1, updated_at=? WHERE id=?", (now(), case_id))
        con.execute(
            'INSERT INTO case_events(case_id, action, actor, detail, from_status, to_status, created_at) VALUES(?,?,?,?,?,?,?)',
            (case_id, 'escalated', u['user_id'], 'Unacknowledged or SLA breach escalation to clinical lead', c['status'], 'ESCALATED', now())
        )
        audit(con, u, 'case.escalated', 'case', case_id)
    return {'id': case_id, 'status': 'ESCALATED', 'escalated_to': 'clinical_lead'}


@app.post('/api/cases/{case_id}/reassign')
def reassign_case(case_id: str, body: CaseAssign, request: Request):
    """Reassigns a case to another approved staff member."""
    u = actor(request, permission='case.assign')
    with db() as con:
        c = visible_case(con, u, case_id)
        staff = one(con, "SELECT id, user_id, role FROM staff_accounts WHERE id=? AND status='approved' AND is_synthetic=0", (body.staff_account_id,))
        if not staff:
            raise HTTPException(404, 'Approved staff account not found')
        if (c['reason'] in ('emotional_distress', 'urgent_symptom', 'persistent_concern') or c['priority'] == 'urgent') and staff['role'] in ('lactation_professional', 'health_worker'):
            raise HTTPException(422, 'Mental health and urgent clinical cases must be assigned to a qualified clinician or care coordinator')
        
        con.execute('UPDATE care_assignments SET ended_at=? WHERE case_id=? AND ended_at IS NULL', (now(), case_id))
        con.execute(
            'INSERT INTO care_assignments(id, staff_account_id, mother_user_id, case_id, assigned_by, created_at) VALUES(?,?,?,?,?,?)',
            (new_id('ASSIGN'), body.staff_account_id, c['mother_user_id'], case_id, u['user_id'], now())
        )
        new_status = 'ASSIGNED'
        con.execute('UPDATE cases SET status=?, version=version+1, updated_at=? WHERE id=?', (new_status, now(), case_id))
        con.execute(
            'INSERT INTO case_events(case_id, action, actor, detail, from_status, to_status, created_at) VALUES(?,?,?,?,?,?,?)',
            (case_id, 'reassigned', u['user_id'], f'Reassigned to staff {body.staff_account_id}', c['status'], new_status, now())
        )
        audit(con, u, 'case.reassigned', 'case', case_id)
    return {'id': case_id, 'status': new_status, 'staff_account_id': body.staff_account_id}


class CaseCallOutcomeBody(BaseModel):
    outcome: str
    target: str = 'primary'
    notes: str = ''


@app.post('/api/cases/{case_id}/call-outcome')
async def record_case_call_outcome(case_id: str, body: CaseCallOutcomeBody, request: Request):
    """Records mother-reported direct dialer attempt or connection outcome without falsely closing the case."""
    valid_outcomes = {'dialer_opened', 'connected', 'unanswered', 'call_later', 'callback_requested'}
    valid_targets = {'primary', 'secondary', 'tele_manas', 'emergency'}
    if body.outcome not in valid_outcomes:
        raise HTTPException(422, f'Invalid outcome; must be one of {sorted(valid_outcomes)}')
    if body.target not in valid_targets:
        raise HTTPException(422, f'Invalid target; must be one of {sorted(valid_targets)}')
    u = actor(request)
    notify_needed = False
    with db() as con:
        c = one(con, 'SELECT * FROM cases WHERE id=? AND is_synthetic=0', (case_id,))
        if not c:
            raise HTTPException(404, 'Case not found')
        if u.get('account_type') == 'mother':
            if c['mother_user_id'] != u['user_id'] and c['mother_id'] != u['user_id']:
                raise HTTPException(403, 'Not authorized for this case')
        else:
            visible_case(con, u, case_id)

        cur_status = c['status']
        new_status = cur_status
        action_map = {
            'dialer_opened': 'call_dialer_opened',
            'connected': 'call_connected',
            'unanswered': 'call_unanswered',
            'call_later': 'call_later',
            'callback_requested': 'callback_requested',
        }
        if body.outcome == 'connected' and cur_status in ('CREATED', 'ASSIGNED', 'CONTACT_ATTEMPTED'):
            new_status = 'ACKNOWLEDGED'
        elif body.outcome in ('unanswered', 'callback_requested') and cur_status in ('CREATED', 'ASSIGNED'):
            new_status = 'CONTACT_ATTEMPTED'

        if new_status != cur_status:
            con.execute('UPDATE cases SET status=?, version=version+1, updated_at=? WHERE id=?', (new_status, now(), case_id))
        detail = f"Target: {body.target} | Outcome: {body.outcome}"
        if body.notes.strip():
            detail += f" | Notes: {body.notes.strip()[:200]}"
        con.execute(
            'INSERT INTO case_events(case_id, action, actor, detail, from_status, to_status, created_at) VALUES(?,?,?,?,?,?,?)',
            (case_id, action_map[body.outcome], u['user_id'], detail, cur_status, new_status, now())
        )
        if body.outcome in ('unanswered', 'callback_requested'):
            con.execute(
                'INSERT INTO case_events(case_id, action, actor, detail, from_status, to_status, created_at) VALUES(?,?,?,?,?,?,?)',
                (case_id, 'coordinator_notified', 'system', 'Unanswered/callback alert queued in care-coordinator dashboard', new_status, new_status, now())
            )
            notify_needed = True
        audit(con, u, f'case.{action_map[body.outcome]}', 'case', case_id, detail=body.target)
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, c['mother_user_id']) if c['mother_user_id'] else None
        primary, secondary = _resolve_handoff_contacts(con, c['mother_user_id'], pat['id'] if pat else c['mother_id'])

    if notify_needed:
        await notify_cases(case_id, 'case_updated')
    return {
        'case_id': case_id,
        'outcome': body.outcome,
        'status': new_status,
        'case_remains_open': new_status not in ('RESOLVED', 'CLOSED'),
        'coordinator_queue_updated': notify_needed,
        'primary_contact': primary,
        'secondary_contact': secondary,
        'tele_manas_number': '14416',
        'emergency_number': '112',
    }


class AdminHealthcareContactBody(BaseModel):
    work_phone: str = ''
    availability_status: str = 'available'
    referral_consent: bool = True
    is_primary_designated: bool = False
    is_secondary_designated: bool = False


@app.put('/api/admin/healthcare-contacts/{staff_id}')
def update_designated_healthcare_contact(staff_id: str, body: AdminHealthcareContactBody, request: Request):
    u = actor(request, permission='staff.manage')
    if body.availability_status not in ('available', 'busy', 'unavailable'):
        raise HTTPException(422, 'Invalid availability_status')
    with db() as con:
        st = one(con, "SELECT id, role, status FROM staff_accounts WHERE id=? AND is_synthetic=0", (staff_id,))
        if not st:
            raise HTTPException(404, 'Staff account not found')
        if (body.is_primary_designated or body.is_secondary_designated) and st['status'] != 'approved':
            raise HTTPException(422, 'Staff account must be approved before designation')
        if (body.is_primary_designated or body.is_secondary_designated) and st['role'] not in ('health_worker', 'care_coordinator', 'clinician'):
            raise HTTPException(422, 'Designated referral contact must hold a healthcare worker, care coordinator, or clinician role')
        if (body.is_primary_designated or body.is_secondary_designated) and not body.referral_consent:
            raise HTTPException(422, 'Explicit referral consent is required before enabling real patient referrals')
        if body.work_phone.strip():
            norm = normalize_indian_mobile(body.work_phone.strip())
            con.execute('UPDATE staff_accounts SET work_phone_sealed=?, updated_at=? WHERE id=?', (seal_text(norm, associated='staff-phone:' + staff_id), now(), staff_id))
        if body.is_primary_designated:
            con.execute('UPDATE staff_accounts SET is_primary_designated=0 WHERE id<>?', (staff_id,))
        if body.is_secondary_designated:
            con.execute('UPDATE staff_accounts SET is_secondary_designated=0 WHERE id<>?', (staff_id,))
        con.execute(
            'UPDATE staff_accounts SET availability_status=?, referral_consent=?, is_primary_designated=?, is_secondary_designated=?, updated_at=? WHERE id=?',
            (body.availability_status, 1 if body.referral_consent else 0, 1 if body.is_primary_designated else 0, 1 if body.is_secondary_designated else 0, now(), staff_id)
        )
        audit(con, u, 'staff.healthcare_contact.updated', 'staff', staff_id)
    return {'staff_id': staff_id, 'availability_status': body.availability_status, 'referral_consent': body.referral_consent}

@app.get('/api/mothers/data-requests')
def list_data_requests(request:Request):
    u=actor(request,mother=True)
    with db() as con:
        return [dict(r) for r in rows(con,'SELECT id,request_type,status,created_at,completed_at FROM data_requests WHERE mother_user_id=? ORDER BY created_at DESC',(u['user_id'],))]


@app.post('/api/mothers/deletion-request')
def deletion_request(request:Request):
    u=actor(request,mother=True)
    with db() as con:
        old=one(con,"SELECT id FROM data_requests WHERE mother_user_id=? AND request_type='deletion' AND status='REQUESTED'",(u['user_id'],))
        if not old:
            con.execute("INSERT INTO data_requests(id,mother_user_id,request_type,status,created_at) VALUES(?,?,'deletion','REQUESTED',?)",
                        (new_id('DELETE'),u['user_id'],now()))
            for typ in ('ai_support','report_storage','report_ai_processing','human_report_review'):
                con.execute('INSERT INTO consent_events(mother_user_id,consent_type,granted,consent_version,source,created_at) VALUES(?,?,0,?,?,?)',
                   (u['user_id'],typ,CONSENT_VERSION,'deletion_request',now()))
            con.execute('UPDATE report_shares SET revoked_at=?,revoked_by=? WHERE report_id IN (SELECT id FROM reports WHERE mother_user_id=?) AND revoked_at IS NULL',
                        (now(),u['user_id'],u['user_id']))
        audit(con,u,'data.deletion.requested','mother',u['user_id'])
    return {'message':'Deletion request recorded; processing and sharing stopped pending removal'}

@app.delete('/api/mothers/deletion-request')
def cancel_deletion(request:Request):
    u=actor(request,mother=True)
    with db() as con:
        con.execute("UPDATE data_requests SET status='CANCELLED',completed_at=? WHERE mother_user_id=? AND status='REQUESTED' AND request_type='deletion'",(now(),u['user_id']))
        audit(con,u,'data.deletion.cancelled','mother',u['user_id'])
    return {'message':'Deletion request cancelled. Consents remain revoked until separately granted.'}

@app.get('/api/mothers/export')
def export_data(request:Request):
    u=actor(request,mother=True)
    owner=u['user_id']
    with db() as con:
        profile=one(con,'SELECT full_name,age,preferred_language,delivery_date,contact_method,created_at FROM mother_profiles WHERE user_id=?',(owner,))
        cons=[dict(x) for x in rows(con,'SELECT consent_type,granted,consent_version,created_at FROM consent_events WHERE mother_user_id=?',(owner,))]
        sessions=[]
        for s in rows(con,'SELECT id,language,created_at FROM sessions WHERE owner_id=?',(owner,)):
            messages=[{'role':m['role'],'text':unseal_text(m['text'],associated='message:'+s['id']),'created_at':m['created_at']}
                  for m in rows(con,'SELECT role,text,created_at FROM messages WHERE session_id=? ORDER BY id',(s['id'],))]
            sessions.append(dict(s)|{'messages':messages})
        reports=[{'id':r['id'],'filename':r['original_name'],'category':r['category'],'status':r['status'],'created_at':r['created_at']}
            for r in rows(con,'SELECT * FROM reports WHERE mother_user_id=? AND deleted_at IS NULL',(owner,))]
        audit(con,u,'data.exported','mother',owner)
    data=json.dumps({'mother_profile':dict(profile) if profile else None,'consents':cons,'conversations':sessions,
                     'report_metadata':reports},ensure_ascii=False,indent=2).encode()
    return Response(data,media_type='application/json',headers={'Content-Disposition':'attachment; filename="maasaathi-export.json"',
                                                                  'Cache-Control':'no-store'})


class TestCallInput(BaseModel):
    checkin_id: str

@app.get('/api/telephony/status')
def telephony_status():
    return check_telephony_status()

@app.get('/api/telephony/calls')
def list_calls(request: Request):
    user = actor(request)
    with db() as con:
        if user['account_type'] == 'mother':
            records = rows(con, "SELECT id, checkin_id, provider, provider_call_sid, channel, call_status, duration_seconds, started_at, ended_at, error_code, error_message, created_at FROM call_records WHERE mother_user_id=? ORDER BY created_at DESC", (user['user_id'],))
        else:
            perms = set(permissions(user))
            if not ({'case.read.all', 'case.read.assigned', 'patient:read'} & perms):
                raise HTTPException(403, 'Permission denied')
            records = rows(con, "SELECT id, checkin_id, patient_id, provider, provider_call_sid, channel, call_status, duration_seconds, started_at, ended_at, error_code, error_message, created_at FROM call_records ORDER BY created_at DESC LIMIT 100")
        return [dict(r) for r in records]

def _verify_telephony_webhook(request: Request, form_data: dict[str, Any] | None = None) -> None:
    """Verifies Twilio X-Twilio-Signature or TELEPHONY_WEBHOOK_SECRET HMAC when configured."""
    import hmac as _hmac
    webhook_secret = os.getenv('TELEPHONY_WEBHOOK_SECRET', '').strip()
    if webhook_secret:
        sig = request.headers.get('X-MaaSaathi-Webhook-Signature', '').strip()
        expected = _hmac.new(webhook_secret.encode(), str(request.url).encode(), hashlib.sha256).hexdigest()
        if not sig or not _hmac.compare_digest(sig, expected):
            raise HTTPException(403, 'Invalid telephony webhook signature')
    twilio_token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
    if os.getenv('PSTN_PROVIDER', '').strip().lower() == 'twilio' and twilio_token:
        sig = request.headers.get('X-Twilio-Signature', '').strip()
        if not sig:
            raise HTTPException(403, 'Missing X-Twilio-Signature')
        url_str = str(request.url)
        data_str = url_str + ''.join(f'{k}{form_data[k]}' for k in sorted((form_data or {}).keys()))
        expected = base64.b64encode(_hmac.new(twilio_token.encode(), data_str.encode(), hashlib.sha1).digest()).decode()
        if not _hmac.compare_digest(sig, expected):
            raise HTTPException(403, 'Invalid X-Twilio-Signature')


@app.post('/api/telephony/trigger-scheduled')
async def trigger_due_checkins(request: Request):
    user = actor(request)
    perms = set(permissions(user))
    if not ({'case.update.any', 'case.assign', 'staff.manage'} & perms):
        raise HTTPException(403, 'Permission denied: coordinator or admin access required')
    res = await check_and_execute_due_checkins()
    return {'executed': res, 'count': len(res)}

@app.post('/api/telephony/test-call')
async def make_test_call(body: TestCallInput, request: Request):
    u = actor(request, mother=True)
    with db() as con:
        chk = one(con, 'SELECT mother_user_id, patient_id FROM scheduled_checkins WHERE id=?', (body.checkin_id,))
        if chk:
            from .reports import resolve_patient_for_user
            pat = resolve_patient_for_user(con, u['user_id'])
            if chk['mother_user_id'] != u['user_id'] and (not pat or chk['patient_id'] != pat['id']):
                raise HTTPException(403, 'Access denied to another mother check-in')
        if not is_pstn_enabled():
            raise HTTPException(410, 'Automated PSTN calling is permanently discontinued; use browser-based voice sessions.')
        valid, reason, call_data = validate_pre_dial_compliance(con, body.checkin_id)
        if not valid:
            raise HTTPException(422, reason)
        res = await dial_outbound_call(con, call_data)
        return res

@app.post('/api/telephony/twiml/welcome')
async def twiml_welcome(request: Request, checkin_id: str = '', call_id: str = ''):
    form_data = dict(await request.form())
    _verify_telephony_webhook(request, form_data)
    with db() as con:
        chk = one(con, "SELECT language FROM scheduled_checkins WHERE id=?", (checkin_id,))
        lang = chk['language'] if chk else 'en'
    twiml = generate_ivr_welcome_twiml(call_id, checkin_id, lang)
    return Response(content=twiml, media_type='application/xml')

@app.post('/api/telephony/twiml/identity-response')
async def twiml_identity_response(request: Request, call_id: str = '', checkin_id: str = '', lang: str = 'en'):
    form_data = dict(await request.form())
    _verify_telephony_webhook(request, form_data)
    digits = str(form_data.get('Digits', '')).strip()
    speech_result = str(form_data.get('SpeechResult', '')).strip().lower()

    confirmed = digits == '1' or any(w in speech_result for w in ('yes', 'yeah', 'correct', 'speaking', 'ಹೌದು', 'ನಾನೇ', 'ಸರಿ'))

    if confirmed:
        with db() as con:
            con.execute("UPDATE call_records SET identity_confirmed=1, updated_at=? WHERE id=?", (now(), call_id))
        twiml = generate_ivr_comfort_consent_twiml(call_id, checkin_id, lang)
        return Response(content=twiml, media_type='application/xml')

    with db() as con:
        con.execute("UPDATE call_records SET identity_confirmed=0, notes='Identity not confirmed by answering party', updated_at=? WHERE id=?", (now(), call_id))

    closing_msg = "ಧನ್ಯವಾದಗಳು. ತಾಯಿಯ ವೈದ್ಯಕೀಯ ಗೌಪ್ಯತೆಯನ್ನು ಕಾಪಾಡಲು, ನಾನು ವೈಯಕ್ತಿಕ ಆರೋಗ್ಯದ ವಿವರಗಳನ್ನು ಹಂಚಿಕೊಳ್ಳಲು ಸಾಧ್ಯವಿಲ್ಲ. ನಾವು ನಂತರ ಕರೆ ಮಾಡುತ್ತೇವೆ. ನಮಸ್ಕಾರ." if lang.startswith('kn') else "Thank you. To protect the mother's medical privacy, I cannot discuss personal recovery details. We will arrange a convenient callback time for her. Goodbye."
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="{'kn-IN' if lang.startswith('kn') else 'en-IN'}">{closing_msg}</Say>
    <Hangup/>
</Response>"""
    return Response(content=twiml, media_type='application/xml')

@app.post('/api/telephony/twiml/comfort-response')
async def twiml_comfort_response(request: Request, call_id: str = '', checkin_id: str = '', lang: str = 'en'):
    form_data = dict(await request.form())
    _verify_telephony_webhook(request, form_data)
    digits = str(form_data.get('Digits', '')).strip()
    speech_result = str(form_data.get('SpeechResult', '')).strip().lower()

    comfort_affirmed = digits == '1' or any(w in speech_result for w in ('yes', 'yeah', 'comfortable', 'ready', 'fine', 'ಹೌದು', 'ಆರಾಮ', 'ಸರಿ'))

    if comfort_affirmed:
        with db() as con:
            con.execute("UPDATE call_records SET comfort_consent_granted=1, updated_at=? WHERE id=?", (now(), call_id))
        start_prompt = "ತುಂಬಾ ಸಂತೋಷ. ನಿಮ್ಮ ಚೇತರಿಕೆ ಹೇಗೆ ಸಾಗುತ್ತಿದೆ? ನೀವು ಹೇಗೆ ಅನುಭವಿಸುತ್ತಿದ್ದೀರಿ?" if lang.startswith('kn') else "Wonderful. How has your postpartum recovery been feeling today? Are you resting well?"
        twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="{'kn-IN' if lang.startswith('kn') else 'en-IN'}">{start_prompt}</Say>
</Response>"""
        return Response(content=twiml, media_type='application/xml')

    with db() as con:
        con.execute("UPDATE call_records SET comfort_consent_granted=0, notes='Comfort consent declined or postponed', updated_at=? WHERE id=?", (now(), call_id))
    close_prompt = "ಖಂಡಿತ, ಸಮಸ್ಯೆ ಇಲ್ಲ. ನಿಮಗೆ ಆರಾಮವಾದಾಗ ನಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸಿ. ಕಾಳಜಿ ವಹಿಸಿ." if lang.startswith('kn') else "Understood. Please rest and reach out whenever it is convenient for you. Take care."
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say language="{'kn-IN' if lang.startswith('kn') else 'en-IN'}">{close_prompt}</Say>
    <Hangup/>
</Response>"""
    return Response(content=twiml, media_type='application/xml')

@app.post('/api/telephony/webhook/status')
async def telephony_status_webhook(request: Request, call_id: str = ''):
    data = {}
    try:
        content_type = request.headers.get('content-type', '')
        if 'application/json' in content_type:
            data = await request.json()
        else:
            form = await request.form()
            data = dict(form)
    except Exception:
        pass
    _verify_telephony_webhook(request, data if 'application/json' not in request.headers.get('content-type', '') else None)

    provider_status = data.get('CallStatus') or data.get('Status') or data.get('status') or 'in-progress'
    duration = int(data.get('CallDuration') or data.get('Duration') or 0)
    error_code = data.get('ErrorCode') or ''
    error_msg = data.get('ErrorMessage') or ''
    cid = call_id or data.get('CallSid') or data.get('Sid') or ''

    res = handle_call_status_update(cid, provider_status, duration_sec=duration, error_code=error_code, error_msg=error_msg)
    return res


@app.websocket('/ws/telephony/exotel/media')
async def exotel_media_websocket(ws: WebSocket):
    from .telephony_media import handle_exotel_media_ws
    await handle_exotel_media_ws(ws)


from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

DIST = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
if (DIST / 'index.html').exists():
    app.mount('/assets', StaticFiles(directory=DIST / 'assets'), name='assets')

    @app.get('/{full_path:path}', include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith(('api/', 'ws/')):
            raise HTTPException(404)
        f = (DIST / full_path).resolve()
        if full_path and f.is_file() and DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / 'index.html')

