import { useEffect, useState } from 'react';
import { Clock, ShieldAlert, ShieldCheck } from 'lucide-react';
import { PageTop, PublicShell } from '../components/Shells';
import { Button, EmptyStateCard, Notice } from '../components/ui';
import { useI18n } from '../i18n';
import { services, type AuthUser } from '../integrations/api/services';
import { homeFor } from '../lib/access';

export function StaffStatusPage({ user }: { user: AuthUser | null }) {
  const { text } = useI18n();
  const status = user?.staff_status;
  const copy: Record<string, [string, string]> = {
    invited: [text('Invitation not yet accepted', 'ಆಹ್ವಾನವನ್ನು ಇನ್ನೂ ಸ್ವೀಕರಿಸಿಲ್ಲ'), text('Open the invitation link from your administrator while signed in with the invited Google account.', 'ಆಹ್ವಾನಿತ Google ಖಾತೆಯಿಂದ ಆಹ್ವಾನ ಲಿಂಕ್ ತೆರೆಯಿರಿ.')],
    pending_review: [text('Awaiting administrator approval', 'ನಿರ್ವಾಹಕರ ಅನುಮೋದನೆಗಾಗಿ ಕಾಯುತ್ತಿದೆ'), text('You can’t see any mother or case information until an administrator approves your account. You’ll need to sign in again after approval.', 'ನಿರ್ವಾಹಕರು ಅನುಮೋದಿಸುವವರೆಗೆ ಯಾವುದೇ ಮಾಹಿತಿ ಲಭ್ಯವಿಲ್ಲ. ಅನುಮೋದನೆಯ ನಂತರ ಮತ್ತೆ sign in ಮಾಡಿ.')],
    approved: [text('Account approved', 'ಖಾತೆ ಅನುಮೋದಿತ'), text('Your workspace is ready.', 'ನಿಮ್ಮ workspace ಸಿದ್ಧವಾಗಿದೆ.')],
  };
  const needsIdentity = !!user?.identity_assurance_required;
  const [title, body] = needsIdentity
    ? [text('Organisation sign-in required', 'ಸಂಸ್ಥೆಯ sign-in ಅಗತ್ಯ'), text('This role needs your organisation’s Google Workspace account with 2-step verification. Sign out and sign in with that account.', 'ಈ ಪಾತ್ರಕ್ಕೆ ನಿಮ್ಮ ಸಂಸ್ಥೆಯ Google Workspace ಖಾತೆ ಬೇಕು.')]
    : copy[status ?? ''] ?? [text('No staff account', 'ಸಿಬ್ಬಂದಿ ಖಾತೆ ಇಲ್ಲ'), text('This Google account is not registered as care-team staff.', 'ಈ Google ಖಾತೆ ಸಿಬ್ಬಂದಿ ಖಾತೆ ಅಲ್ಲ.')];
  const ready = status === 'approved' && !needsIdentity;
  return <PublicShell><main className="inner-public"><div className="container"><PageTop eyebrow={text('Staff access', 'ಸಿಬ್ಬಂದಿ ಪ್ರವೇಶ')} title={title} description={body} />
    <div className="card form-card"><EmptyStateCard icon={ready ? <ShieldCheck size={23} /> : status === 'pending_review' ? <Clock size={23} /> : <ShieldAlert size={23} />} title={user?.email ?? ''} description={text('Status: ', 'ಸ್ಥಿತಿ: ') + (needsIdentity ? 'identity_assurance_required' : status ?? 'none')}
      action={ready ? <a className="button button--primary" href={homeFor(user)}>{text('Open workspace', 'Workspace ತೆರೆಯಿರಿ')}</a> : <Button variant="secondary" onClick={() => void services.logout().then(() => window.location.assign('/sign-in'))}>{text('Sign out', 'Sign out')}</Button>} /></div>
  </div></main></PublicShell>;
}

/** Invitation token travels in the URL fragment so it never reaches server logs or Referer headers. */
export function StaffAcceptPage({ user: _user }: { user: AuthUser | null }) {
  const { text } = useI18n();
  const [state, setState] = useState<'idle' | 'busy' | 'done' | 'error'>('idle');
  const [message, setMessage] = useState('');
  const [password, setPassword] = useState('');
  const [confirmed, setConfirmed] = useState('');
  const token = new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '';
  useEffect(() => { if (token) window.history.replaceState({}, '', '/staff/accept'); }, [token]);
  const [heldToken] = useState(token);
  const accept = async (event: React.FormEvent) => {
    event.preventDefault();
    if (password.length < 14 || password !== confirmed) { setState('error'); setMessage('Choose a matching password of at least 14 characters.'); return; }
    setState('busy');
    try { await services.acceptInvitation(heldToken, password); setState('done'); setPassword(''); setConfirmed(''); }
    catch (e) { setState('error'); setMessage(e instanceof Error ? e.message : 'Could not accept the invitation.'); }
  };
  return <PublicShell><main className="inner-public"><div className="container"><PageTop eyebrow={text('Care-team invitation', 'ಆರೈಕೆ ತಂಡದ ಆಹ್ವಾನ')} title={text('Accept your invitation', 'ಆಹ್ವಾನವನ್ನು ಸ್ವೀಕರಿಸಿ')} description={text('Set your staff password. Your administrator must approve your access before you can see case records.', 'ಸಿಬ್ಬಂದಿ ಪಾಸ್‌ವರ್ಡ್ ಹೊಂದಿಸಿ. ಪ್ರಕರಣಗಳಿಗೆ ಪ್ರವೇಶಕ್ಕೆ ನಿರ್ವಾಹಕರ ಅನುಮೋದನೆ ಅಗತ್ಯ.')} />
    <div className="card form-card">
      {!heldToken && <Notice tone="danger">{text('This link has no invitation token.', 'ಈ ಲಿಂಕ್‌ನಲ್ಲಿ ಆಹ್ವಾನ token ಇಲ್ಲ.')}</Notice>}
      {heldToken && state !== 'done' && <form className="form-grid" onSubmit={e => void accept(e)}>
        <label className="field"><span className="field__label">{text('Create password (14+ characters)', 'ಹೊಸ ಪಾಸ್‌ವರ್ಡ್')}</span><input className="input" type="password" autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} required minLength={14} /></label>
        <label className="field"><span className="field__label">{text('Confirm password', 'ಪಾಸ್‌ವರ್ಡ್ ದೃಢಪಡಿಸಿ')}</span><input className="input" type="password" autoComplete="new-password" value={confirmed} onChange={e => setConfirmed(e.target.value)} required minLength={14} /></label>
        <Button type="submit" disabled={state === 'busy'}>{state === 'busy' ? 'Saving…' : text('Accept invitation', 'ಆಹ್ವಾನ ಸ್ವೀಕರಿಸಿ')}</Button>
        {state === 'error' && <Notice tone="danger">{message}</Notice>}
      </form>}
      {state === 'done' && <Notice tone="success">{text('Password saved. Await administrator approval, then sign in using your staff credentials.', 'ಪಾಸ್‌ವರ್ಡ್ ಉಳಿಸಲಾಗಿದೆ. ಅನುಮೋದನೆ ನಂತರ ಸಿಬ್ಬಂದಿ ವಿವರಗಳಿಂದ ಸೈನ್ ಇನ್ ಮಾಡಿ.')}</Notice>}
    </div></div></main></PublicShell>;
}
