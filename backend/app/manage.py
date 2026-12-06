"""Explicit staff credential provisioning; requires an operator and chosen password."""
import argparse
import base64
import getpass
import os
import secrets
from .core import db,one,now,new_id,password_hash,check_db


def main():
    p=argparse.ArgumentParser(description='MaaSaathi real-service administrative operations')
    s=p.add_subparsers(dest='command',required=True)
    s.add_parser('generate-report-key')
    staff=s.add_parser('create-staff',help='Operator-confirmed staff account provisioning, not self-registration')
    staff.add_argument('--email',required=True); staff.add_argument('--role',choices=['health_worker','clinician','lactation_professional','care_coordinator','admin','auditor'],required=True)
    password=s.add_parser('set-staff-password',help='Set/rotate password for approved staff account')
    password.add_argument('--email',required=True)
    args=p.parse_args()
    if args.command=='generate-report-key':
        print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode());return
    check_db()
    email=args.email.strip().lower()
    pw=getpass.getpass('Staff password (14+ chars, not displayed): ')
    confirm=getpass.getpass('Confirm password: ')
    if pw!=confirm: raise SystemExit('Passwords do not match')
    value=password_hash(pw)
    with db() as con:
        if args.command=='create-staff':
            if one(con,'SELECT id FROM auth_users WHERE email=? AND account_type=?',(email,'mother')):
                raise SystemExit('This email already belongs to a mother; choose a distinct staff identity')
            old=one(con,'SELECT id,user_id FROM staff_accounts WHERE email=?',(email,))
            uid=old['user_id'] if old and old['user_id'] else new_id('STAFFUSER')
            if not old or not old['user_id']:
                con.execute('INSERT INTO auth_users(id,google_sub,email,display_name,account_type,is_synthetic,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?)',
                  (uid,'staff:'+new_id('LOCAL'),email,email,'staff',now(),now()))
            if old:
                con.execute('UPDATE staff_accounts SET user_id=?,role=?,status=?,approved_at=?,updated_at=? WHERE id=?',
                    (uid,args.role,'approved',now(),now(),old['id']))
            else:
                con.execute('INSERT INTO staff_accounts(id,email,user_id,role,status,created_via,is_synthetic,approved_at,created_at,updated_at) VALUES(?,?,?,?,?,?,0,?,?,?)',
                   (new_id('STAFF'),email,uid,args.role,'approved','bootstrap',now(),now(),now()))
        else:
            entry=one(con,'SELECT status FROM staff_accounts WHERE email=?',(email,))
            if not entry or entry['status']!='approved': raise SystemExit('Staff account must be approved first')
        con.execute('INSERT INTO staff_password_credentials(email,password_hash,failed_attempts,locked_until,updated_at) VALUES(?,?,0,NULL,?) ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash,failed_attempts=0,locked_until=NULL,updated_at=excluded.updated_at',(email,value,now()))
        if args.command=='set-staff-password':
            con.execute('UPDATE auth_sessions SET revoked_at=?,revoked_reason=? WHERE user_id=(SELECT user_id FROM staff_accounts WHERE email=?) AND revoked_at IS NULL',(now(),'password_rotation',email))
    print('Credential provisioned for',email,'; no default/test password created.')

if __name__=='__main__': main()
