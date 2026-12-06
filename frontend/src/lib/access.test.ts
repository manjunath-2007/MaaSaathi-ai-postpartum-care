import { describe, expect, it } from 'vitest';
import { accessFor, homeFor, publicStaffLinksVisible } from './access';

const mother = { role: 'mother', account_type: 'mother' as const, permissions: [] };
const worker = { role: 'worker', account_type: 'staff' as const, staff_status: 'approved', permissions: ['case.read.assigned', 'enrolment.create'] };
const pending = { role: 'staff_pending', account_type: 'staff' as const, staff_status: 'pending_review', permissions: [] };
const admin = { role: 'admin', account_type: 'staff' as const, staff_status: 'approved', permissions: ['case.read.all', 'staff.manage', 'staff.applications.review', 'audit.read'] };
const auditor = { role: 'auditor', account_type: 'staff' as const, staff_status: 'approved', permissions: ['audit.read'] };

describe('route access', () => {
  it('hides staff entry points for signed-in mothers', () => {
    expect(publicStaffLinksVisible(mother, false)).toBe(false);
    expect(publicStaffLinksVisible(mother, true)).toBe(false);
    expect(publicStaffLinksVisible(null, true)).toBe(false);
    expect(publicStaffLinksVisible(null, false)).toBe(true);
    expect(publicStaffLinksVisible(worker, false)).toBe(true);
  });
  it('keeps public routes public', () => {
    expect(accessFor('/care-team/apply', null)).toBe('ok');
    expect(accessFor('/worker', null)).toBe('ok');
  });
  it('requires sign-in for workspaces', () => {
    expect(accessFor('/mother/home', null)).toBe('signin');
    expect(accessFor('/admin/staff', null)).toBe('signin');
  });
  it('separates mothers and staff', () => {
    expect(accessFor('/mother/talk', mother)).toBe('ok');
    expect(accessFor('/care-team', mother)).toBe('denied');
    expect(accessFor('/mother/talk', worker)).toBe('denied');
    expect(accessFor('/worker/dashboard', worker)).toBe('ok');
    expect(accessFor('/admin/staff', worker)).toBe('denied');
  });
  it('keeps privacy and reports mother-only', () => {
    expect(accessFor('/mother/privacy', mother)).toBe('ok');
    expect(accessFor('/mother/privacy', worker)).toBe('denied');
    expect(accessFor('/mother/reports', admin)).toBe('denied');
    expect(accessFor('/mother/privacy', null)).toBe('signin');
  });
  it('holds pending staff on the status page', () => {
    expect(accessFor('/care-team', pending)).toBe('pending');
    expect(homeFor(pending)).toBe('/staff/status');
  });
  it('lets admins and auditors into admin only', () => {
    expect(accessFor('/admin/staff', admin)).toBe('ok');
    expect(accessFor('/admin/staff', auditor)).toBe('ok');
    expect(accessFor('/care-team', auditor)).toBe('denied');
    expect(homeFor(auditor)).toBe('/admin/staff');
  });
});
