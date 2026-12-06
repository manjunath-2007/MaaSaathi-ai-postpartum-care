"""Real-data MaaSaathi storage, authentication helpers and cryptographic boundaries."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv
from fastapi import HTTPException, Request

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / '.env')
DB_PATH = Path(os.getenv('MAASAATHI_DB', 'maasaathi_real.db'))
if not DB_PATH.is_absolute(): DB_PATH = BASE / DB_PATH
DB_PATH = DB_PATH.resolve()
STORAGE = Path(os.getenv('MAASAATHI_REPORT_STORAGE_DIR', 'report_storage'))
if not STORAGE.is_absolute(): STORAGE = BASE / STORAGE
STORAGE = STORAGE.resolve()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def date_after(days: int = 0, *, minutes: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days, minutes=minutes)).isoformat(timespec='seconds')


def new_id(prefix: str) -> str:
    return prefix + '-' + secrets.token_hex(12)


def config_secret() -> bytes:
    secret = os.getenv('APP_SESSION_SECRET', '')
    if len(secret) < 40: raise RuntimeError('Configure a unique APP_SESSION_SECRET (40+ characters) in backend/.env')
    return secret.encode()


def report_key() -> bytes:
    raw = os.getenv('MAASAATHI_REPORT_ENCRYPTION_KEY','')
    if not raw: raise HTTPException(503, 'Report encryption key is not configured')
    try:
        key = base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4))
    except Exception:
        raise HTTPException(503, 'Invalid report encryption key')
    if len(key)!=32: raise HTTPException(503, 'Report encryption key must contain 32 random bytes')
    return key


def seal(value: bytes, *, associated: bytes = b'') -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(report_key()).encrypt(nonce, value, associated)


def unseal(data: bytes, *, associated: bytes = b'') -> bytes:
    if len(data)<29: raise RuntimeError('Truncated ciphertext')
    return AESGCM(report_key()).decrypt(data[:12], data[12:], associated)


def seal_text(value: str, *, associated: str = '') -> str:
    return 'enc:' + base64.urlsafe_b64encode(seal(value.encode('utf-8'), associated=associated.encode())).decode()


def unseal_text(value: str, *, associated: str = '') -> str:
    if not value.startswith('enc:'):
        # Do not silently treat older unencrypted data in the real database as safe.
        raise RuntimeError('Unencrypted legacy patient data detected')
    return unseal(base64.urlsafe_b64decode(value[4:]), associated=associated.encode()).decode('utf-8')


@contextmanager
def db():
    connection = sqlite3.connect(str(DB_PATH), timeout=10)
    connection.row_factory=sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA busy_timeout=10000')
    try:
        yield connection
        connection.commit()
    except:
        connection.rollback()
        raise
    finally:
        connection.close()


def ensure_mother_profile_demographics(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        columns = {row['name'] for row in rows(con, 'PRAGMA table_info(mother_profiles)')}
        if 'full_name' not in columns:
            con.execute("ALTER TABLE mother_profiles ADD COLUMN full_name TEXT NOT NULL DEFAULT ''")
        if 'age' not in columns:
            con.execute('ALTER TABLE mother_profiles ADD COLUMN age INTEGER')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_session_comfort_consent(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        columns = {row['name'] for row in rows(con, 'PRAGMA table_info(sessions)')}
        if 'comfort_consent' not in columns:
            con.execute("ALTER TABLE sessions ADD COLUMN comfort_consent TEXT NOT NULL DEFAULT 'pending'")
        if 'pre_consent_concern' not in columns:
            con.execute("ALTER TABLE sessions ADD COLUMN pre_consent_concern TEXT NOT NULL DEFAULT ''")

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_unified_identity_schema(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        con.execute('''CREATE TABLE IF NOT EXISTS patients (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            age INTEGER,
            dob TEXT,
            clinic_facility_id TEXT NOT NULL DEFAULT '',
            preferred_language TEXT NOT NULL DEFAULT 'en',
            contact_method TEXT NOT NULL DEFAULT 'none',
            contact_phone_sealed TEXT NOT NULL DEFAULT '',
            consent_basis TEXT NOT NULL DEFAULT 'in_person_verbal',
            followup_method TEXT NOT NULL DEFAULT 'worker_visit',
            privacy_preferences_json TEXT NOT NULL DEFAULT '{}',
            claim_token_hash TEXT UNIQUE,
            claimed_user_id TEXT REFERENCES auth_users(id),
            claimed_at TEXT,
            registered_by_staff_id TEXT REFERENCES staff_accounts(id),
            is_synthetic INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_patients_claimed_user ON patients(claimed_user_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_patients_staff ON patients(registered_by_staff_id)')

        con.execute('''CREATE TABLE IF NOT EXISTS pregnancy_episodes (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            episode_type TEXT NOT NULL DEFAULT 'postpartum',
            delivery_date TEXT,
            facility_name TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_episodes_patient ON pregnancy_episodes(patient_id)')

        con.execute('''CREATE TABLE IF NOT EXISTS patient_worker_assignments (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            staff_account_id TEXT NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
            assigned_by TEXT REFERENCES auth_users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            ended_at TEXT,
            revocation_reason TEXT NOT NULL DEFAULT ''
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_pwa_patient ON patient_worker_assignments(patient_id, ended_at)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_pwa_staff ON patient_worker_assignments(staff_account_id, ended_at)')

        mothers = rows(con, "SELECT id, email, display_name FROM auth_users WHERE account_type='mother'")
        for m in mothers:
            existing = one(con, "SELECT id FROM patients WHERE claimed_user_id=?", (m['id'],))
            if not existing:
                prof = one(con, "SELECT * FROM mother_profiles WHERE user_id=?", (m['id'],))
                pat_id = 'PATIENT-' + m['id'].split('-')[-1] if '-' in m['id'] else new_id('PATIENT')
                full_name = (prof['full_name'] if prof and prof['full_name'] else m['display_name']) or 'Mother'
                age = prof['age'] if prof else None
                pref_lang = prof['preferred_language'] if prof else 'en'
                contact_method = prof['contact_method'] if prof else 'none'
                deliv_date = prof['delivery_date'] if prof else None
                con.execute('''INSERT OR IGNORE INTO patients(id, full_name, age, preferred_language, contact_method,
                    consent_basis, followup_method, claimed_user_id, claimed_at, is_synthetic, created_at, updated_at)
                    VALUES(?,?,?,?,?,'digital_self','self_service',?,?,0,?,?)''',
                    (pat_id, full_name, age, pref_lang, contact_method, m['id'], now(), now(), now()))
                if deliv_date:
                    con.execute('''INSERT OR IGNORE INTO pregnancy_episodes(id, patient_id, episode_type, delivery_date, status, created_at, updated_at)
                        VALUES(?,?,'postpartum',?,'active',?,?)''',
                        (new_id('EPISODE'), pat_id, deliv_date, now(), now()))

        rep_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(reports)')}
        for col, ddl in [
            ('patient_id', 'TEXT REFERENCES patients(id)'),
            ('episode_id', 'TEXT REFERENCES pregnancy_episodes(id)'),
            ('upload_source', "TEXT NOT NULL DEFAULT 'mother_upload'"),
            ('ownership_verification_status', "TEXT NOT NULL DEFAULT 'pending'"),
            ('ownership_verification_detail', "TEXT NOT NULL DEFAULT ''"),
            ('is_newborn_report', 'INTEGER NOT NULL DEFAULT 0'),
        ]:
            if col not in rep_cols:
                con.execute(f'ALTER TABLE reports ADD COLUMN {col} {ddl}')

        con.execute('''CREATE TABLE IF NOT EXISTS medical_facts (
            id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
            fact_type TEXT NOT NULL,
            fact_name TEXT NOT NULL,
            fact_value TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT '',
            recorded_date TEXT,
            verification_status TEXT NOT NULL DEFAULT 'unverified',
            correction_note TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT REFERENCES auth_users(id),
            reviewed_at TEXT,
            created_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_medical_facts_report ON medical_facts(report_id)')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_followup_and_trusted_contact_schema(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        columns = {row['name'] for row in rows(con, 'PRAGMA table_info(scheduled_checkins)')}
        if 'patient_id' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN patient_id TEXT REFERENCES patients(id)")
        if 'episode_id' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN episode_id TEXT REFERENCES pregnancy_episodes(id)")
        if 'channel' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN channel TEXT NOT NULL DEFAULT 'personal_phone'")
        if 'trusted_person_name' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN trusted_person_name TEXT")
        if 'trusted_person_phone' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN trusted_person_phone TEXT")
        if 'missed_count' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN missed_count INTEGER NOT NULL DEFAULT 0")
        if 'notes' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
        if 'outcome' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN outcome TEXT NOT NULL DEFAULT ''")
        if 'updated_at' not in columns:
            con.execute("ALTER TABLE scheduled_checkins ADD COLUMN updated_at TEXT")

        con.execute('CREATE INDEX IF NOT EXISTS ix_checkins_patient ON scheduled_checkins(patient_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_checkins_mother ON scheduled_checkins(mother_user_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_checkins_status ON scheduled_checkins(status)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_checkins_channel ON scheduled_checkins(channel)')

        con.execute('''UPDATE scheduled_checkins SET patient_id = (
            SELECT p.id FROM patients p WHERE p.claimed_user_id = scheduled_checkins.mother_user_id LIMIT 1
        ) WHERE patient_id IS NULL AND mother_user_id IS NOT NULL''')
        con.execute('''UPDATE scheduled_checkins SET episode_id = (
            SELECT e.id FROM pregnancy_episodes e WHERE e.patient_id = scheduled_checkins.patient_id AND e.status = 'active' LIMIT 1
        ) WHERE episode_id IS NULL AND patient_id IS NOT NULL''')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_mother_auth_schema(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        con.execute('''CREATE TABLE IF NOT EXISTS mother_password_credentials (
            email TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            updated_at TEXT NOT NULL
        )''')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_telephony_schema(connection: sqlite3.Connection | None = None) -> None:
    def _run(con: sqlite3.Connection):
        con.execute('''CREATE TABLE IF NOT EXISTS call_records (
            id TEXT PRIMARY KEY,
            checkin_id TEXT REFERENCES scheduled_checkins(id) ON DELETE SET NULL,
            patient_id TEXT REFERENCES patients(id) ON DELETE CASCADE,
            mother_user_id TEXT REFERENCES auth_users(id) ON DELETE CASCADE,
            provider TEXT NOT NULL,
            provider_call_sid TEXT UNIQUE,
            from_number TEXT NOT NULL,
            to_number_sealed TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'personal_phone',
            call_status TEXT NOT NULL DEFAULT 'QUEUED',
            duration_seconds INTEGER NOT NULL DEFAULT 0,
            identity_confirmed INTEGER NOT NULL DEFAULT 0,
            comfort_consent_granted INTEGER NOT NULL DEFAULT 0,
            started_at TEXT,
            ended_at TEXT,
            error_code TEXT,
            error_message TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_call_records_patient ON call_records(patient_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_call_records_checkin ON call_records(checkin_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_call_records_sid ON call_records(provider_call_sid)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_call_records_status ON call_records(call_status)')
        cr_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(call_records)')}
        if 'session_id' not in cr_cols:
            con.execute('ALTER TABLE call_records ADD COLUMN session_id TEXT REFERENCES sessions(id)')
        if 'ws_token_hash' not in cr_cols:
            con.execute('ALTER TABLE call_records ADD COLUMN ws_token_hash TEXT')
        if 'ws_token_used_at' not in cr_cols:
            con.execute('ALTER TABLE call_records ADD COLUMN ws_token_used_at TEXT')
        if 'care_interaction_confirmed' not in cr_cols:
            con.execute('ALTER TABLE call_records ADD COLUMN care_interaction_confirmed INTEGER NOT NULL DEFAULT 0')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_emotional_concerns_schema(connection: sqlite3.Connection | None = None) -> None:
    """Create longitudinal emotional concern tracking table without clinical scores."""
    def _run(con: sqlite3.Connection):
        con.execute('''CREATE TABLE IF NOT EXISTS emotional_concerns (
            id TEXT PRIMARY KEY,
            mother_user_id TEXT NOT NULL REFERENCES auth_users(id) ON DELETE CASCADE,
            patient_id TEXT REFERENCES patients(id) ON DELETE SET NULL,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            concern_key TEXT NOT NULL,
            concern_label TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'unresolved',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            resolved_at TEXT,
            is_synthetic INTEGER NOT NULL DEFAULT 0
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_emotional_concerns_mother ON emotional_concerns(mother_user_id, status)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_emotional_concerns_patient ON emotional_concerns(patient_id, status)')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def normalize_indian_mobile(raw: str | None) -> str:
    """Validate and normalize an Indian 10-digit mobile number to +91XXXXXXXXXX, or '' if empty."""
    s = (raw or '').strip()
    if not s:
        return ''
    digits = re.sub(r'[\s\-\(\)\.]+', '', s)
    if digits.startswith('+91'):
        digits = digits[3:]
    elif digits.startswith('91') and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith('0') and len(digits) == 11:
        digits = digits[1:]
    if not re.fullmatch(r'[6-9]\d{9}', digits):
        raise ValueError('Enter a valid 10-digit Indian mobile number (starting with 6-9)')
    return f'+91{digits}'


def ensure_prompt12_schema(connection: sqlite3.Connection | None = None) -> None:
    """Safely migrate mother_profiles, patients, staff_accounts, and sessions for Prompt 12."""
    def _run(con: sqlite3.Connection):
        mp_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(mother_profiles)')}
        for col, ddl in [
            ('phone_sealed', "TEXT NOT NULL DEFAULT ''"),
            ('alt_phone_sealed', "TEXT NOT NULL DEFAULT ''"),
            ('contact_ownership', "TEXT NOT NULL DEFAULT 'personal'"),
            ('preferred_contact_time', "TEXT NOT NULL DEFAULT 'morning'"),
            ('phone_verification_status', "TEXT NOT NULL DEFAULT 'user_provided'"),
            ('locality', "TEXT NOT NULL DEFAULT ''"),
        ]:
            if col not in mp_cols:
                con.execute(f'ALTER TABLE mother_profiles ADD COLUMN {col} {ddl}')

        pat_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(patients)')}
        for col, ddl in [
            ('alt_phone_sealed', "TEXT NOT NULL DEFAULT ''"),
            ('contact_ownership', "TEXT NOT NULL DEFAULT 'personal'"),
            ('contact_person_name', "TEXT NOT NULL DEFAULT ''"),
            ('contact_person_relationship', "TEXT NOT NULL DEFAULT ''"),
            ('contact_person_purpose', "TEXT NOT NULL DEFAULT ''"),
            ('preferred_contact_time', "TEXT NOT NULL DEFAULT 'morning'"),
            ('phone_verification_status', "TEXT NOT NULL DEFAULT 'user_provided'"),
            ('locality', "TEXT NOT NULL DEFAULT ''"),
            ('assisted_voice_consent', 'INTEGER NOT NULL DEFAULT 1'),
            ('assisted_voice_consent_at', 'TEXT'),
        ]:
            if col not in pat_cols:
                con.execute(f'ALTER TABLE patients ADD COLUMN {col} {ddl}')

        staff_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(staff_accounts)')}
        for col, ddl in [
            ('full_name', "TEXT NOT NULL DEFAULT ''"),
            ('locality', "TEXT NOT NULL DEFAULT ''"),
            ('availability_status', "TEXT NOT NULL DEFAULT 'available'"),
            ('work_phone_sealed', "TEXT NOT NULL DEFAULT ''"),
            ('max_active_patients', 'INTEGER NOT NULL DEFAULT 30'),
            ('referral_consent', 'INTEGER NOT NULL DEFAULT 0'),
            ('is_primary_designated', 'INTEGER NOT NULL DEFAULT 0'),
            ('is_secondary_designated', 'INTEGER NOT NULL DEFAULT 0'),
        ]:
            if col not in staff_cols:
                con.execute(f'ALTER TABLE staff_accounts ADD COLUMN {col} {ddl}')

        # Seed primary designated healthcare contact (+919880558995) in DB if approved worker exists without a phone
        try:
            primary_phone = os.getenv('PRIMARY_HEALTHCARE_PHONE', '+919880558995').strip()
            if primary_phone:
                hw = one(con, "SELECT id, work_phone_sealed FROM staff_accounts WHERE role='health_worker' AND status='approved' ORDER BY is_primary_designated DESC, id ASC LIMIT 1")
                if hw and not (hw['work_phone_sealed'] or '').strip():
                    con.execute(
                        "UPDATE staff_accounts SET work_phone_sealed=?, referral_consent=1, is_primary_designated=1, availability_status='available', full_name=CASE WHEN full_name='' THEN 'Assigned Healthcare Worker' ELSE full_name END, updated_at=? WHERE id=?",
                        (seal_text(primary_phone, associated='staff-phone:' + hw['id']), now(), hw['id']),
                    )
        except Exception:
            pass

        sess_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(sessions)')}
        for col, ddl in [
            ('assisted_by_staff_id', 'TEXT REFERENCES staff_accounts(id)'),
            ('patient_id', 'TEXT REFERENCES patients(id)'),
        ]:
            if col not in sess_cols:
                con.execute(f'ALTER TABLE sessions ADD COLUMN {col} {ddl}')

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def ensure_prompt16_schema(connection: sqlite3.Connection | None = None) -> None:
    """Safe, idempotent schema migrations for Prompt 16 (Family Support & Postpartum Wellness)."""
    def _run(con: sqlite3.Connection):
        con.execute("INSERT OR IGNORE INTO roles(name) VALUES('husband')")
        mp_cols = {row['name'] for row in rows(con, 'PRAGMA table_info(mother_profiles)')}
        if 'husband_suggestion_declined' not in mp_cols:
            con.execute('ALTER TABLE mother_profiles ADD COLUMN husband_suggestion_declined INTEGER NOT NULL DEFAULT 0')

        con.execute('''CREATE TABLE IF NOT EXISTS husband_contacts (
            id TEXT PRIMARY KEY,
            mother_user_id TEXT NOT NULL UNIQUE REFERENCES auth_users(id) ON DELETE CASCADE,
            patient_id TEXT REFERENCES patients(id) ON DELETE SET NULL,
            husband_name TEXT NOT NULL,
            phone_sealed TEXT NOT NULL,
            preferred_language TEXT NOT NULL DEFAULT 'en',
            phone_verification_status TEXT NOT NULL DEFAULT 'unverified',
            linked_user_id TEXT REFERENCES auth_users(id) ON DELETE SET NULL,
            recipient_verified INTEGER NOT NULL DEFAULT 0,
            sharing_enabled INTEGER NOT NULL DEFAULT 1,
            withdrawn_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_hc_linked_user ON husband_contacts(linked_user_id)')

        con.execute('''CREATE TABLE IF NOT EXISTS husband_invitations (
            id TEXT PRIMARY KEY,
            husband_contact_id TEXT NOT NULL REFERENCES husband_contacts(id) ON DELETE CASCADE,
            mother_user_id TEXT NOT NULL REFERENCES auth_users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'PENDING',
            expires_at TEXT NOT NULL,
            accepted_by_user_id TEXT REFERENCES auth_users(id) ON DELETE SET NULL,
            accepted_at TEXT,
            created_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_hinv_contact ON husband_invitations(husband_contact_id, status)')

        con.execute('''CREATE TABLE IF NOT EXISTS husband_shares (
            id TEXT PRIMARY KEY,
            mother_user_id TEXT NOT NULL REFERENCES auth_users(id) ON DELETE CASCADE,
            husband_contact_id TEXT NOT NULL REFERENCES husband_contacts(id) ON DELETE CASCADE,
            source_type TEXT NOT NULL,
            source_id TEXT,
            summary_sealed TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'en',
            content_version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'DRAFT',
            expires_at TEXT,
            approved_at TEXT,
            viewed_at TEXT,
            revoked_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_hshr_mother ON husband_shares(mother_user_id, status)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_hshr_contact ON husband_shares(husband_contact_id, status)')

        con.execute('''CREATE TABLE IF NOT EXISTS husband_share_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mother_user_id TEXT NOT NULL,
            husband_contact_id TEXT,
            share_id TEXT,
            actor_user_id TEXT NOT NULL,
            action TEXT NOT NULL,
            content_version INTEGER NOT NULL DEFAULT 1,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS ix_hsa_mother ON husband_share_audit(mother_user_id, id)')

        con.execute('''CREATE TABLE IF NOT EXISTS wellness_videos (
            id TEXT PRIMARY KEY,
            video_id TEXT NOT NULL UNIQUE,
            url TEXT NOT NULL,
            thumbnail_url TEXT NOT NULL,
            title TEXT NOT NULL,
            publisher TEXT NOT NULL,
            duration TEXT NOT NULL,
            language TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            recovery_suitability TEXT NOT NULL,
            restrictions TEXT NOT NULL DEFAULT '',
            safety_guidance TEXT NOT NULL,
            source_verified_at TEXT NOT NULL,
            clinical_review_status TEXT NOT NULL DEFAULT 'pending_clinical_review',
            is_available INTEGER NOT NULL DEFAULT 1,
            disabled_reason TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )''')

        verified_seed = [
            ('WV-ipnjIaxnGPo', 'ipnjIaxnGPo', 'https://www.youtube.com/watch?v=ipnjIaxnGPo', 'https://i.ytimg.com/vi/ipnjIaxnGPo/hqdefault.jpg',
             'Post-Natal Physiotherapy and Exercise Class: Stretches', 'Western Sydney Health', '2:42', 'en', 'postpartum_recovery',
             'Hospital women’s health physiotherapy class demonstrating gentle postnatal stretches.', 'early_gentle_with_clearance',
             'avoid_if_acute_pain_or_bleeding', 'Stop immediately if you feel pain, dizziness, wound pulling, or increased bleeding. Obtain medical clearance after C-section or complications.'),
            ('WV-s1bygpnK7fk', 's1bygpnK7fk', 'https://www.youtube.com/watch?v=s1bygpnK7fk', 'https://i.ytimg.com/vi/s1bygpnK7fk/hqdefault.jpg',
             'Exercises to restore your core after pregnancy', 'Sharp HealthCare', '8:42', 'en', 'postpartum_recovery',
             'Hospital physical therapy guidance on gentle core reconnection after delivery.', 'after_medical_clearance',
             'c_section_requires_clearance,diastasis_caution', 'Do not perform strenuous core exercises before your doctor or physiotherapist confirms wound healing and core readiness.'),
            ('WV-IcqEQZafX1U', 'IcqEQZafX1U', 'https://www.youtube.com/watch?v=IcqEQZafX1U', 'https://i.ytimg.com/vi/IcqEQZafX1U/hqdefault.jpg',
             'How To Strengthen Your Pelvic Floor After Pregnancy: 6 Postpartum Exercises You Can Do at Home', 'The Physical Therapy and Wellness Channel', '13:57', 'en', 'pelvic_floor',
             'Physiotherapist-guided gentle pelvic floor strengthening exercises.', 'after_medical_clearance',
             'avoid_if_pelvic_pain_or_prolapse_heaviness', 'Stop if you experience pelvic pain, heaviness, or urinary symptoms, and seek an in-person pelvic floor physiotherapy assessment.'),
            ('WV-fcIq0GpgE4g', 'fcIq0GpgE4g', 'https://www.youtube.com/watch?v=fcIq0GpgE4g', 'https://i.ytimg.com/vi/fcIq0GpgE4g/hqdefault.jpg',
             'Post-Natal Physiotherapy and Exercise Class: Pelvic Floor Information', 'Western Sydney Health', '1:49', 'en', 'pelvic_floor',
             'Hospital physiotherapy overview explaining safe postpartum pelvic floor awareness.', 'all_stages_educational',
             '', 'Educational guidance only; consult your clinician before starting physical exercises if you had tearing, stitches, or surgery.'),
            ('WV-IYce-NZJ7n8', 'IYce-NZJ7n8', 'https://www.youtube.com/watch?v=IYce-NZJ7n8', 'https://i.ytimg.com/vi/IYce-NZJ7n8/hqdefault.jpg',
             'Maternal Mental Health Service: Muscle relaxation meditation', 'Leicestershire Partnership NHS Trust', '9:15', 'en', 'guided_meditation',
             'NHS Maternal Mental Health Service guided progressive muscle relaxation meditation.', 'all_stages_relaxation',
             '', 'Relaxation supports comfort alongside care, but is not a treatment for postpartum depression. Reach out to a clinician if distress persists.'),
            ('WV-GqfrbGtorBE', 'GqfrbGtorBE', 'https://www.youtube.com/watch?v=GqfrbGtorBE', 'https://i.ytimg.com/vi/GqfrbGtorBE/hqdefault.jpg',
             'NHS Videos - Relaxation - Breathing Techniques', 'Coventry and Warwickshire Partnership NHS Trust', '2:09', 'en', 'breathing_relaxation',
             'Short NHS breathing technique video for calming nervous system tension.', 'all_stages_relaxation',
             '', 'Breathe comfortably without forcing breath holds. Stop if you feel lightheaded.'),
            ('WV-3gs57yjh6Xc', '3gs57yjh6Xc', 'https://www.youtube.com/watch?v=3gs57yjh6Xc', 'https://i.ytimg.com/vi/3gs57yjh6Xc/hqdefault.jpg',
             'Mindfulness Breathing Exercise for Postpartum Moms | MamasteFit', 'MamasteFit', '9:21', 'en', 'breathing_relaxation',
             'Mindfulness and gentle ribcage breathing designed for postpartum mothers.', 'all_stages_relaxation',
             '', 'General relaxation activity only; not a substitute for medical or mental health care.'),
            ('WV-pUE1ybV84iQ', 'pUE1ybV84iQ', 'https://www.youtube.com/watch?v=pUE1ybV84iQ', 'https://i.ytimg.com/vi/pUE1ybV84iQ/hqdefault.jpg',
             'Postpartum Yoga For Better Sleep - 10 Min Gentle Yoga for Relaxation - Yoga with Yana', 'Yoga with Yana', '10:51', 'en', 'sleep_relaxation',
             'Gentle 10-minute restorative yoga sequence aimed at easing tension before rest.', 'after_medical_clearance',
             'c_section_requires_clearance,avoid_if_acute_pain_or_bleeding', 'Skip any pose that pulls on a healing incision or pelvic floor. Rest instead if fatigued or bleeding.'),
            ('WV-HZM8Yr8s8Ns', 'HZM8Yr8s8Ns', 'https://www.youtube.com/watch?v=HZM8Yr8s8Ns', 'https://i.ytimg.com/vi/HZM8Yr8s8Ns/hqdefault.jpg',
             'Postpartum Yoga for Anxiety and Stress- Yoga for New Moms: Ep.13 -Yoga with Yana', 'Yoga with Yana', '26:54', 'en', 'stress_anxiety',
             'Gentle movement and breathing sequence focused on releasing tension and stress.', 'after_medical_clearance',
             'c_section_requires_clearance,avoid_if_acute_pain_or_bleeding', 'Wellness movement does not treat clinical anxiety or depression. Contact a healthcare professional if anxiety feels overwhelming.'),
            ('WV-IwSy105hNIg', 'IwSy105hNIg', 'https://www.youtube.com/watch?v=IwSy105hNIg', 'https://i.ytimg.com/vi/IwSy105hNIg/hqdefault.jpg',
             'Postnatal Yoga For A Restful Deep Sleep (12-Min Diastasis Recti Safe)', 'Pregnancy and Postpartum TV', '12:59', 'en', 'postpartum_yoga',
             'Diastasis-recti-mindful gentle postnatal yoga for relaxation and sleep.', 'after_medical_clearance',
             'c_section_requires_clearance,diastasis_caution', 'Confirm individual medical clearance with your doctor or physiotherapist before starting postnatal yoga.'),
            ('WV-p6lcJFwsbWA', 'p6lcJFwsbWA', 'https://www.youtube.com/watch?v=p6lcJFwsbWA', 'https://i.ytimg.com/vi/p6lcJFwsbWA/hqdefault.jpg',
             'C - ಸೆಕ್ಷನ್ ಡೆಲಿವರಿ ನಂತರ ಯೋಗ | Yoga After C-Section in Kannada | Recovery Tips & Safe Asanas', 'Manjula Yoga | Online Classes ನಮ್ಮ ಕನ್ನಡದಲ್ಲಿ', '11:48', 'kn', 'postpartum_yoga',
             'Kannada guidance on gentle recovery considerations and when to resume yoga after C-section.', 'after_medical_clearance',
             'c_section_requires_clearance', 'ಸಿ-ಸೆಕ್ಷನ್ ನಂತರ ಯಾವುದೇ ಯೋಗ ಅಥವಾ ವ್ಯಾಯಾಮ ಆರಂಭಿಸುವ ಮೊದಲು ನಿಮ್ಮ ವೈದ್ಯರ ಅನುಮತಿ ಪಡೆಯಿರಿ.'),
            ('WV-H5f2TtZ_Tc8', 'H5f2TtZ_Tc8', 'https://www.youtube.com/watch?v=H5f2TtZ_Tc8', 'https://i.ytimg.com/vi/H5f2TtZ_Tc8/hqdefault.jpg',
             '[Kannada] Yoga for New Mums | Yoga for Mummy Tummy | Post Natal Yoga', 'Dr Jasmine D Souza', '25:20', 'kn', 'breathing_relaxation',
             'Kannada postnatal yoga and breathing guidance presented by a clinician.', 'after_medical_clearance',
             'c_section_requires_clearance,avoid_if_acute_pain_or_bleeding', 'ನೋವು, ತಲೆಸುತ್ತು ಅಥವಾ ರಕ್ತಸ್ರಾವ ಇದ್ದರೆ ತಕ್ಷಣ ನಿಲ್ಲಿಸಿ ಮತ್ತು ವೈದ್ಯರನ್ನು ಸಂಪರ್ಕಿಸಿ.'),
        ]
        for row_v in verified_seed:
            con.execute('''INSERT OR IGNORE INTO wellness_videos(
                id, video_id, url, thumbnail_url, title, publisher, duration, language, category,
                description, recovery_suitability, restrictions, safety_guidance,
                source_verified_at, clinical_review_status, is_available, disabled_reason, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'2026-12-04','pending_clinical_review',1,'',?)''', (*row_v, now()))

    if connection is not None:
        _run(connection)
    else:
        with db() as con:
            _run(con)


def one(con, sql: str, args: tuple = ()):
    return con.execute(sql,args).fetchone()


def rows(con, sql: str,args: tuple=()):
    return con.execute(sql,args).fetchall()


def check_db() -> None:
    if os.getenv('MAASAATHI_DEMO_FEATURES','0') != '0':
        raise RuntimeError('Demo mode is prohibited in this integration')
    if not DB_PATH.exists():
        raise RuntimeError(f'Real-mode database not found at {DB_PATH}. Do not point to the uploaded demo DB.')
    if os.name != 'nt' and DB_PATH.stat().st_mode & 0o002:
        raise RuntimeError('Database is world-writable; change file permissions')
    with db() as con:
        mode=one(con,"SELECT value FROM app_meta WHERE key='data_mode'")
        if not mode or mode['value']!='real':
            raise RuntimeError('Refusing to open demo-locked database; use maasaathi_real.db')
        for name in ('auth_users','reports','messages','cases','staff_accounts'):
            r=one(con,f'SELECT COUNT(*) AS total FROM {name} WHERE is_synthetic=1') if name!='messages' else None
            if r and r['total']: raise RuntimeError('Synthetic records detected; refusing real-mode startup')
    config_secret()
    if os.getenv('MAASAATHI_ENV','development') == 'production':
        if os.getenv('COOKIE_SECURE')!='1' or not os.getenv('FRONTEND_BASE_URL','').startswith('https://'):
            raise RuntimeError('Production requires secure cookies and HTTPS')


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(session_token: str) -> str:
    return hmac.new(config_secret(), ('csrf:'+session_token).encode(),hashlib.sha256).hexdigest()


def session_payload(request: Request, *, optional: bool=False) -> dict | None:
    token=request.cookies.get('maasaathi_session','')
    if not token:
        if optional:return None
        raise HTTPException(401,'Sign in required')
    with db() as con:
        record=one(con,'''SELECT s.*, u.email,u.display_name,u.account_type,u.google_sub
         FROM auth_sessions s JOIN auth_users u ON s.user_id=u.id
         WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>? AND s.idle_expires_at>?''',(digest(token),now(),now()))
        if not record:
            if optional:return None
            raise HTTPException(401,'Session expired. Please sign in again.')
        con.execute('UPDATE auth_sessions SET last_seen_at=?,idle_expires_at=? WHERE token_hash=?',(now(),date_after(minutes=60),digest(token)))
        value=dict(record)
        value['session_token']=token
        if one(con, 'SELECT 1 FROM husband_contacts WHERE linked_user_id=?', (value['user_id'],)):
            value['account_type'] = 'husband'
        if value['account_type']=='staff':
            role=one(con,'SELECT * FROM staff_accounts WHERE user_id=?',(value['user_id'],))
            if not role or role['status']!='approved' or role['is_synthetic']:
                raise HTTPException(403,'Staff account is not approved')
            value['staff_account_id']=role['id']; value['staff_role']=role['role']; value['staff_status']=role['status']
        else:
            value['staff_account_id']=None; value['staff_role']=None; value['staff_status']=None
        return value


def role_name(user: dict) -> str:
    if user['account_type']=='mother': return 'mother'
    if user['account_type']=='husband': return 'husband'
    return {'health_worker':'worker','care_coordinator':'clinician','clinician':'clinician','lactation_professional':'clinician','admin':'admin','auditor':'auditor'}.get(user['staff_role'],'staff_pending')


def permissions(user: dict) -> list[str]:
    if user['account_type'] in ('mother', 'husband'): return []
    with db() as con:
        return [r['permission'] for r in rows(con,'SELECT permission FROM role_permissions WHERE role=?',(user['staff_role'],))]


def actor(request: Request, permission: str | None=None, *, mother: bool=False) -> dict:
    user=session_payload(request)
    if mother and user['account_type']!='mother': raise HTTPException(403,'Only mothers can access this information')
    if permission and permission not in permissions(user): raise HTTPException(403,'Access not permitted')
    return user


def has_consent(con, owner: str, consent_type: str) -> bool:
    entry=one(con,'SELECT granted FROM consent_events WHERE mother_user_id=? AND consent_type=? ORDER BY id DESC LIMIT 1',(owner,consent_type))
    return bool(entry and entry['granted'])


def require_consent(con, owner: str, consent_type: str):
    if not has_consent(con,owner,consent_type): raise HTTPException(403,f'Enable {consent_type.replace("_"," ")} in Privacy & consent first')


def blocked_for_deletion(con, user_id: str):
    if one(con,"SELECT id FROM data_requests WHERE mother_user_id=? AND request_type='deletion' AND status='REQUESTED'",(user_id,)):
        raise HTTPException(403,'Account deletion is pending; processing is stopped')


def audit(con, user: dict|None, action: str,target_type: str='',target_id: str='', outcome: str='success',detail: str=''):
    # No patient messages, reports, names, symptoms, tokens or passwords in audit details.
    con.execute('''INSERT INTO audit_log(occurred_at,actor_user_id,actor_role,action,target_type,target_id,outcome,detail)
      VALUES (?,?,?,?,?,?,?,?)''',(now(),user.get('user_id') if user else None, role_name(user) if user else None,action,target_type,target_id,outcome,detail[:120]))


password_hasher=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=2)

def password_hash(password: str) -> str:
    if len(password)<14: raise ValueError('Password must be at least 14 characters')
    return password_hasher.hash(password)

def mother_password_hash(password: str) -> str:
    if len(password)<8: raise ValueError('Password must be at least 8 characters')
    return password_hasher.hash(password)

def password_valid(stored: str, password: str) -> bool:
    try: return password_hasher.verify(stored,password)
    except Exception: return False


def set_cookies(response, token: str, remember_me: bool = True):
    secure=os.getenv('COOKIE_SECURE','0')=='1'
    max_age = 30*86400 if remember_me else None
    response.set_cookie('maasaathi_session', token,httponly=True,secure=secure,samesite='lax',path='/',max_age=max_age)
    response.set_cookie('maasaathi_csrf',csrf_for(token),httponly=False,secure=secure,samesite='lax',path='/',max_age=max_age)


def clear_cookies(response):
    response.delete_cookie('maasaathi_session',path='/')
    response.delete_cookie('maasaathi_csrf',path='/')


def create_session(con,user_id: str, assurance: str='password', remember_me: bool = True) -> str:
    token=secrets.token_urlsafe(48)
    days = 30 if remember_me else 1
    con.execute('''INSERT INTO auth_sessions(token_hash,user_id,created_at,expires_at,idle_expires_at,last_seen_at,identity_assurance,ip_hash)
    VALUES(?,?,?,?,?,?,?,?)''',(digest(token),user_id,now(),date_after(days=days),date_after(minutes=60),now(),assurance,''))
    return token


def auth_response(user: dict) -> dict[str, Any]:
    return dict(id=user['user_id'],email=user['email'],name=user['display_name'],role=role_name(user),
       account_type=user['account_type'],staff_role=user['staff_role'],staff_status=user['staff_status'],
       identity_assurance_required=False,permissions=permissions(user),data_mode='real',
       csrf_token=csrf_for(user['session_token']))
