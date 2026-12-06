import { useCallback, useEffect, useState } from 'react';
import { Download, History, LogOut, ShieldCheck, Trash2 } from 'lucide-react';
import { PageTop, WorkspaceShell } from '../components/Shells';
import { Badge, Button, Checkbox, Notice, SectionHeading } from '../components/ui';
import { useI18n } from '../i18n';
import { services, type Consents, type ConsentType, type DataRequest } from '../integrations/api/services';

type Item = { type: ConsentType; title: [string, string]; detail: [string, string]; available: boolean };

const GROUPS: { heading: [string, string]; items: Item[] }[] = [
  { heading: ['Conversations', 'ಸಂಭಾಷಣೆಗಳು'], items: [
    { type: 'ai_support', title: ['AI conversation support', 'AI ಸಂಭಾಷಣೆ ಬೆಂಬಲ'], detail: ['Talk with MaaSaathi by text or voice.', 'ಪಠ್ಯ ಅಥವಾ ಧ್ವನಿಯಲ್ಲಿ ಮಾಸಾಥಿಯೊಂದಿಗೆ ಮಾತನಾಡಿ.'], available: true },
  ] },
  { heading: ['Reports', 'ವರದಿಗಳು'], items: [
    { type: 'report_storage', title: ['Store my reports', 'ನನ್ನ ವರದಿಗಳನ್ನು ಉಳಿಸಿ'], detail: ['Keep uploaded documents, encrypted, for you only.', 'ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ದಾಖಲೆಗಳನ್ನು ನಿಮಗಾಗಿ ಮಾತ್ರ ಉಳಿಸಿ.'], available: true },
    { type: 'report_ai_processing', title: ['Let AI read my reports', 'AI ನನ್ನ ವರದಿಗಳನ್ನು ಓದಲಿ'], detail: ['Only when you press “Read with AI”. Separate from AI chat.', '“AI ಮೂಲಕ ಓದಿ” ಒತ್ತಿದಾಗ ಮಾತ್ರ.'], available: true },
    { type: 'human_report_review', title: ['Human review of reports I share', 'ನಾನು ಹಂಚುವ ವರದಿಗಳ ಮಾನವ ಪರಿಶೀಲನೆ'], detail: ['Assigned care-team members may open reports you choose to share. Turning this off stops all sharing at once.', 'ನೀವು ಹಂಚುವ ವರದಿಗಳನ್ನು ನಿಯೋಜಿತ ತಂಡ ನೋಡಬಹುದು. ಆಫ್ ಮಾಡಿದರೆ ಎಲ್ಲಾ ಹಂಚಿಕೆ ನಿಲ್ಲುತ್ತದೆ.'], available: true },
  ] },
  { heading: ['Calls and messages (coming later)', 'ಕರೆಗಳು ಮತ್ತು ಸಂದೇಶಗಳು (ಮುಂದೆ ಬರಲಿದೆ)'], items: [
    { type: 'outbound_call', title: ['Check-in phone calls', 'ಫೋನ್ ಕರೆಗಳು'], detail: ['Calls are not available yet. Your choice is saved for when they are.', 'ಕರೆಗಳು ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲ.'], available: false },
    { type: 'call_transcript_storage', title: ['Keep call transcripts', 'ಕರೆ ಪ್ರತಿಲಿಪಿ ಉಳಿಸಿ'], detail: ['Recordings are never kept.', 'ಧ್ವನಿಮುದ್ರಣವನ್ನು ಉಳಿಸುವುದಿಲ್ಲ.'], available: false },
    { type: 'sms_notification', title: ['SMS updates', 'SMS ಮಾಹಿತಿ'], detail: ['No health details are ever put in a text message.', 'SMS‌ನಲ್ಲಿ ಆರೋಗ್ಯ ವಿವರ ಇರುವುದಿಲ್ಲ.'], available: false },
    { type: 'whatsapp_notification', title: ['WhatsApp updates', 'WhatsApp ಮಾಹಿತಿ'], detail: ['Same rule: no health details in messages.', 'ಸಂದೇಶಗಳಲ್ಲಿ ಆರೋಗ್ಯ ವಿವರ ಇರುವುದಿಲ್ಲ.'], available: false },
    { type: 'email_notification', title: ['Email updates', 'ಇಮೇಲ್ ಮಾಹಿತಿ'], detail: ['Status updates only.', 'ಸ್ಥಿತಿ ಮಾಹಿತಿ ಮಾತ್ರ.'], available: false },
  ] },
];

