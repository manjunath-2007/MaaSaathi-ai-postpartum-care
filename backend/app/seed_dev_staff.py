"""Idempotent local development staff account seeding script.

Strictly restricted to explicit development environments; never creates default
accounts in production and never creates fake patients, reports, or cases.
"""
from __future__ import annotations
import argparse
import os
import secrets
from pathlib import Path

from .core import BASE, check_db, db, new_id, now, one, password_hash

DEV_STAFF_DEFINITIONS = [
    ('health_worker', 'asha.dev@maasaathi.local', 'ASHA / Health Worker', '/worker/dashboard'),
    ('care_coordinator', 'coordinator.dev@maasaathi.local', 'Care Coordinator', '/care-team'),
    ('clinician', 'clinician.dev@maasaathi.local', 'Clinician / Doctor', '/care-team'),
    ('lactation_professional', 'lactation.dev@maasaathi.local', 'Lactation Specialist', '/care-team'),
    ('admin', 'admin.dev@maasaathi.local', 'Administrator', '/admin/staff'),
    ('auditor', 'auditor.dev@maasaathi.local', 'Independent Auditor', '/admin/staff'),
]


def _generate_unique_password() -> str:
    # 18+ chars, satisfies 14-char minimum for staff Argon2 hashing
    return f"MsDev!{secrets.token_urlsafe(12)}"


def seed_dev_staff(*, reset_passwords: bool = False, write_credentials_file: bool = True) -> list[dict[str, str]]:
    env_mode = os.getenv('MAASAATHI_ENV', '').strip().lower()
    if env_mode == 'production':
        raise RuntimeError('Refusing to seed development staff accounts when MAASAATHI_ENV=production.')
    if env_mode != 'development':
        raise RuntimeError('Development seeding requires MAASAATHI_ENV=development.')
    if os.getenv('MAASAATHI_SEED_DEV_STAFF', '0') != '1':
        raise RuntimeError('Set MAASAATHI_SEED_DEV_STAFF=1 (or pass --confirm-dev) to explicitly enable dev seeding.')

    check_db()
    results: list[dict[str, str]] = []

    with db() as con:
        for role, email, label, dashboard in DEV_STAFF_DEFINITIONS:
            # Verify role exists in roles table
            role_row = one(con, 'SELECT name FROM roles WHERE name=?', (role,))
            if not role_row:
                raise RuntimeError(f'Role {role!r} does not exist in roles table.')

            # Preserve existing mother accounts if email somehow collided
            if one(con, "SELECT id FROM auth_users WHERE email=? AND account_type='mother'", (email,)):
                raise RuntimeError(f'Email {email} belongs to an existing mother account.')

            existing_staff = one(con, 'SELECT id, user_id, status FROM staff_accounts WHERE email=?', (email,))
            existing_cred = one(con, 'SELECT email FROM staff_password_credentials WHERE email=?', (email,))

            uid = existing_staff['user_id'] if existing_staff and existing_staff['user_id'] else new_id('STAFFUSER')
            if not existing_staff or not existing_staff['user_id']:
                if not one(con, 'SELECT id FROM auth_users WHERE id=?', (uid,)):
                    con.execute(
                        '''INSERT INTO auth_users(id, google_sub, email, display_name, account_type, is_synthetic, created_at, updated_at)
                           VALUES(?, ?, ?, ?, 'staff', 0, ?, ?)''',
                        (uid, 'staff:' + new_id('LOCAL'), email, label, now(), now()),
                    )

            if existing_staff:
                con.execute(
                    "UPDATE staff_accounts SET user_id=?, role=?, status='approved', approved_at=COALESCE(approved_at, ?), updated_at=? WHERE id=?",
                    (uid, role, now(), now(), existing_staff['id']),
                )
            else:
                con.execute(
                    '''INSERT INTO staff_accounts(id, email, user_id, role, status, created_via, is_synthetic, approved_at, created_at, updated_at)
                       VALUES(?, ?, ?, ?, 'approved', 'bootstrap', 0, ?, ?, ?)''',
                    (new_id('STAFF'), email, uid, role, now(), now(), now()),
                )

            if not existing_cred or reset_passwords:
                raw_pw = _generate_unique_password()
                pw_hash = password_hash(raw_pw)
                con.execute(
                    '''INSERT INTO staff_password_credentials(email, password_hash, failed_attempts, locked_until, updated_at)
                       VALUES(?, ?, 0, NULL, ?)
                       ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash, failed_attempts=0, locked_until=NULL, updated_at=excluded.updated_at''',
                    (email, pw_hash, now()),
                )
                pw_display = raw_pw
            else:
                pw_display = '(unchanged; pass --reset-passwords to rotate)'

            results.append({
                'role': role,
                'label': label,
                'email': email,
                'password': pw_display,
                'dashboard': dashboard,
            })

    if write_credentials_file:
        cred_path = BASE / '.dev_staff_credentials.md'
        has_new_passwords = any(not r['password'].startswith('(unchanged') for r in results)
        if has_new_passwords or not cred_path.exists():
            lines = [
                '# MaaSaathi Local Development Staff Credentials (Private — Excluded from Git)',
                '',
                '| Staff Role | Login Email | Password | Dashboard URL |',
                '|---|---|---|---|',
            ]
            for r in results:
                lines.append(f"| {r['label']} (`{r['role']}`) | `{r['email']}` | `{r['password']}` | `http://localhost:8000{r['dashboard']}` |")
            lines.extend([
                '',
                '## Recreate / Reset Command',
                '```powershell',
                'cd backend',
                '$env:PYTHONPATH="$PWD\\.venv\\Lib\\site-packages;$PWD"',
                'C:\\Users\\Manjunath\\AppData\\Local\\Programs\\Python\\Python313\\python.exe -m app.seed_dev_staff --confirm-dev --reset-passwords',
                '```',
            ])
            cred_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description='Seed local development staff accounts (development only).')
    parser.add_argument('--confirm-dev', action='store_true', help='Explicitly confirm development environment seeding')
    parser.add_argument('--reset-passwords', action='store_true', help='Rotate passwords for existing dev staff accounts')
    args = parser.parse_args()
    if args.confirm_dev:
        os.environ['MAASAATHI_SEED_DEV_STAFF'] = '1'
    rows_out = seed_dev_staff(reset_passwords=args.reset_passwords)
    print(f'Seeded/verified {len(rows_out)} development staff accounts. Credentials saved to backend/.dev_staff_credentials.md')


if __name__ == '__main__':
    main()
