"""Password-based signup & sign-in for mothers and staff with Remember Me sessions."""
from __future__ import annotations
import json
import re
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from .core import (
    db, one, now, date_after, digest, new_id, create_session, set_cookies, clear_cookies,
    session_payload, auth_response, actor, password_valid, mother_password_hash, audit,
    ensure_mother_auth_schema,
)

router = APIRouter(prefix='/api/auth', tags=['authentication'])


class StaffCredentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    remember_me: bool = False


class MotherSignup(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=1024)
    remember_me: bool = False


class MotherCredentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    remember_me: bool = False


def _valid_email(email: str) -> bool:
    return bool(re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email))


@router.post('/mother/signup')
def mother_signup(payload: MotherSignup):
    name = payload.name.strip()
    email = payload.email.strip().lower()
    if not name:
        raise HTTPException(422, 'Enter your name')
    if not _valid_email(email):
        raise HTTPException(422, 'Enter a valid email address')
    if len(payload.password) < 8:
        raise HTTPException(422, 'Password must be at least 8 characters')

    pw_hash = mother_password_hash(payload.password)
    with db() as con:
        ensure_mother_auth_schema(con)
        if one(con, 'SELECT id FROM staff_accounts WHERE email=?', (email,)):
            raise HTTPException(403, 'Staff accounts must use staff sign-in')
        if one(con, 'SELECT id FROM auth_users WHERE email=?', (email,)) or one(con, 'SELECT email FROM mother_password_credentials WHERE email=?', (email,)):
            raise HTTPException(409, 'An account with this email already exists. Please sign in.')

        uid = new_id('MOTHER')
        con.execute(
            '''INSERT INTO auth_users(id, google_sub, email, display_name, account_type, is_synthetic, last_login_at, created_at, updated_at)
               VALUES(?, ?, ?, ?, 'mother', 0, ?, ?, ?)''',
            (uid, f'local:{uid}', email, name, now(), now(), now()),
        )
        con.execute(
            '''INSERT INTO mother_password_credentials(email, password_hash, failed_attempts, locked_until, updated_at)
               VALUES(?, ?, 0, NULL, ?)''',
            (email, pw_hash, now()),
        )
        token = create_session(con, uid, 'argon2_password', remember_me=payload.remember_me)
        audit(con, {'user_id': uid, 'account_type': 'mother', 'staff_role': None}, 'auth.mother_signup', 'user', uid)

    response = Response(
        content=json.dumps({'signed_in': True, 'needs_profile': True}),
        media_type='application/json',
    )
    set_cookies(response, token, remember_me=payload.remember_me)
    return response


@router.post('/mother/login')
def mother_login(payload: MotherCredentials):
    email = payload.email.strip().lower()
    with db() as con:
        ensure_mother_auth_schema(con)
        entry = one(
            con,
            '''SELECT c.*, u.id AS user_id, u.account_type
               FROM mother_password_credentials c
               JOIN auth_users u ON lower(u.email) = c.email
               WHERE c.email = ? AND u.account_type = 'mother' ''',
            (email,),
        )
        if not entry:
            raise HTTPException(401, 'Incorrect email or password')
        if entry['locked_until'] and entry['locked_until'] > now():
            raise HTTPException(429, 'Sign-in temporarily locked. Please try again later.')
        valid = password_valid(entry['password_hash'], payload.password)
        if not valid:
            attempts = entry['failed_attempts'] + 1
            locked = date_after(minutes=15) if attempts >= 5 else None
            con.execute(
                'UPDATE mother_password_credentials SET failed_attempts=?, locked_until=? WHERE email=?',
                (attempts, locked, email),
            )
            token = None
        else:
            con.execute(
                'UPDATE mother_password_credentials SET failed_attempts=0, locked_until=NULL WHERE email=?',
                (email,),
            )
            con.execute('UPDATE auth_users SET last_login_at=?, updated_at=? WHERE id=?', (now(), now(), entry['user_id']))
            profile = one(
                con,
                'SELECT 1 FROM mother_profiles WHERE user_id=? AND length(trim(full_name))>0 AND age IS NOT NULL',
                (entry['user_id'],),
            )
            token = create_session(con, entry['user_id'], 'argon2_password', remember_me=payload.remember_me)
            audit(con, {'user_id': entry['user_id'], 'account_type': 'mother', 'staff_role': None}, 'auth.mother_login', 'user', entry['user_id'])

    if not valid or not token:
        raise HTTPException(401, 'Incorrect email or password')

    response = Response(
        content=json.dumps({'signed_in': True, 'needs_profile': not bool(profile)}),
        media_type='application/json',
    )
    set_cookies(response, token, remember_me=payload.remember_me)
    return response


@router.post('/staff/login')
def staff_login(payload: StaffCredentials, request: Request):
    email = payload.email.strip().lower()
    with db() as con:
        entry = one(
            con,
            '''SELECT c.*, s.id as staff_id, s.user_id, s.status, s.role
               FROM staff_password_credentials c JOIN staff_accounts s ON s.email=c.email
               WHERE c.email=?''',
            (email,),
        )
        if not entry:
            raise HTTPException(401, 'Incorrect staff credentials')
        if entry['locked_until'] and entry['locked_until'] > now():
            raise HTTPException(429, 'Sign-in temporarily locked')
        valid = password_valid(entry['password_hash'], payload.password)
        if not valid:
            attempts = entry['failed_attempts'] + 1
            locked = date_after(minutes=15) if attempts >= 5 else None
            con.execute('UPDATE staff_password_credentials SET failed_attempts=?, locked_until=? WHERE email=?', (attempts, locked, email))
            token = None
        elif entry['status'] == 'approved' and entry['user_id']:
            con.execute('UPDATE staff_password_credentials SET failed_attempts=0, locked_until=NULL WHERE email=?', (email,))
            token = create_session(con, entry['user_id'], 'argon2_password', remember_me=payload.remember_me)
            audit(con, {'user_id': entry['user_id'], 'account_type': 'staff', 'staff_role': entry['role']}, 'auth.staff_login', 'staff', entry['staff_id'])
        else:
            token = None
    if not valid:
        raise HTTPException(401, 'Incorrect staff credentials')
    if not token:
        raise HTTPException(403, 'Staff account not approved')
    response = Response(content='{"signed_in":true}', media_type='application/json')
    set_cookies(response, token, remember_me=payload.remember_me)
    return response


@router.get('/me')
def me(request: Request):
    return auth_response(actor(request))


@router.post('/logout')
def logout(request: Request):
    user = session_payload(request, optional=True)
    if user:
        with db() as con:
            con.execute('UPDATE auth_sessions SET revoked_at=?, revoked_reason=? WHERE token_hash=?', (now(), 'logout', digest(user['session_token'])))
    response = Response(content='{"signed_out":true}', media_type='application/json')
    clear_cookies(response)
    return response


@router.post('/sessions/revoke-all')
def revoke_all(request: Request):
    user = actor(request)
    with db() as con:
        result = con.execute('UPDATE auth_sessions SET revoked_at=?, revoked_reason=? WHERE user_id=? AND revoked_at IS NULL', (now(), 'all_sessions_revoked', user['user_id']))
    response = Response(content='{"revoked":' + str(result.rowcount) + '}', media_type='application/json')
    clear_cookies(response)
    return response
