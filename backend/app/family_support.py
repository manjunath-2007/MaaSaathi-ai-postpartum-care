"""Prompt 16: Consent-Based Husband Integration (Family Support) & Curated Postpartum Wellness Video Library."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import os
import re
import secrets
import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .core import (
    actor, audit, blocked_for_deletion, create_session, date_after, db, digest,
    new_id, normalize_indian_mobile, now, one, password_hash,
    rows, seal_text, set_cookies, unseal_text,
)
from .voice import is_valid_kannada_output, sarvam_translate_text

family_router = APIRouter(prefix='/api', tags=['family-support-and-wellness'])

SUPPORT_SUGGESTIONS_EN = [
    'Listen without judgment and let her share at her own pace.',
    'Share daily household responsibilities so she does not carry them alone.',
    'Help actively with baby care, feeding setup, and diaper changes.',
    'Encourage adequate, uninterrupted rest and protect her sleep windows.',
    'Spend calm, meaningful time together without pressuring her to feel cheerful.',
    'Support her in reaching qualified healthcare professionals whenever needed.',
]

SUPPORT_SUGGESTIONS_KN = [
    'ತೀರ್ಪು ನೀಡದೆ ಶಾಂತವಾಗಿ ಕೇಳಿ ಮತ್ತು ಅವಳ ವೇಗದಲ್ಲಿ ಹಂಚಿಕೊಳ್ಳಲು ಅವಕಾಶ ನೀಡಿ.',
    'ದೈನಂದಿನ ಮನೆಯ ಕೆಲಸಗಳನ್ನು ಹಂಚಿಕೊಳ್ಳಿ, ಅವಳು ಒಬ್ಬಳೇ ಭಾರ ಹೊರದಂತೆ ನೋಡಿಕೊಳ್ಳಿ.',
    'ಮಗುವಿನ ಆರೈಕೆ ಮತ್ತು ದೈನಂದಿನ ಕೆಲಸಗಳಲ್ಲಿ ಸಕ್ರಿಯವಾಗಿ ಸಹಾಯ ಮಾಡಿ.',
    'ಸಾಕಷ್ಟು ವಿಶ್ರಾಂತಿ ಮತ್ತು ನಿದ್ರೆ ಪಡೆಯಲು ಅವಳಿಗೆ ಪ್ರೋತ್ಸಾಹ ಮತ್ತು ಸಮಯ ನೀಡಿ.',
    'ಯಾವುದೇ ಒತ್ತಡವಿಲ್ಲದೆ ಶಾಂತವಾಗಿ ಮತ್ತು ಪ್ರೀತಿಯಿಂದ ಜೊತೆಯಲ್ಲಿ ಸಮಯ ಕಳೆಯಿರಿ.',
    'ಅಗತ್ಯವಿದ್ದಾಗ ಅರ್ಹ ವೈದ್ಯರು ಅಥವಾ ಆರೋಗ್ಯ ವೃತ್ತಿಪರರನ್ನು ಸಂಪರ್ಕಿಸಲು ಬೆಂಬಲ ನೀಡಿ.',
]


def _audit_share(con, mother_user_id: str, actor_user_id: str, action: str, *,
                 husband_contact_id: str | None = None, share_id: str | None = None,
                 content_version: int = 1, detail: str = '') -> None:
    con.execute(
        '''INSERT INTO husband_share_audit(mother_user_id, husband_contact_id, share_id, actor_user_id, action, content_version, detail, created_at)
           VALUES(?,?,?,?,?,?,?,?)''',
        (mother_user_id, husband_contact_id, share_id, actor_user_id, action, content_version, detail[:200], now()),
    )


def _unseal_husband_phone(row) -> str:
    if not row or not (row['phone_sealed'] or '').strip():
        return ''
    try:
        return unseal_text(row['phone_sealed'], associated='husband-phone:' + row['id'])
    except Exception:
        return ''


def _unseal_share_text(row) -> str:
    if not row or not (row['summary_sealed'] or '').strip():
        return ''
    try:
        return unseal_text(row['summary_sealed'], associated='husband-share:' + row['id'])
    except Exception:
        return ''


class HusbandContactBody(BaseModel):
    husband_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=8, max_length=25)
    preferred_language: str = 'en'


class HusbandInviteBody(BaseModel):
    expires_hours: int = Field(default=72, ge=1, le=336)


class AcceptInviteBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=5, max_length=120)
    phone: str = Field(min_length=8, max_length=25)
    password: str = Field(min_length=12, max_length=128)


class ShareDraftBody(BaseModel):
    source_type: str = 'custom_summary'
    source_id: str | None = None
    summary_text: str = Field(min_length=1, max_length=2000)
    language: str = 'en'
    generate_ai_summary: bool = False
    expires_hours: int | None = Field(default=168, ge=1, le=720)


class ShareEditBody(BaseModel):
    summary_text: str = Field(min_length=1, max_length=2000)
    expires_hours: int | None = Field(default=None, ge=1, le=720)


class ShareApproveBody(BaseModel):
    recipient_confirmed: bool
    explicit_authorization: bool
    expires_hours: int | None = Field(default=None, ge=1, le=720)


@family_router.get('/family-support/contact')
def get_husband_contact(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        c = one(con, 'SELECT * FROM husband_contacts WHERE mother_user_id=?', (u['user_id'],))
        if not c:
            return {'configured': False, 'contact': None}
        inv = one(con, 'SELECT id, status, expires_at, created_at FROM husband_invitations WHERE husband_contact_id=? ORDER BY created_at DESC LIMIT 1', (c['id'],))
        return {
            'configured': True,
            'contact': {
                'id': c['id'],
                'husband_name': c['husband_name'],
                'phone': _unseal_husband_phone(c),
                'preferred_language': c['preferred_language'],
                'phone_verification_status': c['phone_verification_status'],
                'recipient_verified': bool(c['recipient_verified']),
                'sharing_enabled': bool(c['sharing_enabled']),
                'withdrawn_at': c['withdrawn_at'],
                'latest_invitation': dict(inv) if inv else None,
            },
        }


@family_router.post('/family-support/contact')
def save_husband_contact(body: HusbandContactBody, request: Request):
    u = actor(request, mother=True)
    if body.preferred_language not in ('en', 'kn'):
        raise HTTPException(422, 'Preferred language must be en or kn')
    try:
        norm_phone = normalize_indian_mobile(body.phone.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not norm_phone:
        raise HTTPException(422, 'Enter a valid Indian mobile number')

    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        from .reports import resolve_patient_for_user
        pat = resolve_patient_for_user(con, u['user_id'])
        existing = one(con, 'SELECT * FROM husband_contacts WHERE mother_user_id=?', (u['user_id'],))
        if existing:
            old_phone = _unseal_husband_phone(existing)
            phone_changed = (old_phone != norm_phone)
            cid = existing['id']
            verif_status = 'unverified' if phone_changed else existing['phone_verification_status']
            rec_verif = 0 if phone_changed else existing['recipient_verified']
            linked_uid = None if phone_changed else existing['linked_user_id']
            con.execute(
                '''UPDATE husband_contacts SET husband_name=?, phone_sealed=?, preferred_language=?,
                   phone_verification_status=?, recipient_verified=?, linked_user_id=?, sharing_enabled=1, withdrawn_at=NULL, updated_at=? WHERE id=?''',
                (body.husband_name.strip(), seal_text(norm_phone, associated='husband-phone:' + cid),
                 body.preferred_language, verif_status, rec_verif, linked_uid, now(), cid),
            )
            if phone_changed:
                con.execute("UPDATE husband_invitations SET status='REVOKED' WHERE husband_contact_id=? AND status='PENDING'", (cid,))
        else:
            cid = new_id('HUSB')
            con.execute(
                '''INSERT INTO husband_contacts(id, mother_user_id, patient_id, husband_name, phone_sealed, preferred_language,
                   phone_verification_status, linked_user_id, recipient_verified, sharing_enabled, withdrawn_at, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,'unverified',NULL,0,1,NULL,?,?)''',
                (cid, u['user_id'], pat['id'] if pat else None, body.husband_name.strip(),
                 seal_text(norm_phone, associated='husband-phone:' + cid), body.preferred_language, now(), now()),
            )
        _audit_share(con, u['user_id'], u['user_id'], 'contact_saved', husband_contact_id=cid, detail='phone_verification=unverified')
    return {'id': cid, 'husband_name': body.husband_name.strip(), 'phone': norm_phone, 'phone_verification_status': 'unverified', 'recipient_verified': False}


@family_router.post('/family-support/invite')
def create_husband_invitation(body: HusbandInviteBody, request: Request):
    u = actor(request, mother=True)
    raw_token = secrets.token_urlsafe(24)
    tok_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
    exp_iso = (datetime.now(timezone.utc) + timedelta(hours=body.expires_hours)).isoformat()
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        c = one(con, 'SELECT * FROM husband_contacts WHERE mother_user_id=?', (u['user_id'],))
        if not c:
            raise HTTPException(404, 'Add husband contact details first')
        con.execute("UPDATE husband_invitations SET status='REVOKED' WHERE husband_contact_id=? AND status='PENDING'", (c['id'],))
        inv_id = new_id('HINV')
        con.execute(
            '''INSERT INTO husband_invitations(id, husband_contact_id, mother_user_id, token_hash, status, expires_at, created_at)
               VALUES(?,?,?,?,'PENDING',?,?)''',
            (inv_id, c['id'], u['user_id'], tok_hash, exp_iso, now()),
        )
        _audit_share(con, u['user_id'], u['user_id'], 'invitation_created', husband_contact_id=c['id'], detail=f'inv={inv_id}')
    return {
        'invitation_id': inv_id,
        'token': raw_token,
        'invite_path': f'/family-support/accept?token={raw_token}',
        'expires_at': exp_iso,
        'delivery_status': 'manual_share_ready',
        'notice': 'Invitation generated. Share this link directly; MaaSaathi has not sent an external SMS.',
    }


@family_router.post('/family-support/accept-invite')
def accept_husband_invitation(body: AcceptInviteBody, response: Response):
    email = body.email.strip().lower()
    if '@' not in email or '.' not in email.split('@')[-1]:
        raise HTTPException(422, 'Enter a valid email address')
    try:
        norm_phone = normalize_indian_mobile(body.phone.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    tok_hash = hashlib.sha256(body.token.strip().encode('utf-8')).hexdigest()
    with db() as con:
        inv = one(con, 'SELECT * FROM husband_invitations WHERE token_hash=?', (tok_hash,))
        if not inv:
            raise HTTPException(404, 'Invitation not found')
        if inv['status'] in ('REVOKED', 'ACCEPTED'):
            raise HTTPException(410, f"Invitation is {inv['status'].lower()}")
        if inv['expires_at'] <= now():
            con.execute("UPDATE husband_invitations SET status='EXPIRED' WHERE id=?", (inv['id'],))
            raise HTTPException(410, 'Invitation has expired')

        contact = one(con, 'SELECT * FROM husband_contacts WHERE id=?', (inv['husband_contact_id'],))
        if not contact or contact['withdrawn_at'] or not contact['sharing_enabled']:
            raise HTTPException(403, 'Family sharing has been withdrawn')
        expected_phone = _unseal_husband_phone(contact)
        if not expected_phone or norm_phone != expected_phone:
            raise HTTPException(403, 'Recipient phone verification failed')

        existing_user = one(con, 'SELECT id, account_type FROM auth_users WHERE email=?', (email,))
        if existing_user and not one(con, 'SELECT 1 FROM husband_contacts WHERE linked_user_id=?', (existing_user['id'],)):
            raise HTTPException(409, 'Email belongs to a different account type')

        if existing_user:
            uid = existing_user['id']
            con.execute(
                '''INSERT INTO mother_password_credentials(email, password_hash, failed_attempts, locked_until, updated_at)
                   VALUES(?,?,0,NULL,?) ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash, updated_at=excluded.updated_at''',
                (email, password_hash(body.password), now()),
            )
        else:
            uid = new_id('HUSBUSER')
            con.execute(
                '''INSERT INTO auth_users(id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
                   VALUES(?,?,?,?,'mother',0,?,?)''',
                (uid, 'husband:' + new_id('LOCAL'), email, body.name.strip(), now(), now()),
            )
            con.execute(
                '''INSERT INTO mother_password_credentials(email, password_hash, failed_attempts, locked_until, updated_at)
                   VALUES(?,?,0,NULL,?)''',
                (email, password_hash(body.password), now()),
            )

        con.execute("UPDATE husband_invitations SET status='ACCEPTED', accepted_by_user_id=?, accepted_at=? WHERE id=?", (uid, now(), inv['id']))
        con.execute("UPDATE husband_contacts SET linked_user_id=?, recipient_verified=1, phone_verification_status='recipient_verified', updated_at=? WHERE id=?",
                    (uid, now(), contact['id']))
        _audit_share(con, contact['mother_user_id'], uid, 'invitation_accepted', husband_contact_id=contact['id'], detail='recipient_verified=1')
        tok = create_session(con, uid, 'argon2_password', remember_me=True)
    set_cookies(response, tok, remember_me=True)
    return {'status': 'linked', 'role': 'husband', 'recipient_verified': True}


@family_router.get('/family-support/sources')
def get_shareable_sources(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        ecs = rows(con, '''SELECT id, concern_key, concern_label, status, updated_at
            FROM emotional_concerns
            WHERE mother_user_id=? AND is_synthetic=0
              AND concern_key NOT IN ('domestic_safety', 'self_harm')
            ORDER BY updated_at DESC LIMIT 20''', (u['user_id'],))
        from .reports import resolve_patient_for_user
        from .timeline import build_patient_timeline
        pat = resolve_patient_for_user(con, u['user_id'])
        tl = build_patient_timeline(con, pat['id']) if pat else []
        safe_tl = [
            ev for ev in tl
            if ev.get('source') == 'mother_reported'
            and not re.search(r'(abuse|unsafe|hurt myself|suicid|112|bleed)', (ev.get('label', '') + ' ' + ev.get('detail', '')), re.I)
        ][:15]
    return {'emotional_concerns': [dict(r) for r in ecs], 'timeline_entries': safe_tl}


@family_router.get('/family-support/shares')
def list_mother_shares(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        now_iso = now()
        con.execute("UPDATE husband_shares SET status='EXPIRED', updated_at=? WHERE mother_user_id=? AND status IN ('APPROVED', 'VIEWED') AND expires_at IS NOT NULL AND expires_at<=?",
                    (now_iso, u['user_id'], now_iso))
        share_rows = rows(con, 'SELECT * FROM husband_shares WHERE mother_user_id=? ORDER BY updated_at DESC', (u['user_id'],))
        audit_rows = rows(con, 'SELECT id, action, share_id, content_version, detail, created_at FROM husband_share_audit WHERE mother_user_id=? ORDER BY id DESC LIMIT 40', (u['user_id'],))
    return {
        'shares': [{
            'id': r['id'],
            'source_type': r['source_type'],
            'source_id': r['source_id'],
            'summary_text': _unseal_share_text(r),
            'language': r['language'],
            'content_version': r['content_version'],
            'status': r['status'],
            'expires_at': r['expires_at'],
            'approved_at': r['approved_at'],
            'viewed_at': r['viewed_at'],
            'revoked_at': r['revoked_at'],
            'created_at': r['created_at'],
        } for r in share_rows],
        'audit_history': [dict(a) for a in audit_rows],
    }


async def _draft_supportive_summary(raw_text: str, language: str) -> str:
    url = os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
    model = os.getenv('OLLAMA_MODEL', 'qwen2.5:3b')
    prompt = (
        "Rewrite the mother's selected postpartum note into 1-2 gentle, non-diagnostic sentences addressed from her perspective "
        "to help her husband understand how she is feeling and how he can support her practically (rest, listening, baby care). "
        "Do NOT diagnose depression, assign blame, or invent details. Input: " + raw_text[:600]
    )
    out = ''
    if url.startswith('http://127.0.0.1:') or url.startswith('http://localhost:'):
        try:
            async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
                r = await client.post(url + '/api/chat', json={
                    'model': model, 'stream': False,
                    'messages': [{'role': 'user', 'content': prompt}],
                    'options': {'temperature': 0.2, 'num_predict': 80},
                })
                if r.status_code == 200:
                    out = (r.json().get('message', {}).get('content', '') or '').strip()
        except Exception:
            out = ''
    if not out:
        out = f"I wanted to share how I have been feeling lately: {raw_text.strip()[:300]}. Some extra rest and quiet support at home would really help me."
    if language == 'kn':
        kn = await sarvam_translate_text(out, 'en-IN', 'kn-IN')
        if is_valid_kannada_output(kn):
            return kn
        return 'ನಾನು ಇತ್ತೀಚೆಗೆ ತುಂಬಾ ಭಾವನಾತ್ಮಕವಾಗಿ ದಣಿದಿದ್ದೇನೆ. ಮನೆಯಲ್ಲಿ ಸ್ವಲ್ಪ ಹೆಚ್ಚಿನ ವಿಶ್ರಾಂತಿ ಮತ್ತು ನಿಮ್ಮ ಬೆಂಬಲ ನನಗೆ ಬಹಳ ಸಹಾಯವಾಗುತ್ತದೆ.'
    return out[:1000]


@family_router.post('/family-support/shares/draft')
async def create_share_draft(body: ShareDraftBody, request: Request):
    u = actor(request, mother=True)
    if body.source_type not in ('emotional_concern', 'timeline_entry', 'custom_summary', 'voice_draft'):
        raise HTTPException(422, 'Invalid source_type')
    if body.language not in ('en', 'kn'):
        raise HTTPException(422, 'Invalid language')

    summary = body.summary_text.strip()
    if body.generate_ai_summary:
        summary = await _draft_supportive_summary(summary, body.language)

    exp_iso = (datetime.now(timezone.utc) + timedelta(hours=body.expires_hours)).isoformat() if body.expires_hours else None
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        c = one(con, 'SELECT * FROM husband_contacts WHERE mother_user_id=?', (u['user_id'],))
        if not c:
            raise HTTPException(404, 'Add husband contact details first')
        sid = new_id('HSHR')
        con.execute(
            '''INSERT INTO husband_shares(id, mother_user_id, husband_contact_id, source_type, source_id, summary_sealed,
               language, content_version, status, expires_at, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,1,'DRAFT',?,?,?)''',
            (sid, u['user_id'], c['id'], body.source_type, body.source_id, seal_text(summary, associated='husband-share:' + sid),
             body.language, exp_iso, now(), now()),
        )
        _audit_share(con, u['user_id'], u['user_id'], 'summary_generated' if body.generate_ai_summary else 'draft_created',
                     husband_contact_id=c['id'], share_id=sid, content_version=1)
    return {'id': sid, 'status': 'DRAFT', 'content_version': 1, 'summary_text': summary, 'expires_at': exp_iso}


@family_router.patch('/family-support/shares/{share_id}')
def edit_share_content(share_id: str, body: ShareEditBody, request: Request):
    u = actor(request, mother=True)
    with db() as con:
        sh = one(con, 'SELECT * FROM husband_shares WHERE id=? AND mother_user_id=?', (share_id, u['user_id']))
        if not sh:
            raise HTTPException(404, 'Shared item not found')
        if sh['status'] == 'REVOKED':
            raise HTTPException(409, 'Revoked items cannot be edited')
        new_ver = int(sh['content_version']) + 1
        exp_iso = (datetime.now(timezone.utc) + timedelta(hours=body.expires_hours)).isoformat() if body.expires_hours else sh['expires_at']
        # Any modification to approved content resets status to DRAFT and requires renewed approval
        con.execute(
            '''UPDATE husband_shares SET summary_sealed=?, content_version=?, status='DRAFT', approved_at=NULL, expires_at=?, updated_at=? WHERE id=?''',
            (seal_text(body.summary_text.strip(), associated='husband-share:' + share_id), new_ver, exp_iso, now(), share_id),
        )
        _audit_share(con, u['user_id'], u['user_id'], 'content_edited', husband_contact_id=sh['husband_contact_id'], share_id=share_id, content_version=new_ver, detail='reset_to_draft_for_reapproval')
    return {'id': share_id, 'status': 'DRAFT', 'content_version': new_ver, 'summary_text': body.summary_text.strip(), 'requires_reapproval': True}


@family_router.post('/family-support/shares/{share_id}/approve')
def approve_share(share_id: str, body: ShareApproveBody, request: Request):
    u = actor(request, mother=True)
    if not body.recipient_confirmed or not body.explicit_authorization:
        raise HTTPException(422, 'Recipient confirmation and explicit sharing authorization are required')
    with db() as con:
        blocked_for_deletion(con, u['user_id'])
        sh = one(con, 'SELECT * FROM husband_shares WHERE id=? AND mother_user_id=?', (share_id, u['user_id']))
        if not sh:
            raise HTTPException(404, 'Shared item not found')
        if sh['status'] == 'REVOKED':
            raise HTTPException(409, 'Revoked items cannot be approved')
        c = one(con, 'SELECT * FROM husband_contacts WHERE id=?', (sh['husband_contact_id'],))
        if not c or not c['sharing_enabled'] or c['withdrawn_at']:
            raise HTTPException(403, 'Husband sharing is currently disabled')
        if not c['recipient_verified'] or not c['linked_user_id']:
            raise HTTPException(403, 'Husband account must accept the invitation and verify identity before sharing')
        exp_iso = (datetime.now(timezone.utc) + timedelta(hours=body.expires_hours)).isoformat() if body.expires_hours else sh['expires_at']
        con.execute("UPDATE husband_shares SET status='APPROVED', approved_at=?, expires_at=?, updated_at=? WHERE id=?",
                    (now(), exp_iso, now(), share_id))
        _audit_share(con, u['user_id'], u['user_id'], 'share_approved', husband_contact_id=c['id'], share_id=share_id, content_version=int(sh['content_version']))
    return {'id': share_id, 'status': 'APPROVED', 'content_version': sh['content_version'], 'expires_at': exp_iso}


@family_router.post('/family-support/shares/{share_id}/revoke')
def revoke_single_share(share_id: str, request: Request):
    u = actor(request, mother=True)
    with db() as con:
        sh = one(con, 'SELECT * FROM husband_shares WHERE id=? AND mother_user_id=?', (share_id, u['user_id']))
        if not sh:
            raise HTTPException(404, 'Shared item not found')
        con.execute("UPDATE husband_shares SET status='REVOKED', revoked_at=?, updated_at=? WHERE id=?", (now(), now(), share_id))
        _audit_share(con, u['user_id'], u['user_id'], 'share_revoked', husband_contact_id=sh['husband_contact_id'], share_id=share_id, content_version=int(sh['content_version']))
    return {
        'id': share_id, 'status': 'REVOKED',
        'notice': 'Access revoked immediately. Information that was previously viewed or copied cannot be recalled.',
    }


@family_router.post('/family-support/withdraw')
def withdraw_all_husband_sharing(request: Request):
    u = actor(request, mother=True)
    with db() as con:
        c = one(con, 'SELECT * FROM husband_contacts WHERE mother_user_id=?', (u['user_id'],))
        if not c:
            return {'withdrawn': True, 'sessions_revoked': 0}
        con.execute("UPDATE husband_shares SET status='REVOKED', revoked_at=?, updated_at=? WHERE husband_contact_id=? AND status IN ('DRAFT','APPROVED','VIEWED')",
                    (now(), now(), c['id']))
        con.execute("UPDATE husband_invitations SET status='REVOKED' WHERE husband_contact_id=? AND status='PENDING'", (c['id'],))
        con.execute("UPDATE husband_contacts SET sharing_enabled=0, withdrawn_at=?, updated_at=? WHERE id=?", (now(), now(), c['id']))
        revoked_sess = 0
        if c['linked_user_id']:
            res = con.execute("UPDATE auth_sessions SET revoked_at=?, revoked_reason='husband_sharing_withdrawn' WHERE user_id=? AND revoked_at IS NULL",
                              (now(), c['linked_user_id']))
            revoked_sess = res.rowcount
        _audit_share(con, u['user_id'], u['user_id'], 'consent_withdrawn', husband_contact_id=c['id'], detail=f'sessions_revoked={revoked_sess}')
    return {
        'withdrawn': True,
        'sessions_revoked': revoked_sess,
        'notice': 'All husband sharing permissions and active sessions have been revoked. Previously viewed or copied information cannot be recalled.',
    }


@family_router.get('/family-support/portal')
def husband_support_portal(request: Request):
    u = actor(request)
    if u.get('account_type') != 'husband':
        raise HTTPException(403, 'Only verified family support recipients can access this page')
    with db() as con:
        c = one(con, 'SELECT * FROM husband_contacts WHERE linked_user_id=?', (u['user_id'],))
        if not c or not c['recipient_verified'] or not c['sharing_enabled'] or c['withdrawn_at']:
            raise HTTPException(403, 'Family support access is not active or has been withdrawn')
        now_iso = now()
        con.execute("UPDATE husband_shares SET status='EXPIRED', updated_at=? WHERE husband_contact_id=? AND status IN ('APPROVED', 'VIEWED') AND expires_at IS NOT NULL AND expires_at<=?",
                    (now_iso, c['id'], now_iso))
        approved = rows(con, "SELECT * FROM husband_shares WHERE husband_contact_id=? AND status IN ('APPROVED', 'VIEWED') ORDER BY approved_at DESC", (c['id'],))
        items = []
        for r in approved:
            if r['status'] == 'APPROVED':
                con.execute("UPDATE husband_shares SET status='VIEWED', viewed_at=?, updated_at=? WHERE id=?", (now_iso, now_iso, r['id']))
                _audit_share(con, c['mother_user_id'], u['user_id'], 'share_viewed', husband_contact_id=c['id'], share_id=r['id'], content_version=int(r['content_version']))
            items.append({
                'id': r['id'],
                'summary_text': _unseal_share_text(r),
                'language': r['language'],
                'approved_at': r['approved_at'],
                'expires_at': r['expires_at'],
                'status': 'VIEWED',
            })
        lang = c['preferred_language'] or 'en'
        suggestions = SUPPORT_SUGGESTIONS_KN if lang == 'kn' else SUPPORT_SUGGESTIONS_EN
        disclaimer = (
            'ಮಾಸಾಥಿ ರೋಗನಿರ್ಣಯ ಮಾಡುವುದಿಲ್ಲ ಮತ್ತು ಕುಟುಂಬದ ಬೆಂಬಲ ಮಾತ್ರ ಪ್ರಸವೋತ್ತರ ಖಿನ್ನತೆಗೆ ಚಿಕಿತ್ಸೆಯಲ್ಲ. ಅಗತ್ಯವಿದ್ದಾಗ ಅರ್ಹ ಆರೋಗ್ಯ ವೃತ್ತಿಪರರನ್ನು ಸಂಪರ್ಕಿಸಿ.'
            if lang == 'kn'
            else 'MaaSaathi does not diagnose or assign blame, and family support alone does not treat postpartum depression. Encourage qualified professional care whenever needed.'
        )
    return {
        'recipient_name': c['husband_name'],
        'language': lang,
        'shared_items': items,
        'practical_suggestions': suggestions,
        'disclaimer': disclaimer,
    }


@family_router.get('/wellness/videos')
def list_wellness_videos(request: Request, category: str = '', language: str = ''):
    u = actor(request, mother=True)
    with db() as con:
        pat = one(con, 'SELECT id FROM patients WHERE claimed_user_id=? AND is_synthetic=0', (u['user_id'],))
        prof = one(con, 'SELECT delivery_date FROM mother_profiles WHERE user_id=?', (u['user_id'],))
        ep = one(con, "SELECT delivery_date, episode_type FROM pregnancy_episodes WHERE patient_id=? AND status='active' ORDER BY created_at DESC LIMIT 1", (pat['id'],)) if pat else None

        # Assess verified recovery suitability conservatively
        delivery_date = (ep['delivery_date'] if ep and ep['delivery_date'] else (prof['delivery_date'] if prof else None))
        days_postpartum = None
        if delivery_date:
            try:
                days_postpartum = (datetime.now(timezone.utc).date() - datetime.strptime(delivery_date, '%Y-%m-%d').date()).days
            except Exception:
                days_postpartum = None

        verified_facts = rows(con, '''SELECT f.fact_name, f.fact_value FROM medical_facts f
            JOIN reports r ON r.id=f.report_id
            WHERE (r.patient_id=? OR r.mother_user_id=?) AND r.deleted_at IS NULL
              AND f.verification_status IN ('verified', 'verified_corrected')''',
            (pat['id'] if pat else '', u['user_id']))
        facts_blob = ' '.join(f"{f['fact_name']} {f['fact_value']}" for f in verified_facts).lower()
        has_csection = bool(re.search(r'(c-?section|cesarean|lscs|incision)', facts_blob))

        # Check active emotional/clinical concerns
        has_pain_or_bleeding = False
        sess_rows = rows(con, 'SELECT open_concern FROM sessions WHERE owner_id=? AND open_concern IS NOT NULL', (u['user_id'],))
        concerns_blob = ' '.join(s['open_concern'] for s in sess_rows).lower()
        if any(k in concerns_blob for k in ('bleed', 'pain', 'fever', 'dizzy', 'stitch', 'wound')):
            has_pain_or_bleeding = True

        clearance_required = (days_postpartum is None) or (days_postpartum < 42) or has_csection or has_pain_or_bleeding

        sql = 'SELECT * FROM wellness_videos WHERE is_available=1'
        params: list[str] = []
        if category:
            sql += ' AND category=?'
            params.append(category)
        if language:
            sql += ' AND language=?'
            params.append(language)
        sql += ' ORDER BY category ASC, language DESC, id ASC'
        vids = rows(con, sql, tuple(params))

        items = []
        for v in vids:
            is_relaxation = v['category'] in ('guided_meditation', 'breathing_relaxation', 'sleep_relaxation', 'stress_anxiety')
            suitability_note = (
                'General relaxation support (not a treatment for postpartum depression).'
                if is_relaxation else
                'Medical clearance required before physical exercise (especially after C-section, early recovery, or active pain/bleeding).'
                if clearance_required else
                'Check with your clinician if you notice pain, pelvic heaviness, or bleeding.'
            )
            items.append({
                'id': v['id'],
                'video_id': v['video_id'],
                'url': v['url'],
                'thumbnail_url': v['thumbnail_url'],
                'title': v['title'],
                'publisher': v['publisher'],
                'duration': v['duration'],
                'language': v['language'],
                'category': v['category'],
                'description': v['description'],
                'recovery_suitability': v['recovery_suitability'],
                'restrictions': v['restrictions'],
                'safety_guidance': v['safety_guidance'],
                'suitability_note': suitability_note,
                'clearance_required': (not is_relaxation) and clearance_required,
                'source_verified_at': v['source_verified_at'],
                'clinical_review_status': v['clinical_review_status'],
            })
    return {
        'videos': items,
        'recovery_context': {
            'days_postpartum': days_postpartum,
            'has_csection_record': has_csection,
            'active_symptom_caution': has_pain_or_bleeding,
            'medical_clearance_required': clearance_required,
        },
    }


class AdminWellnessPatchBody(BaseModel):
    is_available: bool | None = None
    disabled_reason: str | None = None
    clinical_review_status: str | None = None


@family_router.patch('/admin/wellness/videos/{video_id}')
def admin_update_wellness_video(video_id: str, body: AdminWellnessPatchBody, request: Request):
    u = actor(request, permission='staff.manage')
    with db() as con:
        v = one(con, 'SELECT * FROM wellness_videos WHERE id=? OR video_id=?', (video_id, video_id))
        if not v:
            raise HTTPException(404, 'Wellness video not found')
        is_avail = int(body.is_available) if body.is_available is not None else v['is_available']
        reason = body.disabled_reason[:200] if body.disabled_reason is not None else v['disabled_reason']
        clin = body.clinical_review_status if body.clinical_review_status in ('pending_clinical_review', 'clinically_reviewed', 'unsuitable') else v['clinical_review_status']
        con.execute('UPDATE wellness_videos SET is_available=?, disabled_reason=?, clinical_review_status=?, updated_at=? WHERE id=?',
                    (is_avail, reason, clin, now(), v['id']))
        audit(con, u, 'wellness.video.updated', 'wellness_video', v['id'], detail=f'avail={is_avail},clin={clin}')
    return {'id': v['id'], 'is_available': bool(is_avail), 'clinical_review_status': clin}
