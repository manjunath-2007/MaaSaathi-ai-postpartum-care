import { useEffect, useState } from 'react';
import { ClipboardCheck, ScrollText, UserCog, UserPlus } from 'lucide-react';
import { PageTop, WorkspaceShell } from '../components/Shells';
import { Badge, Button, EmptyStateCard, Field, Notice, SelectField } from '../components/ui';
import { useI18n } from '../i18n';
import { services, type AuditRow, type AuthUser, type StaffAccount, type StaffApplication, type StaffRole } from '../integrations/api/services';

const ROLE_LABEL: Record<StaffRole, string> = {
  health_worker: 'Health worker', clinician: 'Clinician', lactation_professional: 'Lactation professional',
  care_coordinator: 'Care coordinator', admin: 'Administrator', auditor: 'Auditor',
};
const key = () => (crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`).replace(/[^a-zA-Z0-9-]/g, '');
const errorText = (e: unknown) => e instanceof Error ? e.message : 'Something went wrong.';
type Tab = 'applications' | 'accounts' | 'invite' | 'audit';

export function AdminStaffPage({ user }: { user: AuthUser | null }) {
  const { text } = useI18n();
  const perms = new Set(user?.permissions ?? []);
  const tabs: [Tab, string, boolean][] = [
    ['applications', text('Applications', 'ಅರ್ಜಿಗಳು'), perms.has('staff.applications.review')],
    ['accounts', text('Staff accounts', 'ಸಿಬ್ಬಂದಿ ಖಾತೆಗಳು'), perms.has('staff.manage')],
    ['invite', text('Invite', 'ಆಹ್ವಾನ'), perms.has('staff.invite')],
    ['audit', text('Audit log', 'ಲೆಕ್ಕಪರಿಶೋಧನೆ'), perms.has('audit.read')],
  ];
  const available = tabs.filter(t => t[2]);
  const [tab, setTab] = useState<Tab>(available[0]?.[0] ?? 'audit');
  return <WorkspaceShell role="admin"><PageTop eyebrow={text('Administration', 'ಆಡಳಿತ')} title={text('Staff review and access', 'ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲನೆ ಮತ್ತು ಪ್ರವೇಶ')} description={text('Only approved staff can see records. Every decision here is written to the audit log.', 'ಅನುಮೋದಿತ ಸಿಬ್ಬಂದಿ ಮಾತ್ರ ದಾಖಲೆಗಳನ್ನು ನೋಡಬಹುದು. ಪ್ರತಿಯೊಂದು ನಿರ್ಧಾರ audit log‌ನಲ್ಲಿ ದಾಖಲಾಗುತ್ತದೆ.')} />
    <div className="status-row" role="tablist" style={{ marginBottom: 18, flexWrap: 'wrap' }}>{available.map(([id, label]) => <Button key={id} role="tab" aria-selected={tab === id} variant={tab === id ? 'primary' : 'secondary'} onClick={() => setTab(id)}>{label}</Button>)}</div>
    {tab === 'applications' && <ApplicationsTab />}
    {tab === 'accounts' && <AccountsTab self={user?.email ?? ''} />}
    {tab === 'invite' && <InviteTab />}
    {tab === 'audit' && <AuditTab />}
  </WorkspaceShell>;
}

function ApplicationsTab() {
  const { text } = useI18n();
  const [rows, setRows] = useState<StaffApplication[]>([]);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [invitation, setInvitation] = useState('');
  const load = () => services.admin.applications().then(r => { setRows(r); setError(''); }).catch(e => setError(errorText(e)));
  useEffect(() => { void load(); }, []);
  const decide = async (id: string, approve: boolean) => {
    const reason = (reasons[id] ?? '').trim();
    if (!approve && !reason) { setError(text('Add a reason before rejecting.', 'ತಿರಸ್ಕರಿಸುವ ಮೊದಲು ಕಾರಣ ಸೇರಿಸಿ.')); return; }
    setBusy(id); setError('');
    try { const result = approve ? await services.admin.approve(id, reason, key()) : await services.admin.reject(id, reason, key()); if (approve && 'accept_url' in result && typeof result.accept_url === 'string') setInvitation(result.accept_url); await load(); }
    catch (e) { setError(errorText(e)); } finally { setBusy(''); }
  };
  return <div className="card">{error && <Notice tone="danger">{error}</Notice>}{invitation && <Field label={text('One-time staff invitation link — share privately', 'ಸಿಬ್ಬಂದಿ ಆಹ್ವಾನ ಲಿಂಕ್')} value={invitation} readOnly onFocus={e => e.currentTarget.select()} />}
    {rows.length === 0 ? <EmptyStateCard icon={<ClipboardCheck size={23} />} title={text('No applications waiting', 'ಬಾಕಿ ಅರ್ಜಿಗಳಿಲ್ಲ')} description={text('New public applications appear here for review.', 'ಹೊಸ ಅರ್ಜಿಗಳು ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತವೆ.')} />
      : rows.map(r => <article className="card" key={r.id} style={{ marginTop: 12 }}>
        <div className="card-header"><div><h3>{r.full_name}</h3><p className="muted">{r.email} · {ROLE_LABEL[r.requested_role]}</p></div></div>
        <p>{r.organization || '—'} · {r.service_area}</p>
        <p className="muted">{text('Registration', 'ನೋಂದಣಿ')}: {r.registration_body || '—'} / {r.registration_number || '—'}</p>
        <Notice tone="warning">{text('Verify the registration with the issuing body before approving. Approval grants only this role’s minimum permissions.', 'ಅನುಮೋದಿಸುವ ಮೊದಲು ನೋಂದಣಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.')}</Notice>
        <Field label={text('Decision reason (required to reject)', 'ನಿರ್ಧಾರದ ಕಾರಣ')} value={reasons[r.id] ?? ''} onChange={e => setReasons({ ...reasons, [r.id]: e.target.value })} maxLength={500} />
        <div className="status-row"><Button onClick={() => void decide(r.id, true)} disabled={busy === r.id}>{text('Approve', 'ಅನುಮೋದಿಸಿ')}</Button><Button variant="danger" onClick={() => void decide(r.id, false)} disabled={busy === r.id}>{text('Reject', 'ತಿರಸ್ಕರಿಸಿ')}</Button></div>
      </article>)}</div>;
}

function AccountsTab({ self }: { self: string }) {
  const { text } = useI18n();
  const [rows, setRows] = useState<StaffAccount[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const load = () => services.admin.accounts().then(r => { setRows(r); setError(''); }).catch(e => setError(errorText(e)));
  useEffect(() => { void load(); }, []);
  const act = async (row: StaffAccount, action: 'approve' | 'suspend' | 'reinstate' | 'revoke' | 'sessions') => {
    let reason = '';
    if (action === 'suspend' || action === 'revoke') {
      reason = window.prompt(text('Reason (recorded in the audit log)', 'ಕಾರಣ')) ?? '';
      if (!reason.trim()) return;
    }
    setError(''); setNotice('');
    try {
      const result = action === 'sessions' ? await services.admin.revokeSessions(row.id) : await services.admin.setStatus(row.id, action, reason);
      setNotice(`${row.email}: ${action} · ${text('sessions ended', 'sessions ಮುಕ್ತಾಯ')}: ${result.sessions_revoked}`);
      await load();
    } catch (e) { setError(errorText(e)); }
  };
  const tone = (s: string) => s === 'approved' ? 'success' : s === 'suspended' || s === 'revoked' ? 'danger' : 'rose';
  return <div className="card">{error && <Notice tone="danger">{error}</Notice>}{notice && <Notice tone="success">{notice}</Notice>}
    {rows.length === 0 ? <EmptyStateCard icon={<UserCog size={23} />} title={text('No staff accounts yet', 'ಸಿಬ್ಬಂದಿ ಖಾತೆಗಳಿಲ್ಲ')} description={text('Approve an application or send an invitation.', 'ಅರ್ಜಿ ಅನುಮೋದಿಸಿ ಅಥವಾ ಆಹ್ವಾನ ಕಳುಹಿಸಿ.')} />
      : <div className="table-scroll"><table className="data-table"><thead><tr><th>{text('Email', 'ಇಮೇಲ್')}</th><th>{text('Role', 'ಪಾತ್ರ')}</th><th>{text('Status', 'ಸ್ಥಿತಿ')}</th><th>{text('Actions', 'ಕ್ರಿಯೆಗಳು')}</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}><td>{r.email}</td><td>{ROLE_LABEL[r.role]}</td><td><Badge tone={tone(r.status)}>{r.status}</Badge></td>
          <td>{r.email === self ? <span className="muted">{text('Your account', 'ನಿಮ್ಮ ಖಾತೆ')}</span> : <div className="status-row" style={{ flexWrap: 'wrap' }}>
            {r.status === 'pending_review' && <Button variant="secondary" onClick={() => void act(r, 'approve')}>{text('Approve', 'ಅನುಮೋದಿಸಿ')}</Button>}
            {['approved', 'pending_review', 'invited'].includes(r.status) && <Button variant="secondary" onClick={() => void act(r, 'suspend')}>{text('Suspend', 'ಅಮಾನತು')}</Button>}
            {r.status === 'suspended' && <Button variant="secondary" onClick={() => void act(r, 'reinstate')}>{text('Reinstate', 'ಮರುಸ್ಥಾಪಿಸಿ')}</Button>}
            {r.status !== 'revoked' && <Button variant="danger" onClick={() => void act(r, 'revoke')}>{text('Revoke', 'ರದ್ದುಮಾಡಿ')}</Button>}
            {r.linked && r.status !== 'revoked' && <Button variant="ghost" onClick={() => void act(r, 'sessions')}>{text('End sessions', 'Sessions ಮುಕ್ತಾಯ')}</Button>}
          </div>}</td></tr>)}</tbody></table></div>}</div>;
}

function InviteTab() {
  const { text } = useI18n();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<StaffRole>('health_worker');
  const [link, setLink] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError(''); setLink('');
    try { const result = await services.admin.invite(email, role); setLink(result.accept_url); setEmail(''); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  return <div className="card form-card"><form className="form-grid" onSubmit={e => void submit(e)}>
    <Field label={text('Staff email', 'ಸಿಬ್ಬಂದಿ ಇಮೇಲ್')} type="email" value={email} onChange={e => setEmail(e.target.value)} required />
    <SelectField label={text('Role', 'ಪಾತ್ರ')} value={role} onChange={e => setRole(e.target.value as StaffRole)}>{(Object.keys(ROLE_LABEL) as StaffRole[]).map(r => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}</SelectField>
    <Button type="submit" disabled={busy} icon={<UserPlus size={16} />}>{busy ? '…' : text('Create invitation', 'ಆಹ್ವಾನ ರಚಿಸಿ')}</Button></form>
    {error && <Notice tone="danger">{error}</Notice>}
    {link && <><Notice tone="warning">{text('Copy this link now and send it to the invitee through a trusted channel. It is shown only once, expires in 7 days, and still requires your approval after they accept. Email delivery is not configured yet.', 'ಈ ಲಿಂಕ್ ಒಮ್ಮೆ ಮಾತ್ರ ತೋರಿಸಲಾಗುತ್ತದೆ. 7 ದಿನಗಳಲ್ಲಿ ಅವಧಿ ಮುಗಿಯುತ್ತದೆ.')}</Notice><Field label={text('Invitation link', 'ಆಹ್ವಾನ ಲಿಂಕ್')} value={link} readOnly onFocus={e => e.currentTarget.select()} /></>}</div>;
}

function AuditTab() {
  const { text } = useI18n();
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [error, setError] = useState('');
  useEffect(() => { services.admin.audit(100).then(setRows).catch(e => setError(errorText(e))); }, []);
  return <div className="card">{error && <Notice tone="danger">{error}</Notice>}
    {rows.length === 0 ? <EmptyStateCard icon={<ScrollText size={23} />} title={text('No audit events', 'audit ಘಟನೆಗಳಿಲ್ಲ')} description="" />
      : <div className="table-scroll"><table className="data-table"><thead><tr><th>{text('Time', 'ಸಮಯ')}</th><th>{text('Action', 'ಕ್ರಿಯೆ')}</th><th>{text('Outcome', 'ಫಲಿತಾಂಶ')}</th><th>{text('Actor role', 'ಪಾತ್ರ')}</th><th>{text('Target', 'ಗುರಿ')}</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}><td>{new Date(r.occurred_at).toLocaleString()}</td><td>{r.action}</td><td><Badge tone={r.outcome === 'success' ? 'success' : 'danger'}>{r.outcome}</Badge></td><td>{r.actor_role ?? 'system'}</td><td>{r.target_type ?? ''} {r.target_id ?? ''}</td></tr>)}</tbody></table></div>}</div>;
}
