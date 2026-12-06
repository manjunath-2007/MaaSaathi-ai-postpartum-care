/** Client-side route gating mirrors — but never replaces — server-side authorization. */
export type AccessUser = {
  role: string;
  account_type?: 'mother' | 'staff' | 'husband';
  staff_status?: string | null;
  permissions?: string[];
  identity_assurance_required?: boolean;
} | null;

export type Access = 'ok' | 'signin' | 'denied' | 'pending';

export const PUBLIC_ROUTES = new Set(['/', '/how-it-works', '/sign-in', '/worker', '/care-team/apply', '/staff/accept', '/family-support/accept']);

const has = (user: AccessUser, permission: string) => !!user?.permissions?.includes(permission);

export function publicStaffLinksVisible(user: AccessUser, loading: boolean): boolean {
  return !loading && user?.account_type !== 'mother' && user?.account_type !== 'husband';
}

export function accessFor(path: string, user: AccessUser): Access {
  if (PUBLIC_ROUTES.has(path)) return 'ok';
  if (path === '/staff/status') return user ? 'ok' : 'signin';
  const mother = path.startsWith('/mother/');
  const husband = path === '/family-support';
  const worker = path.startsWith('/worker/');
  const care = path === '/care-team' || path.startsWith('/care-team/case/');
  const admin = path.startsWith('/admin/');
  if (!mother && !husband && !worker && !care && !admin) return 'ok';
  if (!user) return 'signin';
  if (user.account_type === 'staff' && (user.staff_status !== 'approved' || user.identity_assurance_required)) return 'pending';
  if (husband) return user.role === 'husband' ? 'ok' : 'denied';
  if (mother) return user.role === 'mother' ? 'ok' : 'denied';
  if (worker) return has(user, 'case.read.assigned') || has(user, 'enrolment.create') ? 'ok' : 'denied';
  if (care) return has(user, 'case.read.assigned') || has(user, 'case.read.all') ? 'ok' : 'denied';
  return has(user, 'staff.manage') || has(user, 'staff.applications.review') || has(user, 'audit.read') ? 'ok' : 'denied';
}

export function homeFor(user: AccessUser): string {
  if (!user) return '/sign-in';
  if (user.role === 'husband') return '/family-support';
  if (user.role === 'mother') return '/mother/home';
  if (user.account_type === 'staff' && (user.staff_status !== 'approved' || user.identity_assurance_required)) return '/staff/status';
  if (user.role === 'worker') return '/worker/dashboard';
  if (user.role === 'auditor') return '/admin/staff';
  return '/care-team';
}