export function PrivacyPage() {
  const { text } = useI18n();
  const [consents, setConsents] = useState<Consents | null>(null);
  const [requests, setRequests] = useState<DataRequest[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const load = useCallback(async () => {
    try { const [c, r] = await Promise.all([services.consents(), services.dataRequests()]); setConsents(c); setRequests(r); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load your privacy settings.'); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const act = async (key: string, action: () => Promise<unknown>, message: string) => {
    setBusy(key); setError(''); setNotice('');
    try { await action(); setNotice(message); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.'); }
    finally { setBusy(''); }
  };
  const toggle = (type: ConsentType, granted: boolean) => {
    if (!granted && type === 'human_report_review' && !window.confirm(text('Turning this off stops sharing every report right away. Continue?', 'ಇದನ್ನು ಆಫ್ ಮಾಡಿದರೆ ಎಲ್ಲಾ ಹಂಚಿಕೆ ತಕ್ಷಣ ನಿಲ್ಲುತ್ತದೆ. ಮುಂದುವರಿಸಬೇಕೇ?'))) return;
    void act(type, () => services.setConsent(type, granted), granted ? text('Consent turned on.', 'ಒಪ್ಪಿಗೆ ಆನ್ ಮಾಡಲಾಗಿದೆ.') : text('Consent turned off. This takes effect immediately.', 'ಒಪ್ಪಿಗೆ ಆಫ್ ಮಾಡಲಾಗಿದೆ.'));
  };
  const openDeletion = requests.find(r => r.request_type === 'deletion' && r.status === 'REQUESTED');
  return <WorkspaceShell><PageTop backHref="/mother/home" eyebrow={text('Your choices', 'ನಿಮ್ಮ ಆಯ್ಕೆಗಳು')} title={text('Privacy & consent', 'ಗೌಪ್ಯತೆ ಮತ್ತು ಒಪ್ಪಿಗೆ')} description={text('Each choice is separate, and you can change it at any time. Every change is recorded with the date and the version of the wording you agreed to.', 'ಪ್ರತಿ ಆಯ್ಕೆ ಪ್ರತ್ಯೇಕ. ಯಾವಾಗ ಬೇಕಾದರೂ ಬದಲಿಸಬಹುದು.')} />
    {error && <Notice tone="danger">{error}</Notice>}{notice && <Notice tone="success">{notice}</Notice>}
    <div className="workspace-grid"><div className="grid-span-7">
      {GROUPS.map(group => <div className="card" style={{ marginBottom: 16 }} key={group.heading[0]}><SectionHeading title={text(...group.heading)} description="" />
        {group.items.map(item => { const state = consents?.current[item.type];
          return <div key={item.type} style={{ marginTop: 12 }}><Checkbox label={text(...item.title)} description={text(...item.detail)} checked={!!state?.granted} disabled={!item.available || !consents || !!busy || !!openDeletion} onChange={granted => toggle(item.type, granted)} />
            <div className="status-row" style={{ marginLeft: 34, flexWrap: 'wrap' }}>{state?.needs_renewal && <Badge tone="peach">{text('Wording updated — please confirm again', 'ಪದಗಳು ಬದಲಾಗಿವೆ — ಮತ್ತೆ ದೃಢೀಕರಿಸಿ')}</Badge>}
            {state?.updated_at && <span className="muted" style={{ fontSize: 12 }}>{state.granted ? text('On since', 'ಆನ್ ಆದ ದಿನ') : text('Off since', 'ಆಫ್ ಆದ ದಿನ')} {new Date(state.updated_at).toLocaleString()}</span>}</div></div>; })}
      </div>)}
    </div>
    <div className="grid-span-5">
      <div className="card" style={{ marginBottom: 16 }}><SectionHeading title={text('Your data', 'ನಿಮ್ಮ ಮಾಹಿತಿ')} description={text('Download a copy, or ask us to erase your account.', 'ಪ್ರತಿಯನ್ನು ಡೌನ್‌ಲೋಡ್ ಮಾಡಿ ಅಥವಾ ಖಾತೆ ಅಳಿಸಲು ಕೇಳಿ.')} />
        <div className="form-grid">
          <a className="button button--secondary" href="/api/mothers/export"><Download size={15} /> {text('Download my data', 'ನನ್ನ ಮಾಹಿತಿ ಡೌನ್‌ಲೋಡ್')}</a>
          {openDeletion ? <><Notice tone="warning">{text('Deletion requested on', 'ಅಳಿಸುವ ವಿನಂತಿ ದಿನಾಂಕ')} {new Date(openDeletion.created_at).toLocaleDateString()}. {text('All processing and sharing has stopped.', 'ಎಲ್ಲಾ ಪ್ರಕ್ರಿಯೆ ಮತ್ತು ಹಂಚಿಕೆ ನಿಲ್ಲಿಸಲಾಗಿದೆ.')}</Notice>
            <Button variant="secondary" disabled={!!busy} onClick={() => void act('cancel', () => services.cancelDeletion(), text('Deletion request cancelled. Your consents stay off until you turn them on.', 'ವಿನಂತಿ ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ.'))}>{text('Cancel deletion request', 'ಅಳಿಸುವ ವಿನಂತಿ ರದ್ದುಮಾಡಿ')}</Button></>
            : <Button variant="danger" icon={<Trash2 size={15} />} disabled={!!busy} onClick={() => { if (window.confirm(text('Ask us to erase your account and all your data? Everything stops being processed or shared right away.', 'ಖಾತೆ ಮತ್ತು ಎಲ್ಲಾ ಮಾಹಿತಿ ಅಳಿಸಲು ಕೇಳಬೇಕೇ?'))) void act('delete', () => services.requestDeletion(), text('Deletion requested. Processing and sharing have stopped.', 'ಅಳಿಸುವ ವಿನಂತಿ ಸಲ್ಲಿಸಲಾಗಿದೆ.')); }}>{text('Request account deletion', 'ಖಾತೆ ಅಳಿಸಲು ವಿನಂತಿ')}</Button>}
          <Button variant="ghost" icon={<LogOut size={15} />} disabled={!!busy} onClick={() => void services.revokeAllSessions().then(() => window.location.assign('/sign-in'))}>{text('Sign out on all devices', 'ಎಲ್ಲಾ ಸಾಧನಗಳಿಂದ ಸೈನ್ ಔಟ್')}</Button>
        </div></div>
      <div className="card"><SectionHeading title={text('Consent history', 'ಒಪ್ಪಿಗೆ ಇತಿಹಾಸ')} description={consents ? `${text('Current wording version', 'ಪ್ರಸ್ತುತ ಆವೃತ್ತಿ')}: ${consents.version}` : ''} />
        {!consents?.history.length ? <p className="muted"><History size={14} /> {text('No changes yet.', 'ಇನ್ನೂ ಬದಲಾವಣೆಗಳಿಲ್ಲ.')}</p>
          : <div className="table-scroll"><table className="data-table"><thead><tr><th>{text('When', 'ಯಾವಾಗ')}</th><th>{text('Choice', 'ಆಯ್ಕೆ')}</th><th>{text('Set to', 'ಸ್ಥಿತಿ')}</th></tr></thead>
            <tbody>{consents.history.slice(0, 50).map((h, i) => <tr key={i}><td>{new Date(h.created_at).toLocaleString()}</td><td>{h.consent_type.replaceAll('_', ' ')}</td><td><Badge tone={h.granted ? 'success' : 'neutral'}>{h.granted ? text('On', 'ಆನ್') : text('Off', 'ಆಫ್')}</Badge></td></tr>)}</tbody></table></div>}
        <p style={{ fontSize: 12, marginTop: 10 }}><ShieldCheck size={13} /> {text('History can’t be edited, by you or by staff.', 'ಇತಿಹಾಸವನ್ನು ಯಾರೂ ಬದಲಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ.')}</p></div>
    </div></div>
  </WorkspaceShell>;
}
