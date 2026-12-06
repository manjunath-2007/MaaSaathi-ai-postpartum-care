"""Human-verified staff onboarding, database-backed credentials, least-privilege access."""
from __future__ import annotations
import os
import secrets
from fastapi import APIRouter,HTTPException,Request
from pydantic import BaseModel,Field
from .core import (db,one,rows,now,date_after,new_id,digest,actor,audit,password_hash,permissions,
                   has_consent,seal_text,unseal_text,blocked_for_deletion,normalize_indian_mobile,session_payload)

router=APIRouter(prefix='/api',tags=['staff'])
ROLES={'health_worker','clinician','lactation_professional','care_coordinator'}
ROLE_MAPPING={'Postpartum nurse':'clinician','Psychologist / counsellor':'clinician',
 'Lactation specialist':'lactation_professional','Care coordinator':'care_coordinator',
 'ASHA / community health worker':'health_worker'}

class Apply(BaseModel):
    role:str
    area:str=Field(min_length=2,max_length=250)
    availability:str=''
    consent:bool
    full_name:str=Field(min_length=2,max_length=120)
    email:str=Field(min_length=3,max_length=254)
    organization:str=Field(min_length=2,max_length=200)
    registration_body:str=Field(min_length=2,max_length=200)
    registration_number:str=Field(min_length=2,max_length=120)

@router.post('/professionals/applications')
def apply_staff(body:Apply,request:Request):
    if not body.consent:raise HTTPException(422,'Application consent required')
    role=ROLE_MAPPING.get(body.role,body.role)
    if role not in ROLES:raise HTTPException(422,'Unknown professional role')
    if '@' not in body.email or '.' not in body.email.split('@')[-1]:raise HTTPException(422,'Enter a valid work email')
    eid=body.email.strip().lower()
    with db() as con:
        exists=one(con,"SELECT id FROM staff_applications WHERE email=? AND status='PENDING_REVIEW'",(eid,))
        if exists: return {'id':exists['id'],'status':'PENDING_REVIEW','demo_only':False}
        application_id=new_id('APPLICATION')
        con.execute('''INSERT INTO staff_applications(id,full_name,email,requested_role,organization,service_area,registration_body,
         registration_number,availability,status,is_synthetic,created_at) VALUES(?,?,?,?,?,?,?,?,?,'PENDING_REVIEW',0,?)''',
         (application_id,body.full_name,eid,role,body.organization,body.area,body.registration_body,body.registration_number,
          body.availability,now()))
        audit(con,None,'staff.application.submitted','application',application_id)
    return {'id':application_id,'status':'PENDING_REVIEW','demo_only':False}

@router.get('/admin/staff/applications')
def applications(request:Request,status:str='PENDING_REVIEW'):
    actor(request,permission='staff.applications.review')
    if status not in ('PENDING_REVIEW','APPROVED','REJECTED','ALL'):raise HTTPException(422,'Unknown status')
    with db() as con:
        result=rows(con,'SELECT * FROM staff_applications WHERE is_synthetic=0 '+('' if status=='ALL' else 'AND status=? ')+'ORDER BY created_at DESC',
            () if status=='ALL' else (status,))
        return [dict(r) for r in result]

class Reason(BaseModel):
    reason:str=''

@router.post('/admin/staff/applications/{application_id}/approve')
def approve_application(application_id:str,body:Reason,request:Request):
    u=actor(request,permission='staff.applications.review')
    with db() as con:
        a=one(con,'SELECT * FROM staff_applications WHERE id=? AND status=? AND is_synthetic=0',(application_id,'PENDING_REVIEW'))
        if not a:raise HTTPException(404,'Pending application not found')
        if one(con,'SELECT id FROM staff_accounts WHERE email=?',(a['email'],)):
            raise HTTPException(409,'Staff account already exists')
        account_id=new_id('STAFF')
        con.execute("UPDATE staff_applications SET status='APPROVED',reviewer_id=?,decision_reason=?,decided_at=? WHERE id=?",
          (u['user_id'],body.reason[:500],now(),application_id))
        con.execute('''INSERT INTO staff_accounts(id,email,role,status,created_via,application_id,is_synthetic,approved_by,approved_at,created_at,updated_at)
         VALUES(?,?,?,'invited','application',?,0,?,?,?,?)''',(account_id,a['email'],a['requested_role'],application_id,u['user_id'],now(),now(),now()))
        token=secrets.token_urlsafe(42)
        con.execute('INSERT INTO staff_invitations(id,staff_account_id,token_hash,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)',
          (new_id('INVITE'),account_id,digest(token),u['user_id'],now(),date_after(days=7)))
        audit(con,u,'staff.application.approved','application',application_id)
    return {'status':'invited','staff_account_id':account_id,
      'accept_url':os.getenv('FRONTEND_BASE_URL','http://127.0.0.1:3000').rstrip('/')+'/staff/accept#token='+token}

@router.post('/admin/staff/applications/{application_id}/reject')
def reject_application(application_id:str,body:Reason,request:Request):
    u=actor(request,permission='staff.applications.review')
    if not body.reason.strip():raise HTTPException(422,'A rejection reason is required')
    with db() as con:
        updated=con.execute("UPDATE staff_applications SET status='REJECTED',reviewer_id=?,decision_reason=?,decided_at=? WHERE id=? AND status='PENDING_REVIEW'",
          (u['user_id'],body.reason[:500],now(),application_id))
        if not updated.rowcount:raise HTTPException(404,'Pending application not found')
        audit(con,u,'staff.application.rejected','application',application_id)
    return {'status':'REJECTED'}

@router.get('/admin/staff/accounts')
def accounts(request:Request):
    actor(request,permission='staff.manage')
    with db() as con:
        return [{'id':r['id'],'email':r['email'],'role':r['role'],'status':r['status'],
            'created_via':r['created_via'],'linked':bool(r['user_id']),
            'status_reason':r['status_reason'],'approved_at':r['approved_at'],
            'created_at':r['created_at'],'updated_at':r['updated_at'],'is_synthetic':False}
          for r in rows(con,'SELECT * FROM staff_accounts WHERE is_synthetic=0 ORDER BY created_at DESC')]

class Invite(BaseModel):
    email:str
    role:str

@router.post('/admin/staff/invitations')
def invite(body:Invite,request:Request):
    u=actor(request,permission='staff.invite')
    if body.role not in ROLES|{'admin','auditor'}:raise HTTPException(422,'Unknown role')
    email=body.email.lower().strip()
    if '@' not in email or len(email)>254:raise HTTPException(422,'Invalid email')
    token=secrets.token_urlsafe(42)
    with db() as con:
        if one(con,'SELECT id FROM auth_users WHERE email=? AND account_type=?',(email,'mother')):
            raise HTTPException(409,'Email already associated with a mother identity')
        staff=one(con,'SELECT * FROM staff_accounts WHERE email=?',(email,))
        if staff and staff['status'] in ('suspended','revoked'):raise HTTPException(403,'Suspended/revoked staff cannot be reinvited')
        if staff and staff['status']=='approved':raise HTTPException(409,'Staff account already approved')
        staff_id=staff['id'] if staff else new_id('STAFF')
        if not staff:
            con.execute('''INSERT INTO staff_accounts(id,email,role,status,created_via,is_synthetic,created_at,updated_at)
              VALUES(?,?,?,'invited','invitation',0,?,?)''',(staff_id,email,body.role,now(),now()))
        con.execute('INSERT INTO staff_invitations(id,staff_account_id,token_hash,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)',
          (new_id('INVITE'),staff_id,digest(token),u['user_id'],now(),date_after(days=7)))
        audit(con,u,'staff.invited','staff',staff_id)
    return {'invitation_id':staff_id,'staff_account_id':staff_id,'status':'invited','expires_at':date_after(days=7),
      'accept_url':os.getenv('FRONTEND_BASE_URL','http://127.0.0.1:3000').rstrip('/')+'/staff/accept#token='+token}

