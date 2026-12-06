import shutil
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app import core
from app.main import app
from app.seed_dev_staff import seed_dev_staff


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / 'test_seed.db'
    shutil.copy2(Path(__file__).parents[1] / 'maasaathi_real.db', db_path)
    monkeypatch.setattr(core, 'DB_PATH', db_path)
    monkeypatch.setenv('MAASAATHI_DB', str(db_path))
    monkeypatch.setenv('MAASAATHI_DEMO_FEATURES', '0')
    monkeypatch.setenv('APP_SESSION_SECRET', 'only-for-test-fixture-' + ('S' * 64))
    monkeypatch.setenv('COOKIE_SECURE', '0')
    with core.db() as con:
        core.ensure_mother_auth_schema(con)
    with TestClient(app) as client:
        yield client


def test_seed_dev_staff_refuses_production_and_unconfirmed(env, monkeypatch):
    monkeypatch.setenv('MAASAATHI_ENV', 'production')
    monkeypatch.setenv('MAASAATHI_SEED_DEV_STAFF', '1')
    with pytest.raises(RuntimeError, match='production'):
        seed_dev_staff(write_credentials_file=False)

    monkeypatch.setenv('MAASAATHI_ENV', 'development')
    monkeypatch.setenv('MAASAATHI_SEED_DEV_STAFF', '0')
    with pytest.raises(RuntimeError, match='MAASAATHI_SEED_DEV_STAFF=1'):
        seed_dev_staff(write_credentials_file=False)


def test_seed_dev_staff_idempotent_login_rbac_and_remember_me(env, monkeypatch):
    monkeypatch.setenv('MAASAATHI_ENV', 'development')
    monkeypatch.setenv('MAASAATHI_SEED_DEV_STAFF', '1')

    first = seed_dev_staff(reset_passwords=True, write_credentials_file=False)
    assert len(first) == 6
    assert len({r['password'] for r in first}) == 6

    # Second run is idempotent and does not duplicate rows
    second = seed_dev_staff(reset_passwords=False, write_credentials_file=False)
    assert len(second) == 6
    with core.db() as con:
        emails = [r['email'] for r in core.rows(con, "SELECT email FROM staff_accounts WHERE email LIKE '%.dev@maasaathi.local'")]
        assert len(emails) == 6

    for item in first:
        env.cookies.clear()
        res = env.post('/api/auth/staff/login', json={'email': item['email'], 'password': item['password'], 'remember_me': True})
        assert res.status_code == 200
        assert 'max-age=2592000' in '; '.join(res.headers.get_list('set-cookie')).lower()

        me = env.get('/api/auth/me')
        assert me.status_code == 200
        assert me.json()['staff_role'] == item['role']
        csrf = me.json()['csrf_token']

        if item['role'] == 'health_worker':
            assert env.get('/api/worker/patients').status_code == 200
            assert env.get('/api/admin/staff/accounts').status_code == 403
        elif item['role'] in ('care_coordinator', 'clinician', 'lactation_professional'):
            assert env.get('/api/cases').status_code == 200
            assert env.get('/api/admin/staff/accounts').status_code == 403
        elif item['role'] == 'admin':
            assert env.get('/api/admin/staff/accounts').status_code == 200
            assert env.get('/api/mothers/profile').status_code == 403
        elif item['role'] == 'auditor':
            assert env.get('/api/admin/audit').status_code == 200
            assert env.get('/api/cases').status_code == 403

        assert env.post('/api/auth/logout', headers={'X-CSRF-Token': csrf}).status_code == 200
        assert env.get('/api/auth/me').status_code == 401