class AcceptInvitation(BaseModel):
    token:str=Field(min_length=20,max_length=250)
    password:str=Field(min_length=14,max_length=512)

@router.post('/staff/invitations/accept')
def accept_invitation(body:AcceptInvitation,request:Request):
    with db() as con:
        inv=one(con,'''SELECT i.*,s.email,s.role,s.status,s.user_id FROM staff_invitations i
                JOIN staff_accounts s ON s.id=i.staff_account_id
                WHERE i.token_hash=? AND i.expires_at>? AND i.accepted_at IS NULL AND i.revoked_at IS NULL''',
                (digest(body.token),now()))
        if not inv or inv['status'] not in ('invited','pending_review'):
            raise HTTPException(404,'Invitation not found or expired')
        from .core import password_hash
        hashed=password_hash(body.password)
        uid=inv['user_id'] or new_id('STAFFUSER')
        if not inv['user_id']:
            con.execute('INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                (uid,'staff:'+new_id('IDENTITY'),inv['email'],inv['email'],'staff',now(),now()))
        con.execute("UPDATE staff_accounts SET user_id=?,status='pending_review',updated_at=? WHERE id=?",(uid,now(),inv['staff_account_id']))
        con.execute('INSERT INTO staff_password_credentials(email,password_hash,updated_at) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash,updated_at=excluded.updated_at',
           (inv['email'],hashed,now()))
        con.execute('UPDATE staff_invitations SET accepted_at=?,accepted_by=? WHERE id=?',(now(),uid,inv['id']))
        audit(con,None,'staff.invitation.accepted','staff',inv['staff_account_id'])
    return {'staff_account_id':inv['staff_account_id'],'status':'pending_review'}

@router.post('/admin/staff/accounts/{staff_id}/{action}')
def change_staff_status(staff_id:str,action:str,body:Reason,request:Request):
    u=actor(request,permission='staff.manage')
    states={'approve':'approved','suspend':'suspended','reinstate':'approved','revoke':'revoked'}
    if action not in states:raise HTTPException(404,'Unknown staff action')
    if action in ('suspend','revoke') and not body.reason.strip():raise HTTPException(422,'Reason is required')
    with db() as con:
        staff=one(con,'SELECT * FROM staff_accounts WHERE id=?',(staff_id,))
        if not staff:raise HTTPException(404,'Staff account not found')
        if staff['user_id']==u['user_id']:raise HTTPException(403,'Cannot change your own staff status')
        if action=='approve' and not staff['user_id']:raise HTTPException(409,'Staff must accept invitation and set password before approval')
        if staff['status']=='revoked':raise HTTPException(409,'Revoked staff cannot be reinstated')
        if states[action]=='approved' and not one(con,'SELECT 1 FROM staff_password_credentials WHERE email=?',(staff['email'],)):
            raise HTTPException(409,'No staff password has been provisioned')
        con.execute('UPDATE staff_accounts SET status=?,status_reason=?,approved_by=?,approved_at=?,updated_at=? WHERE id=?',
                    (states[action],body.reason[:200],u['user_id'],now() if states[action]=='approved' else staff['approved_at'],now(),staff_id))
        revoked=0
        if staff['user_id']:
            result=con.execute('UPDATE auth_sessions SET revoked_at=?,revoked_reason=? WHERE user_id=? AND revoked_at IS NULL',
                               (now(),'staff_status_changed',staff['user_id']))
            revoked=result.rowcount
        audit(con,u,'staff.status.'+action,'staff',staff_id)
    return {'status':states[action],'sessions_revoked':revoked}

@router.post('/admin/staff/accounts/{staff_id}/role')
def change_role(staff_id:str,body:dict,request:Request):
    u=actor(request,permission='staff.manage')
    new_role=body.get('role','')
    if new_role not in ROLES|{'admin','auditor'}:raise HTTPException(422,'Invalid role')
    with db() as con:
        staff=one(con,'SELECT * FROM staff_accounts WHERE id=?',(staff_id,))
        if not staff:raise HTTPException(404,'Staff account not found')
        if staff['user_id']==u['user_id']:raise HTTPException(403,'Cannot change your own role')
        con.execute('UPDATE staff_accounts SET role=?,updated_at=? WHERE id=?',(new_role,now(),staff_id))
        if staff['user_id']:con.execute('UPDATE auth_sessions SET revoked_at=?,revoked_reason=? WHERE user_id=? AND revoked_at IS NULL',(now(),'role_changed',staff['user_id']))
        audit(con,u,'staff.role.changed','staff',staff_id)
    return {'role':new_role}

@router.post('/admin/staff/accounts/{staff_id}/revoke-sessions')
def revoke_staff_sessions(staff_id:str,request:Request):
    u=actor(request,permission='staff.manage')
    with db() as con:
        staff=one(con,'SELECT user_id FROM staff_accounts WHERE id=?',(staff_id,))
        if not staff:raise HTTPException(404,'Staff account not found')
        changed=con.execute('UPDATE auth_sessions SET revoked_at=?,revoked_reason=? WHERE user_id=? AND revoked_at IS NULL',
                  (now(),'admin_revocation',staff['user_id'])) if staff['user_id'] else None
        audit(con,u,'staff.sessions.revoked','staff',staff_id)
        return {'sessions_revoked':changed.rowcount if changed else 0}

@router.get('/admin/audit')
def read_audit(request:Request,limit:int=50):
    u=actor(request,permission='audit.read')
    with db() as con:
        return [dict(r) for r in rows(con,'SELECT id,occurred_at,actor_user_id,actor_role,action,target_type,target_id,outcome,detail FROM audit_log ORDER BY id DESC LIMIT ?', (max(1,min(limit,200)),))]

class Enrol(BaseModel):
    reference:str=Field(min_length=2,max_length=250)
    language:str
    contact_method:str
    consent:bool

@router.post('/health-workers/enrolments')
def worker_enrolment(body:Enrol,request:Request):
    u=actor(request,permission='enrolment.create')
    if not body.consent:raise HTTPException(422,'Consent is required')
    if body.language not in ('en','kn') or body.contact_method not in ('personal_phone','shared_phone','none'):
        raise HTTPException(422,'Invalid input')
    # This is a real assisted-enrolment REQUEST, not a verified patient account.
    from .core import seal_text
    record_id=new_id('ENROL')
    with db() as con:
        con.execute('INSERT INTO worker_enrolments VALUES(?,?,?,?,?,?,?)',
          (record_id,u['staff_account_id'],seal_text(body.reference,associated='enrol:'+record_id),body.language,
           body.contact_method,'PENDING_VERIFICATION',now()))
        audit(con,u,'enrolment.requested','enrolment',record_id)
    return {'id':record_id,'status':'PENDING_VERIFICATION','demo_only':False}


# =========================================================================
# PROMPT 01: UNIFIED PATIENT ACCESS, IDENTITY, WORKER-ASSISTED REGISTRATION,
# EPISODES, RBAC, SEARCH, ASSIGNMENT & ACCOUNT CLAIMING
# =========================================================================

class WorkerRegisterPatient(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    age: int | None = Field(default=None, ge=10, le=120)
    dob: str | None = None
    clinic_facility_id: str = ''
    preferred_language: str = 'en'
    contact_method: str = 'none'
    contact_phone: str = ''
    alt_phone: str = ''
    contact_ownership: str = ''
    contact_person_name: str = ''
    contact_person_relationship: str = ''
    contact_person_purpose: str = ''
    preferred_contact_time: str = 'morning'
    locality: str = ''
    consent_basis: str = 'in_person_verbal'
    consent_granted: bool = True
    followup_method: str = 'worker_visit'
    privacy_preferences: dict = {}
    delivery_date: str | None = None
    episode_type: str = 'postpartum'
    facility_name: str = ''


class PatientContactUpdate(BaseModel):
    contact_method: str
    contact_phone: str = ''
    alt_phone: str = ''
    contact_ownership: str = ''
    contact_person_name: str = ''
    contact_person_relationship: str = ''
    contact_person_purpose: str = ''
    preferred_contact_time: str = 'morning'
    locality: str = ''


class StaffContactUpdate(BaseModel):
    full_name: str = ''
    locality: str = ''
    availability_status: str = 'available'
    work_phone: str = ''


class AssistedSessionStart(BaseModel):
    language: str = 'en-IN'
    maternal_consent_confirmed: bool = False
    maternal_identity_confirmed: bool = False


class AssistedConsentInput(BaseModel):
    granted: bool


class SixMonthScheduleInput(BaseModel):
    language: str = 'en'
    preferred_hour: int = Field(default=10, ge=8, le=20)
    frequency: str = 'standard'
    timezone_name: str = 'Asia/Kolkata'
    replace_existing: bool = True


class BrowserCallCompleteInput(BaseModel):
    session_id: str | None = None
    notes: str = ''


class PatientAssignWorker(BaseModel):
    staff_account_id: str


class PatientRevokeAssignment(BaseModel):
    reason: str = Field(min_length=1, max_length=250)


class PatientClaimAccount(BaseModel):
    claim_token: str = Field(min_length=10, max_length=128)


class AddEpisodeInput(BaseModel):
    episode_type: str = 'postpartum'
    delivery_date: str | None = None
    facility_name: str = ''
    notes: str = ''


def _patient_response_dict(p: dict, episodes: list[dict], assigned_worker: dict | None = None) -> dict:
    phone_decrypted = ''
    if p.get('contact_phone_sealed'):
        try:
            phone_decrypted = unseal_text(p['contact_phone_sealed'], associated='patient-phone:' + p['id'])
        except Exception:
            phone_decrypted = ''
    alt_phone_decrypted = ''
    if p.get('alt_phone_sealed'):
        try:
            alt_phone_decrypted = unseal_text(p['alt_phone_sealed'], associated='patient-alt-phone:' + p['id'])
        except Exception:
            alt_phone_decrypted = ''
    import json
    privacy_prefs = {}
    if p.get('privacy_preferences_json'):
        try:
            privacy_prefs = json.loads(p['privacy_preferences_json'])
        except Exception:
            privacy_prefs = {}
    return {
        'id': p['id'],
        'full_name': p['full_name'],
        'age': p['age'],
        'dob': p['dob'],
        'clinic_facility_id': p['clinic_facility_id'],
        'preferred_language': p['preferred_language'],
        'contact_method': p['contact_method'],
        'contact_phone': phone_decrypted,
        'alt_phone': alt_phone_decrypted,
        'contact_ownership': p.get('contact_ownership') or 'personal',
        'contact_person_name': p.get('contact_person_name') or '',
        'contact_person_relationship': p.get('contact_person_relationship') or '',
        'contact_person_purpose': p.get('contact_person_purpose') or '',
        'preferred_contact_time': p.get('preferred_contact_time') or 'morning',
        'phone_verification_status': p.get('phone_verification_status') or ('user_provided' if phone_decrypted else 'unverified'),
        'locality': p.get('locality') or '',
        'consent_basis': p['consent_basis'],
        'followup_method': p['followup_method'],
        'privacy_preferences': privacy_prefs,
        'claimed': bool(p['claimed_user_id']),
        'claimed_at': p['claimed_at'],
        'registered_by_staff_id': p['registered_by_staff_id'],
        'assigned_worker': assigned_worker,
        'episodes': episodes,
        'created_at': p['created_at'],
        'updated_at': p['updated_at']
    }


def _verify_worker_patient_access(con, u: dict, patient_id: str) -> dict:
    pat = one(con, 'SELECT * FROM patients WHERE id=? AND is_synthetic=0', (patient_id,))
    if not pat:
        raise HTTPException(404, 'Patient record not found')
    user_perms = set(permissions(u))
    if 'case.read.all' in user_perms:
        return dict(pat)
    # Check if patient is directly assigned to this staff account
    pwa = one(con, 'SELECT 1 FROM patient_worker_assignments WHERE patient_id=? AND staff_account_id=? AND ended_at IS NULL',
              (patient_id, u['staff_account_id']))
    if pwa:
        return dict(pat)
    # Only fall back to registering staff if no assignment records exist yet (reassignment/revocation revokes access immediately)
    has_any_assignment = one(con, 'SELECT 1 FROM patient_worker_assignments WHERE patient_id=? LIMIT 1', (patient_id,))
    if not has_any_assignment and pat['registered_by_staff_id'] == u['staff_account_id']:
        return dict(pat)
    raise HTTPException(403, 'Access denied: patient is not assigned to you')


@router.post('/worker/patients')
def worker_register_patient(body: WorkerRegisterPatient, request: Request):
    u = actor(request, permission='enrolment.create')
    if not body.consent_granted:
        raise HTTPException(422, 'Consent is required for patient registration')
    if body.preferred_language not in ('en', 'kn'):
        raise HTTPException(422, 'Supported languages are en or kn')
    if body.contact_method not in ('personal_phone', 'shared_phone', 'none', 'contact_person'):
        raise HTTPException(422, 'Invalid contact method')
    if body.consent_basis not in ('in_person_verbal', 'written_form', 'digital_self'):
        raise HTTPException(422, 'Invalid consent basis')
    if body.followup_method not in ('worker_visit', 'phone_call', 'self_service'):
        raise HTTPException(422, 'Invalid follow-up method')

    # If mother has no phone, ensure follow-up method reflects worker visit, not fabricated outbound calls
    followup = body.followup_method
    if body.contact_method == 'none':
        followup = 'worker_visit'

    clean_name = body.full_name.strip()
    if not clean_name:
        raise HTTPException(422, 'Patient name cannot be empty')

    import json
    try:
        norm_phone = normalize_indian_mobile(body.contact_phone)
        norm_alt = normalize_indian_mobile(body.alt_phone)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    ownership = body.contact_ownership.strip() or {
        'personal_phone': 'personal',
        'shared_phone': 'shared_family',
        'contact_person': 'trusted_person',
        'none': 'none',
    }.get(body.contact_method, 'personal')
    pref_time = body.preferred_contact_time if body.preferred_contact_time in ('morning', 'afternoon', 'evening', 'anytime') else 'morning'
    verif_status = 'user_provided' if norm_phone else 'unverified'

    pat_id = new_id('PATIENT')
    claim_token = secrets.token_urlsafe(32)
    claim_token_h = digest(claim_token)

    sealed_phone = seal_text(norm_phone, associated='patient-phone:' + pat_id) if norm_phone else ''
    sealed_alt = seal_text(norm_alt, associated='patient-alt-phone:' + pat_id) if norm_alt else ''

    with db() as con:
        con.execute('''INSERT INTO patients (
            id, full_name, age, dob, clinic_facility_id, preferred_language,
            contact_method, contact_phone_sealed, alt_phone_sealed, contact_ownership,
            contact_person_name, contact_person_relationship, contact_person_purpose,
            preferred_contact_time, phone_verification_status, locality,
            consent_basis, followup_method,
            privacy_preferences_json, claim_token_hash, registered_by_staff_id,
            is_synthetic, created_at, updated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)''',
        (pat_id, clean_name, body.age, body.dob, body.clinic_facility_id, body.preferred_language,
         body.contact_method, sealed_phone, sealed_alt, ownership,
         body.contact_person_name.strip()[:120], body.contact_person_relationship.strip()[:80],
         body.contact_person_purpose.strip()[:160], pref_time, verif_status, body.locality.strip()[:120],
         body.consent_basis, followup,
         json.dumps(body.privacy_preferences or {}), claim_token_h, u['staff_account_id'],
         now(), now()))

        # Automatically assign the registering worker to this patient
        con.execute('''INSERT INTO patient_worker_assignments (id, patient_id, staff_account_id, assigned_by, created_at)
            VALUES (?,?,?,?,?)''',
            (new_id('PWA'), pat_id, u['staff_account_id'], u['user_id'], now()))

        # If delivery_date provided, create initial episode
        episodes = []
        if body.delivery_date:
            ep_id = new_id('EPISODE')
            con.execute('''INSERT INTO pregnancy_episodes (id, patient_id, episode_type, delivery_date, facility_name, status, created_at, updated_at)
                VALUES (?,?,?,?,?,'active',?,?)''',
                (ep_id, pat_id, body.episode_type or 'postpartum', body.delivery_date, body.facility_name, now(), now()))
            episodes.append({'id': ep_id, 'episode_type': body.episode_type or 'postpartum', 'delivery_date': body.delivery_date, 'facility_name': body.facility_name, 'status': 'active'})

        audit(con, u, 'worker.patient.registered', 'patient', pat_id, detail='Consent basis: ' + body.consent_basis)

    return {
        'id': pat_id,
        'full_name': clean_name,
        'claim_token': claim_token,
        'followup_method': followup,
        'assigned_worker_id': u['staff_account_id'],
        'episodes': episodes,
        'demo_only': False
    }


@router.get('/worker/patients')
def list_worker_patients(request: Request, search: str = ''):
    u = actor(request)
    user_perms = set(permissions(u))
    if not ({'case.read.all', 'case.read.assigned', 'enrolment.create'} & user_perms):
        raise HTTPException(403, 'Permission denied')

    with db() as con:
        if 'case.read.all' in user_perms:
            sql = '''SELECT DISTINCT p.* FROM patients p WHERE p.is_synthetic=0 '''
            params = []
        else:
            sql = '''SELECT DISTINCT p.* FROM patients p
                     LEFT JOIN patient_worker_assignments pwa ON pwa.patient_id=p.id AND pwa.ended_at IS NULL
                     WHERE p.is_synthetic=0 AND (pwa.staff_account_id=? OR p.registered_by_staff_id=?) '''
            params = [u['staff_account_id'], u['staff_account_id']]

        if search.strip():
            # Safe patient search by exact prefix/id or exact case-insensitive name match to avoid leaking all records
            sql += ' AND (p.id=? OR p.full_name LIKE ? OR p.clinic_facility_id=?)'
            clean_search = search.strip()
            params.extend([clean_search, clean_search + '%', clean_search])

        sql += ' ORDER BY p.created_at DESC LIMIT 100'
        pat_rows = rows(con, sql, tuple(params))

        result = []
        for p in pat_rows:
            p_dict = dict(p)
            ep_rows = rows(con, 'SELECT * FROM pregnancy_episodes WHERE patient_id=? ORDER BY created_at DESC', (p['id'],))
            episodes = [dict(e) for e in ep_rows]
            active_pwa = one(con, '''SELECT pwa.*, s.email, s.role FROM patient_worker_assignments pwa
                                     JOIN staff_accounts s ON s.id=pwa.staff_account_id
                                     WHERE pwa.patient_id=? AND pwa.ended_at IS NULL''', (p['id'],))
            assigned_worker = dict(active_pwa) if active_pwa else None
            result.append(_patient_response_dict(p_dict, episodes, assigned_worker))

        audit(con, u, 'worker.patients.list', 'patient', detail=f'Count: {len(result)}')
        return result


@router.get('/worker/patients/{patient_id}')
def get_worker_patient_detail(patient_id: str, request: Request):
    u = actor(request)
    with db() as con:
        p_dict = _verify_worker_patient_access(con, u, patient_id)
        ep_rows = rows(con, 'SELECT * FROM pregnancy_episodes WHERE patient_id=? ORDER BY created_at DESC', (patient_id,))
        episodes = [dict(e) for e in ep_rows]
        active_pwa = one(con, '''SELECT pwa.*, s.email, s.role FROM patient_worker_assignments pwa
                                 JOIN staff_accounts s ON s.id=pwa.staff_account_id
                                 WHERE pwa.patient_id=? AND pwa.ended_at IS NULL''', (patient_id,))
        assigned_worker = dict(active_pwa) if active_pwa else None

        # Assignment history
        assign_history = rows(con, '''SELECT pwa.*, s.email, s.role FROM patient_worker_assignments pwa
                                      JOIN staff_accounts s ON s.id=pwa.staff_account_id
                                      WHERE pwa.patient_id=? ORDER BY pwa.created_at DESC''', (patient_id,))
        payload = _patient_response_dict(p_dict, episodes, assigned_worker)
        payload['assignment_history'] = [dict(a) for a in assign_history]

        # Scheduled follow-up tasks and worker visits
        checkin_rows = rows(con, 'SELECT * FROM scheduled_checkins WHERE patient_id=? ORDER BY scheduled_for DESC', (patient_id,))
        payload['scheduled_followups'] = [{
            'id': c['id'],
            'scheduled_for': c['scheduled_for'],
            'language': c['language'],
            'status': c['status'],
            'channel': c['channel'] if 'channel' in c.keys() and c['channel'] else 'personal_phone',
            'trusted_person_name': c['trusted_person_name'] if 'trusted_person_name' in c.keys() else None,
            'missed_count': c['missed_count'] if 'missed_count' in c.keys() and c['missed_count'] else 0,
            'notes': c['notes'] if 'notes' in c.keys() and c['notes'] else '',
            'created_at': c['created_at']
        } for c in checkin_rows]

        audit(con, u, 'worker.patient.read', 'patient', patient_id)
        return payload


@router.post('/worker/patients/{patient_id}/assign')
def assign_patient_worker(patient_id: str, body: PatientAssignWorker, request: Request):
    u = actor(request)
    user_perms = set(permissions(u))
    # Assign requires case.assign (coordinator/admin) or staff.manage
    if not ({'case.assign', 'staff.manage'} & user_perms):
        raise HTTPException(403, 'Permission denied: case.assign or staff.manage required')

    with db() as con:
        pat = one(con, 'SELECT * FROM patients WHERE id=? AND is_synthetic=0', (patient_id,))
        if not pat:
            raise HTTPException(404, 'Patient record not found')
        target_staff = one(con, "SELECT id, email, role, availability_status, max_active_patients FROM staff_accounts WHERE id=? AND status='approved' AND is_synthetic=0",
                           (body.staff_account_id,))
        if not target_staff:
            raise HTTPException(404, 'Approved target staff account not found')
        if target_staff['role'] not in ('health_worker', 'care_coordinator', 'clinician'):
            raise HTTPException(422, 'Selected staff role is not eligible for maternal outreach assignment')
        if (target_staff['availability_status'] if 'availability_status' in target_staff.keys() else 'available') == 'unavailable':
            raise HTTPException(422, 'Selected staff member is currently unavailable')

        current_active = one(con, 'SELECT id, staff_account_id FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL', (patient_id,))
        if current_active and current_active['staff_account_id'] == body.staff_account_id:
            return {'status': 'already_assigned', 'patient_id': patient_id, 'staff_account_id': body.staff_account_id}

        max_cap = target_staff['max_active_patients'] if 'max_active_patients' in target_staff.keys() and target_staff['max_active_patients'] else 30
        active_cnt = one(con, 'SELECT COUNT(*) AS cnt FROM patient_worker_assignments WHERE staff_account_id=? AND ended_at IS NULL', (body.staff_account_id,))['cnt']
        if active_cnt >= max_cap:
            raise HTTPException(409, 'Selected staff member has reached active caseload capacity')

        # End current active assignments
        con.execute('UPDATE patient_worker_assignments SET ended_at=?, revocation_reason="reassigned" WHERE patient_id=? AND ended_at IS NULL',
                    (now(), patient_id))
        # Insert new assignment
        new_assign_id = new_id('PWA')
        con.execute('''INSERT INTO patient_worker_assignments (id, patient_id, staff_account_id, assigned_by, created_at)
            VALUES (?,?,?,?,?)''',
            (new_assign_id, patient_id, body.staff_account_id, u['user_id'], now()))

        audit(con, u, 'patient.worker.assigned', 'patient', patient_id,
              detail=f'Assigned to staff {body.staff_account_id}')
        return {'status': 'assigned', 'patient_id': patient_id, 'staff_account_id': body.staff_account_id}


@router.post('/worker/patients/{patient_id}/revoke')
def revoke_patient_worker_assignment(patient_id: str, body: PatientRevokeAssignment, request: Request):
    u = actor(request)
    user_perms = set(permissions(u))
    if not ({'case.assign', 'staff.manage'} & user_perms):
        # A worker may also voluntarily step down from an assignment assigned to them
        is_self_assigned = False
        with db() as con:
            active = one(con, 'SELECT 1 FROM patient_worker_assignments WHERE patient_id=? AND staff_account_id=? AND ended_at IS NULL',
                         (patient_id, u['staff_account_id']))
            if active:
                is_self_assigned = True
        if not is_self_assigned:
            raise HTTPException(403, 'Permission denied to revoke assignment')

    with db() as con:
        pat = one(con, 'SELECT * FROM patients WHERE id=? AND is_synthetic=0', (patient_id,))
        if not pat:
            raise HTTPException(404, 'Patient record not found')

        updated = con.execute('''UPDATE patient_worker_assignments SET ended_at=?, revocation_reason=?
                       WHERE patient_id=? AND ended_at IS NULL''',
                    (now(), body.reason[:250], patient_id))
        if not updated.rowcount:
            raise HTTPException(409, 'No active worker assignment found to revoke')

        audit(con, u, 'patient.worker.revoked', 'patient', patient_id, detail=body.reason[:120])
        return {'status': 'revoked', 'patient_id': patient_id}


@router.post('/worker/patients/{patient_id}/consent/withdraw')
def withdraw_patient_consent(patient_id: str, body: PatientRevokeAssignment, request: Request):
    u = actor(request)
    with db() as con:
        _verify_worker_patient_access(con, u, patient_id)
        pat = one(con, 'SELECT * FROM patients WHERE id=? AND is_synthetic=0', (patient_id,))
        if not pat:
            raise HTTPException(404, 'Patient record not found')
        # Record consent revocation
        con.execute("UPDATE patients SET consent_basis='withdrawn', followup_method='withdrawn', updated_at=? WHERE id=?",
                    (now(), patient_id))
        # End worker assignments
        con.execute("UPDATE patient_worker_assignments SET ended_at=?, revocation_reason='consent_withdrawn' WHERE patient_id=? AND ended_at IS NULL",
                    (now(), patient_id))
        audit(con, u, 'patient.consent.withdrawn', 'patient', patient_id, detail=body.reason[:120])
        return {'status': 'withdrawn', 'patient_id': patient_id}


@router.post('/worker/patients/{patient_id}/episodes')
def add_patient_episode(patient_id: str, body: AddEpisodeInput, request: Request):
    u = actor(request)
    with db() as con:
        _verify_worker_patient_access(con, u, patient_id)
        ep_id = new_id('EPISODE')
        con.execute('''INSERT INTO pregnancy_episodes (id, patient_id, episode_type, delivery_date, facility_name, status, notes, created_at, updated_at)
            VALUES (?,?,?,?,?,'active',?,?,?)''',
            (ep_id, patient_id, body.episode_type, body.delivery_date, body.facility_name, body.notes[:500], now(), now()))
        audit(con, u, 'patient.episode.added', 'patient', patient_id, detail=f'Episode {ep_id}')
        return {'id': ep_id, 'patient_id': patient_id, 'episode_type': body.episode_type, 'delivery_date': body.delivery_date, 'status': 'active'}


@router.post('/patients/claim')
def claim_patient_account(body: PatientClaimAccount, request: Request):
    u = actor(request, mother=True)
    claim_hash = digest(body.claim_token.strip())
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        pat = one(con, 'SELECT * FROM patients WHERE claim_token_hash=? AND is_synthetic=0', (claim_hash,))
        if not pat:
            raise HTTPException(404, 'Invalid or expired claim token')
        if pat['claimed_user_id']:
            if pat['claimed_user_id'] == u['user_id']:
                return {'status': 'already_claimed', 'patient_id': pat['id'], 'message': 'Account already claimed by you'}
            raise HTTPException(409, 'This patient record has already been claimed by another account')

        # Link patient to the authenticated mother account
        con.execute('''UPDATE patients SET claimed_user_id=?, claimed_at=?, updated_at=?, claim_token_hash=NULL WHERE id=?''',
                    (u['user_id'], now(), now(), pat['id']))

        # Ensure mother_profiles is populated/synced with patient details and contact fields
        mp_phone = seal_text(unseal_text(pat['contact_phone_sealed'], associated='patient-phone:' + pat['id']), associated='mother-phone:' + u['user_id']) if pat['contact_phone_sealed'] else ''
        mp_alt = seal_text(unseal_text(pat['alt_phone_sealed'], associated='patient-alt-phone:' + pat['id']), associated='mother-alt-phone:' + u['user_id']) if 'alt_phone_sealed' in pat.keys() and pat['alt_phone_sealed'] else ''
        con.execute('''INSERT INTO mother_profiles(user_id, full_name, age, preferred_language, contact_method,
            phone_sealed, alt_phone_sealed, contact_ownership, preferred_contact_time, phone_verification_status, locality,
            is_synthetic, created_at, updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?,?) ON CONFLICT(user_id) DO UPDATE SET full_name=excluded.full_name, age=excluded.age,
            preferred_language=excluded.preferred_language, contact_method=excluded.contact_method,
            phone_sealed=excluded.phone_sealed, alt_phone_sealed=excluded.alt_phone_sealed,
            contact_ownership=excluded.contact_ownership, preferred_contact_time=excluded.preferred_contact_time,
            phone_verification_status=excluded.phone_verification_status, locality=excluded.locality, updated_at=excluded.updated_at''',
            (u['user_id'], pat['full_name'], pat['age'], pat['preferred_language'], pat['contact_method'],
             mp_phone, mp_alt,
             pat['contact_ownership'] if 'contact_ownership' in pat.keys() else 'personal',
             pat['preferred_contact_time'] if 'preferred_contact_time' in pat.keys() else 'morning',
             pat['phone_verification_status'] if 'phone_verification_status' in pat.keys() else 'user_provided',
             pat['locality'] if 'locality' in pat.keys() else '',
             now(), now()))

        # Sync latest active episode delivery date if available
        latest_ep = one(con, "SELECT delivery_date FROM pregnancy_episodes WHERE patient_id=? AND delivery_date IS NOT NULL ORDER BY created_at DESC LIMIT 1", (pat['id'],))
        if latest_ep and latest_ep['delivery_date']:
            con.execute('UPDATE mother_profiles SET delivery_date=? WHERE user_id=?', (latest_ep['delivery_date'], u['user_id']))

        audit(con, u, 'patient.account.claimed', 'patient', pat['id'], detail=f'Claimed by user {u["user_id"]}')
        return {'status': 'claimed', 'patient_id': pat['id'], 'full_name': pat['full_name']}


@router.patch('/worker/patients/{patient_id}/contact')
def update_patient_contact(patient_id: str, body: PatientContactUpdate, request: Request):
    u = actor(request)
    if body.contact_method not in ('personal_phone', 'shared_phone', 'none', 'contact_person'):
        raise HTTPException(422, 'Invalid contact method')
    try:
        norm_phone = normalize_indian_mobile(body.contact_phone)
        norm_alt = normalize_indian_mobile(body.alt_phone)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ownership = body.contact_ownership.strip() or {
        'personal_phone': 'personal',
        'shared_phone': 'shared_family',
        'contact_person': 'trusted_person',
        'none': 'none',
    }.get(body.contact_method, 'personal')
    pref_time = body.preferred_contact_time if body.preferred_contact_time in ('morning', 'afternoon', 'evening', 'anytime') else 'morning'
    verif_status = 'user_provided' if norm_phone else 'unverified'
    followup = 'worker_visit' if body.contact_method == 'none' else 'phone_call'
    sealed_phone = seal_text(norm_phone, associated='patient-phone:' + patient_id) if norm_phone else ''
    sealed_alt = seal_text(norm_alt, associated='patient-alt-phone:' + patient_id) if norm_alt else ''

    with db() as con:
        pat = _verify_worker_patient_access(con, u, patient_id)
        con.execute('''UPDATE patients SET contact_method=?, contact_phone_sealed=?, alt_phone_sealed=?,
            contact_ownership=?, contact_person_name=?, contact_person_relationship=?, contact_person_purpose=?,
            preferred_contact_time=?, phone_verification_status=?, locality=?, followup_method=?, updated_at=?
            WHERE id=?''',
            (body.contact_method, sealed_phone, sealed_alt, ownership,
             body.contact_person_name.strip()[:120], body.contact_person_relationship.strip()[:80],
             body.contact_person_purpose.strip()[:160], pref_time, verif_status, body.locality.strip()[:120],
             followup, now(), patient_id))
        if pat.get('claimed_user_id'):
            muid = pat['claimed_user_id']
            mp_phone = seal_text(norm_phone, associated='mother-phone:' + muid) if norm_phone else ''
            mp_alt = seal_text(norm_alt, associated='mother-alt-phone:' + muid) if norm_alt else ''
            con.execute('''UPDATE mother_profiles SET contact_method=?, phone_sealed=?, alt_phone_sealed=?,
                contact_ownership=?, preferred_contact_time=?, phone_verification_status=?, locality=?, updated_at=?
                WHERE user_id=?''',
                (body.contact_method, mp_phone, mp_alt, ownership, pref_time, verif_status, body.locality.strip()[:120], now(), muid))
        audit(con, u, 'patient.contact.updated', 'patient', patient_id, detail=f'method={body.contact_method}')
        return {'status': 'updated', 'patient_id': patient_id, 'contact_phone': norm_phone, 'alt_phone': norm_alt,
                'phone_verification_status': verif_status}


def _decrypt_staff_phone(staff_row: dict) -> str:
    sealed = staff_row.get('work_phone_sealed') or ''
    if not sealed:
        return ''
    try:
        return unseal_text(sealed, associated='staff-phone:' + staff_row['id'])
    except Exception:
        return ''


@router.get('/staff/me/contact')
def get_my_staff_contact(request: Request):
    u = actor(request)
    if u.get('account_type') != 'staff' or not u.get('staff_account_id'):
        raise HTTPException(403, 'Staff account required')
    with db() as con:
        s = one(con, 'SELECT id, email, role, full_name, locality, availability_status, work_phone_sealed FROM staff_accounts WHERE id=?',
                (u['staff_account_id'],))
        if not s:
            raise HTTPException(404, 'Staff account not found')
        sd = dict(s)
        return {'staff_account_id': sd['id'], 'email': sd['email'], 'role': sd['role'],
                'full_name': sd.get('full_name') or '', 'locality': sd.get('locality') or '',
                'availability_status': sd.get('availability_status') or 'available',
                'work_phone': _decrypt_staff_phone(sd)}


@router.put('/staff/me/contact')
def update_my_staff_contact(body: StaffContactUpdate, request: Request):
    u = actor(request)
    if u.get('account_type') != 'staff' or not u.get('staff_account_id'):
        raise HTTPException(403, 'Staff account required')
    if body.availability_status not in ('available', 'busy', 'unavailable'):
        raise HTTPException(422, 'Availability must be available, busy, or unavailable')
    try:
        norm_phone = normalize_indian_mobile(body.work_phone)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    sid = u['staff_account_id']
    sealed = seal_text(norm_phone, associated='staff-phone:' + sid) if norm_phone else ''
    with db() as con:
        con.execute('''UPDATE staff_accounts SET full_name=?, locality=?, availability_status=?, work_phone_sealed=?, updated_at=?
            WHERE id=?''',
            (body.full_name.strip()[:120], body.locality.strip()[:120], body.availability_status, sealed, now(), sid))
        audit(con, u, 'staff.contact.updated', 'staff', sid)
    return {'status': 'updated', 'staff_account_id': sid, 'work_phone': norm_phone,
            'locality': body.locality.strip()[:120], 'availability_status': body.availability_status}


@router.patch('/admin/staff/accounts/{staff_id}/contact')
def admin_update_staff_contact(staff_id: str, body: StaffContactUpdate, request: Request):
    u = actor(request)
    if not ({'staff.manage', 'case.assign'} & set(permissions(u))):
        raise HTTPException(403, 'Permission denied')
    if body.availability_status not in ('available', 'busy', 'unavailable'):
        raise HTTPException(422, 'Availability must be available, busy, or unavailable')
    try:
        norm_phone = normalize_indian_mobile(body.work_phone)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    sealed = seal_text(norm_phone, associated='staff-phone:' + staff_id) if norm_phone else ''
    with db() as con:
        s = one(con, 'SELECT id FROM staff_accounts WHERE id=? AND is_synthetic=0', (staff_id,))
        if not s:
            raise HTTPException(404, 'Staff account not found')
        con.execute('''UPDATE staff_accounts SET full_name=?, locality=?, availability_status=?, work_phone_sealed=?, updated_at=?
            WHERE id=?''',
            (body.full_name.strip()[:120], body.locality.strip()[:120], body.availability_status, sealed, now(), staff_id))
        audit(con, u, 'admin.staff.contact.updated', 'staff', staff_id)
    return {'status': 'updated', 'staff_account_id': staff_id, 'work_phone': norm_phone}


@router.get('/workers/eligible')
def list_eligible_workers(request: Request, search: str = '', locality: str = '', role: str = ''):
    u = session_payload(request)
    user_perms = set(permissions(u)) if u.get('account_type') == 'staff' else set()
    is_admin_or_coord = bool({'case.assign', 'staff.manage'} & user_perms)
    is_mother = u.get('account_type') == 'mother'
    if not is_admin_or_coord and not is_mother and not user_perms:
        raise HTTPException(403, 'Authentication required')

    with db() as con:
        assigned_staff_id = None
        mother_locality = locality.strip().lower()
        if is_mother:
            pat = one(con, 'SELECT id, locality FROM patients WHERE claimed_user_id=? AND is_synthetic=0', (u['user_id'],))
            if pat:
                if not mother_locality and pat['locality']:
                    mother_locality = pat['locality'].strip().lower()
                act = one(con, 'SELECT staff_account_id FROM patient_worker_assignments WHERE patient_id=? AND ended_at IS NULL', (pat['id'],))
                if act:
                    assigned_staff_id = act['staff_account_id']

        staff_rows = rows(con, '''SELECT s.id, s.email, s.role, s.full_name, s.locality, s.availability_status, s.work_phone_sealed, s.max_active_patients, u.display_name
            FROM staff_accounts s JOIN auth_users u ON u.id = s.user_id
            WHERE s.status='approved' AND s.is_synthetic=0 AND s.role IN ('health_worker', 'care_coordinator', 'clinician')
            ORDER BY s.role, s.email''')
        q = search.strip().lower()
        loc_q = locality.strip().lower() or (mother_locality if is_mother else '')
        out = []
        for sr in staff_rows:
            sd = dict(sr)
            if role and sd['role'] != role:
                continue
            if sd.get('availability_status') == 'unavailable':
                continue
            max_cap = sd.get('max_active_patients') or 30
            active_cnt = one(con, 'SELECT COUNT(*) AS cnt FROM patient_worker_assignments WHERE staff_account_id=? AND ended_at IS NULL', (sd['id'],))['cnt']
            if active_cnt >= max_cap:
                continue
            worker_loc = (sd.get('locality') or '').strip()
            # When mother's locality is missing, do not match locality-bound ASHA workers from other areas
            if is_mother and not loc_q and sd['role'] == 'health_worker' and worker_loc:
                continue
            # For mother-initiated selection when locality is known, restrict to matching locality
            if is_mother and loc_q and (not worker_loc or (loc_q not in worker_loc.lower() and worker_loc.lower() not in loc_q)):
                continue
            name = (sd.get('full_name') or sd.get('display_name') or sd['email']).strip()
            if q and q not in name.lower() and q not in worker_loc.lower() and q not in sd['role'].lower():
                continue
            can_see_phone = is_admin_or_coord or (assigned_staff_id == sd['id'])
            out.append({
                'id': sd['id'],
                'name': name,
                'role': sd['role'],
                'locality': worker_loc,
                'availability_status': sd.get('availability_status') or 'available',
                'active_patients_count': active_cnt,
                'max_active_patients': max_cap,
                'work_phone': _decrypt_staff_phone(sd) if can_see_phone else None,
                'is_assigned_to_me': assigned_staff_id == sd['id'],
            })
        return out


@router.post('/worker/patients/{patient_id}/assisted-consent')
def set_assisted_voice_consent(patient_id: str, body: AssistedConsentInput, request: Request):
    u = actor(request)
    with db() as con:
        _verify_worker_patient_access(con, u, patient_id)
        con.execute('UPDATE patients SET assisted_voice_consent=?, assisted_voice_consent_at=?, updated_at=? WHERE id=?',
                    (int(body.granted), now(), now(), patient_id))
        audit(con, u, 'patient.assisted_consent.updated', 'patient', patient_id, detail=f'granted={int(body.granted)}')
        return {'patient_id': patient_id, 'assisted_voice_consent': body.granted}


@router.post('/worker/patients/{patient_id}/assisted-sessions')
def start_assisted_voice_session(patient_id: str, body: AssistedSessionStart, request: Request):
    u = actor(request)
    if u.get('account_type') != 'staff' or not u.get('staff_account_id'):
        raise HTTPException(403, 'Approved staff account required')
    if body.language not in ('en-IN', 'kn-IN'):
        raise HTTPException(422, 'Unsupported language')
    if not body.maternal_consent_confirmed or not body.maternal_identity_confirmed:
        raise HTTPException(422, 'Maternal consent and identity confirmation are required before opening an assisted session')

    with db() as con:
        pat = _verify_worker_patient_access(con, u, patient_id)
        if pat.get('consent_basis') == 'withdrawn':
            raise HTTPException(403, 'Patient consent has been withdrawn')
        if pat.get('assisted_voice_consent', 1) == 0:
            raise HTTPException(403, 'Assisted voice session consent has been withdrawn or not granted')
        owner_uid = pat['claimed_user_id'] or u['user_id']
        sid = new_id('VOICE')
        greeting = (
            f"ನಮಸ್ಕಾರ {pat['full_name']}, ನಾನು ಮಾಸಾಥಿ. ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರ ಸಹಾಯದೊಂದಿಗೆ ಮಾತನಾಡಲು ಇದು ನಿಮಗೆ ಆರಾಮದಾಯಕವಾಗಿದೆಯೇ?"
            if body.language == 'kn-IN'
            else f"Hi {pat['full_name']}, I'm MaaSaathi. Are you comfortable talking right now during this visit?"
        )
        con.execute('''INSERT INTO sessions(id, synthetic_mother_id, owner_id, language, comfort_consent, patient_id, assisted_by_staff_id, is_synthetic, created_at, updated_at)
            VALUES(?,?,?,?,?,?,?,0,?,?)''',
            (sid, pat['id'], owner_uid, body.language, 'pending', pat['id'], u['staff_account_id'], now(), now()))
        con.execute('INSERT INTO messages(session_id, role, text, created_at) VALUES(?,?,?,?)',
                    (sid, 'assistant', seal_text(greeting, associated='message:' + sid), now()))
        audit(con, u, 'worker.assisted_session.started', 'patient', patient_id, detail=f'session={sid}')
    return {
        'session_id': sid,
        'patient_id': pat['id'],
        'patient_name': pat['full_name'],
        'language': body.language,
        'greeting': greeting,
        'assisted_session': True,
        'assisted_by_staff_id': u['staff_account_id'],
    }


@router.get('/worker/patients/{patient_id}/timeline')
def get_worker_patient_timeline(patient_id: str, request: Request):
    u = actor(request)
    with db() as con:
        _verify_worker_patient_access(con, u, patient_id)
        from .timeline import build_patient_timeline
        return build_patient_timeline(con, patient_id)


@router.post('/worker/patients/{patient_id}/schedule-six-months')
def worker_schedule_six_months(patient_id: str, body: SixMonthScheduleInput, request: Request):
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    u = actor(request)
    if body.language not in ('en', 'kn'):
        raise HTTPException(422, 'Invalid language')
    try:
        tz = ZoneInfo(body.timezone_name)
    except Exception:
        if body.timezone_name in ('Asia/Kolkata', 'Asia/Calcutta'):
            tz = timezone(timedelta(hours=5, minutes=30))
        else:
            raise HTTPException(422, 'Invalid timezone')
    freq_map = {
        'daily': [d for d in range(1, 181, 1)],
        'every_2_days': [d for d in range(2, 181, 2)],
        'every_3_days': [d for d in range(3, 181, 3)],
        'weekly': [d for d in range(7, 181, 7)],
        'biweekly': [d for d in range(14, 181, 14)],
        'monthly': [30, 60, 90, 120, 150, 180],
        'standard': [7, 14, 30, 60, 90, 120, 150, 180],
    }
    if body.frequency not in freq_map:
        raise HTTPException(422, 'Frequency must be standard, daily, every_2_days, every_3_days, weekly, biweekly, or monthly')
    offsets_days = freq_map[body.frequency]
    with db() as con:
        pat = _verify_worker_patient_access(con, u, patient_id)
        if pat.get('consent_basis') == 'withdrawn':
            raise HTTPException(403, 'Patient consent has been withdrawn')
        existing = rows(con, "SELECT id, scheduled_for, channel FROM scheduled_checkins WHERE patient_id=? AND status='SCHEDULED' AND notes LIKE '6-month%' ORDER BY scheduled_for ASC", (patient_id,))
        if existing and not body.replace_existing:
            return {'patient_id': patient_id, 'scheduled': [{'id': r['id'], 'scheduledFor': r['scheduled_for'], 'channel': r['channel']} for r in existing], 'deduplicated': True}
        if existing and body.replace_existing:
            con.execute("UPDATE scheduled_checkins SET status='SUPERSEDED', updated_at=? WHERE patient_id=? AND status='SCHEDULED' AND notes LIKE '6-month%'", (now(), patient_id))

        ep = one(con, "SELECT id, delivery_date FROM pregnancy_episodes WHERE patient_id=? AND status='active' ORDER BY created_at DESC LIMIT 1", (patient_id,))
        now_utc = datetime.now(timezone.utc)
        anchor_local = now_utc.astimezone(tz)
        if ep and ep['delivery_date']:
            try:
                anchor_local = datetime.fromisoformat(ep['delivery_date']).replace(tzinfo=tz)
            except Exception:
                anchor_local = now_utc.astimezone(tz)
        channel = 'worker_visit' if pat.get('contact_method') == 'none' else 'browser_checkin'
        created = []
        for idx, d in enumerate(offsets_days, start=1):
            local_dt = (anchor_local + timedelta(days=d)).replace(hour=body.preferred_hour, minute=0, second=0, microsecond=0)
            target_utc = local_dt.astimezone(timezone.utc)
            if target_utc <= now_utc:
                continue
            chk_id = new_id('CHECKIN')
            con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, missed_count, notes, updated_at)
                VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, ?, 0, ?, ?)''',
                (chk_id, pat.get('claimed_user_id') or u['user_id'], target_utc.isoformat(), body.language, now(), patient_id, ep['id'] if ep else None,
                 channel, f'6-month {body.frequency} postpartum outreach milestone #{idx} (Day {d})', now()))
            created.append({'id': chk_id, 'scheduledFor': target_utc.isoformat(), 'channel': channel, 'milestoneDay': d})
        if not created:
            for idx, d in enumerate([7, 30, 60, 90, 120, 150, 180], start=1):
                local_dt = (now_utc.astimezone(tz) + timedelta(days=d)).replace(hour=body.preferred_hour, minute=0, second=0, microsecond=0)
                target_utc = local_dt.astimezone(timezone.utc)
                chk_id = new_id('CHECKIN')
                con.execute('''INSERT INTO scheduled_checkins (id, mother_user_id, scheduled_for, language, status, created_at, patient_id, episode_id, channel, missed_count, notes, updated_at)
                    VALUES (?, ?, ?, ?, 'SCHEDULED', ?, ?, ?, ?, 0, ?, ?)''',
                    (chk_id, pat.get('claimed_user_id') or u['user_id'], target_utc.isoformat(), body.language, now(), patient_id, ep['id'] if ep else None,
                     channel, f'6-month {body.frequency} postpartum outreach milestone #{idx} (Day {d})', now()))
                created.append({'id': chk_id, 'scheduledFor': target_utc.isoformat(), 'channel': channel, 'milestoneDay': d})
        audit(con, u, 'worker.schedule_six_months', 'patient', patient_id, detail=f'freq={body.frequency},count={len(created)}')
        return {'patient_id': patient_id, 'scheduled': created, 'frequency': body.frequency, 'timezone': body.timezone_name}


@router.get('/worker/browser-calls/due')
def worker_due_browser_calls(request: Request):
    from datetime import datetime, timezone
    u = actor(request)
    if u.get('account_type') != 'staff' or not u.get('staff_account_id'):
        raise HTTPException(403, 'Approved staff account required')
    now_iso = datetime.now(timezone.utc).isoformat()
    with db() as con:
        rows_due = rows(con, '''SELECT c.*, p.full_name, p.preferred_language AS pat_lang
            FROM scheduled_checkins c
            JOIN patients p ON p.id = c.patient_id
            JOIN patient_worker_assignments a ON a.patient_id = p.id AND a.ended_at IS NULL
            WHERE a.staff_account_id=? AND c.status='SCHEDULED' AND p.is_synthetic=0
            ORDER BY c.scheduled_for ASC LIMIT 50''', (u['staff_account_id'],))
        return [{
            'id': r['id'], 'patient_id': r['patient_id'], 'patient_name': r['full_name'],
            'scheduledFor': r['scheduled_for'], 'language': r['language'], 'channel': r['channel'],
            'status': r['status'], 'notes': r['notes'] or '',
            'isDue': r['scheduled_for'] <= now_iso,
            'isOverdue': r['scheduled_for'] < now_iso,
        } for r in rows_due]


@router.post('/worker/browser-calls/{checkin_id}/complete')
def worker_complete_browser_call(checkin_id: str, body: BrowserCallCompleteInput, request: Request):
    u = actor(request)
    with db() as con:
        chk = one(con, 'SELECT * FROM scheduled_checkins WHERE id=?', (checkin_id,))
        if not chk or not chk['patient_id']:
            raise HTTPException(404, 'Scheduled check-in not found')
        _verify_worker_patient_access(con, u, chk['patient_id'])
        has_valid_session = False
        if body.session_id:
            sess = one(con, 'SELECT id, comfort_consent FROM sessions WHERE id=? AND patient_id=?', (body.session_id, chk['patient_id']))
            if sess:
                mother_cnt = one(con, "SELECT COUNT(*) AS cnt FROM messages WHERE session_id=? AND role='mother'", (body.session_id,))['cnt']
                assistant_cnt = one(con, "SELECT COUNT(*) AS cnt FROM messages WHERE session_id=? AND role='assistant'", (body.session_id,))['cnt']
                has_valid_session = (sess['comfort_consent'] == 'granted' and mother_cnt >= 2 and assistant_cnt >= 2)
        if not has_valid_session and len(body.notes.strip()) < 5:
            raise HTTPException(422, 'Provide a meaningful assisted session (at least 2 mother turns after consent) or a documented follow-up outcome note')
        outcome = 'meaningful_participation' if has_valid_session else 'human_followup_completed'
        note = body.notes.strip()[:200] or f'Completed via assisted browser voice session {body.session_id}'
        con.execute("UPDATE scheduled_checkins SET status='COMPLETED', outcome=?, notes=?, updated_at=? WHERE id=?", (outcome, note, now(), checkin_id))
        audit(con, u, 'worker.browser_call.completed', 'checkin', checkin_id, detail=f'outcome={outcome}')
        return {'id': checkin_id, 'status': 'COMPLETED', 'outcome': outcome, 'session_id': body.session_id}

