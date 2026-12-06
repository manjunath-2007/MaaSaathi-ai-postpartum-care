import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, HeartHandshake, Link2, LockKeyhole, ShieldAlert, Sparkles, UserCheck, UserX } from 'lucide-react';
import { PageTop, PublicShell, WorkspaceShell } from '../components/Shells';
import { Badge, Button, Checkbox, EmptyStateCard, Field, Notice, SectionHeading, SelectField, TextareaField } from '../components/ui';
import { useI18n } from '../i18n';
import { services, type RecoveryEvent } from '../integrations/api/services';

type HusbandContact = {
  id: string;
  husband_name: string;
  phone: string;
  preferred_language: 'en' | 'kn';
  phone_verification_status: string;
  recipient_verified: boolean;
  sharing_enabled: boolean;
  withdrawn_at: string | null;
  latest_invitation: { id: string; status: string; expires_at: string; created_at: string } | null;
};

type ShareItem = {
  id: string;
  source_type: string;
  source_id: string | null;
  summary_text: string;
  language: 'en' | 'kn';
  content_version: number;
  status: string;
  expires_at: string | null;
  approved_at: string | null;
  viewed_at: string | null;
  revoked_at: string | null;
  created_at: string;
};

type AuditEntry = {
  id: number;
  action: string;
  share_id: string | null;
  content_version: number;
  detail: string;
  created_at: string;
};

export function MotherFamilySupportPage() {
  const { text, language: uiLang } = useI18n();
  const [contact, setContact] = useState<HusbandContact | null>(null);
  const [husbandName, setHusbandName] = useState('');
  const [phone, setPhone] = useState('');
  const [prefLang, setPrefLang] = useState<'en' | 'kn'>(uiLang === 'kn' ? 'kn' : 'en');
  const [inviteLink, setInviteLink] = useState('');
  const [inviteNotice, setInviteNotice] = useState('');
  const [copiedInvite, setCopiedInvite] = useState(false);

  const [concerns, setConcerns] = useState<Array<{ id: string; concern_key: string; concern_label: string; status: string }>>([]);
  const [timelineEntries, setTimelineEntries] = useState<RecoveryEvent[]>([]);
  const [shares, setShares] = useState<ShareItem[]>([]);
  const [auditHistory, setAuditHistory] = useState<AuditEntry[]>([]);

  const [sourceType, setSourceType] = useState<'emotional_concern' | 'timeline_entry' | 'custom_summary'>('custom_summary');
  const [sourceId, setSourceId] = useState('');
  const [draftInput, setDraftInput] = useState('');
  const [useAiSummary, setUseAiSummary] = useState(true);
  const [expiresHours, setExpiresHours] = useState('168');

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState('');
  const [confirmRecipientMap, setConfirmRecipientMap] = useState<Record<string, boolean>>({});
  const [confirmAuthMap, setConfirmAuthMap] = useState<Record<string, boolean>>({});

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const loadAll = useCallback(async () => {
    try {
      const [cRes, srcRes, shRes] = await Promise.all([
        services.getHusbandContact(),
        services.familySources(),
        services.familyShares(),
      ]);
      setContact(cRes.contact);
      if (cRes.contact) {
        setHusbandName(cRes.contact.husband_name);
        setPhone(cRes.contact.phone);
        setPrefLang(cRes.contact.preferred_language);
      }
      setConcerns(srcRes.emotional_concerns);
      setTimelineEntries(srcRes.timeline_entries);
      setShares(shRes.shares);
      setAuditHistory(shRes.audit_history);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load family support settings.');
    }
  }, []);

  useEffect(() => { void loadAll(); }, [loadAll]);

  const saveContact = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(''); setNotice('');
    try {
      await services.saveHusbandContact({ husband_name: husbandName.trim(), phone: phone.trim(), preferred_language: prefLang });
      setNotice(text('Husband contact saved. Recipient verification is required before sharing.', 'ಗಂಡನ ಸಂಪರ್ಕ ಉಳಿಸಲಾಗಿದೆ. ಹಂಚಿಕೊಳ್ಳುವ ಮೊದಲು ಸ್ವೀಕೃತಿದಾರರ ದೃಢೀಕರಣ ಅಗತ್ಯವಿದೆ.'));
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save contact.');
    } finally { setBusy(false); }
  };

  const generateInvite = async () => {
    setBusy(true); setError(''); setInviteNotice('');
    try {
      const res = await services.createHusbandInvite(72);
      setInviteLink(`${window.location.origin}${res.invite_path}`);
      setInviteNotice(res.notice);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not generate invitation.');
    } finally { setBusy(false); }
  };

  const createDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draftInput.trim()) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await services.createShareDraft({
        source_type: sourceType,
        source_id: sourceId || null,
        summary_text: draftInput.trim(),
        language: prefLang,
        generate_ai_summary: useAiSummary,
        expires_hours: expiresHours ? Number(expiresHours) : 168,
      });
      setDraftInput('');
      setNotice(text('Draft created. Preview, edit if needed, and explicitly approve before sharing.', 'ಕರಡು ರಚಿಸಲಾಗಿದೆ. ಹಂಚಿಕೊಳ್ಳುವ ಮೊದಲು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ಅನುಮೋದಿಸಿ.'));
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create draft.');
    } finally { setBusy(false); }
  };

  const saveEdit = async (shareId: string) => {
    if (!editingText.trim()) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await services.editShareContent(shareId, editingText.trim(), expiresHours ? Number(expiresHours) : null);
      setEditingId(null);
      setNotice(text('Content updated. Renewed explicit approval is required before your husband can view it.', 'ವಿಷಯ ನವೀಕರಿಸಲಾಗಿದೆ. ಮತ್ತೆ ಅನುಮೋದನೆ ಅಗತ್ಯವಿದೆ.'));
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save edits.');
    } finally { setBusy(false); }
  };

  const approve = async (shareId: string) => {
    setBusy(true); setError(''); setNotice('');
    try {
      await services.approveShare(shareId, !!confirmRecipientMap[shareId], !!confirmAuthMap[shareId], expiresHours ? Number(expiresHours) : null);
      setNotice(text('Approved for verified recipient access.', 'ಪರಿಶೀಲಿಸಿದ ಸ್ವೀಕೃತಿದಾರರಿಗೆ ಹಂಚಿಕೊಳ್ಳಲು ಅನುಮೋದಿಸಲಾಗಿದೆ.'));
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Approval failed.');
    } finally { setBusy(false); }
  };

  const revokeOne = async (shareId: string) => {
    setBusy(true); setError(''); setNotice('');
    try {
      const res = await services.revokeShare(shareId);
      setNotice(res.notice);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Revocation failed.');
    } finally { setBusy(false); }
  };

  const withdrawAll = async () => {
    setBusy(true); setError(''); setNotice('');
    try {
      const res = await services.withdrawHusbandSharing();
      setNotice(res.notice);
      setInviteLink('');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Withdrawal failed.');
    } finally { setBusy(false); }
  };

  return (
    <WorkspaceShell>
      <PageTop
        backHref="/mother/home"
        eyebrow={text('Optional family support', 'ಐಚ್ಛಿಕ ಕುಟುಂಬ ಬೆಂಬಲ')}
        title={text('Share only what you choose.', 'ನೀವು ಆಯ್ಕೆ ಮಾಡಿದ್ದನ್ನು ಮಾತ್ರ ಹಂಚಿಕೊಳ್ಳಿ.')}
        description={text('Optional husband support. Participation is never required for care, and nothing is shared automatically.', 'ಗಂಡನ ಬೆಂಬಲ ಐಚ್ಛಿಕ. ಆರೈಕೆಗೆ ಕಡ್ಡಾಯವಲ್ಲ, ಏನನ್ನೂ ಸ್ವಯಂಚಾಲಿತವಾಗಿ ಹಂಚಿಕೊಳ್ಳಲಾಗುವುದಿಲ್ಲ.')}
      />

      {error && <Notice tone="danger">{error}</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}

      <div className="workspace-grid" style={{ marginTop: 14 }}>
        <div className="grid-span-6">
          <div className="card form-card">
            <SectionHeading
              title={text('1. Husband contact & verification', '1. ಗಂಡನ ಸಂಪರ್ಕ ಮತ್ತು ದೃಢೀಕರಣ')}
              description={text('Stored separately from emergency and trusted-person contacts.', 'ತುರ್ತು ಮತ್ತು ವಿಶ್ವಾಸಾರ್ಹ ಸಂಪರ್ಕಗಳಿಂದ ಪ್ರತ್ಯೇಕವಾಗಿ ಉಳಿಸಲಾಗಿದೆ.')}
            />
            {contact && (
              <div className="status-row" style={{ marginBottom: 12, flexWrap: 'wrap' }}>
                <Badge tone={contact.recipient_verified ? 'success' : 'neutral'}>
                  {contact.recipient_verified ? text('Recipient verified', 'ಸ್ವೀಕೃತಿದಾರ ದೃಢೀಕರಿಸಲಾಗಿದೆ') : text('Phone unverified', 'ಫೋನ್ ದೃಢೀಕರಿಸಿಲ್ಲ')}
                </Badge>
                <Badge tone={contact.sharing_enabled ? 'rose' : 'danger'}>
                  {contact.sharing_enabled ? text('Sharing enabled', 'ಹಂಚಿಕೆ ಸಕ್ರಿಯ') : text('Sharing withdrawn', 'ಹಂಚಿಕೆ ಹಿಂಪಡೆಯಲಾಗಿದೆ')}
                </Badge>
              </div>
            )}
            <form className="form-grid" onSubmit={e => void saveContact(e)}>
              <Field label={text('Husband name', 'ಗಂಡನ ಹೆಸರು')} value={husbandName} onChange={e => setHusbandName(e.target.value)} required placeholder="e.g. Karthik Rao" />
              <Field label={text('Mobile number (Indian 10-digit)', 'ಮೊಬೈಲ್ ಸಂಖ್ಯೆ')} type="tel" value={phone} onChange={e => setPhone(e.target.value)} required placeholder="+91 98765 43210" />
              <SelectField label={text('Preferred support language', 'ಆದ್ಯತೆಯ ಭಾಷೆ')} value={prefLang} onChange={e => setPrefLang(e.target.value as 'en' | 'kn')}>
                <option value="en">English</option>
                <option value="kn">ಕನ್ನಡ</option>
              </SelectField>
              <Button type="submit" disabled={busy}>{text('Save husband contact', 'ಗಂಡನ ಸಂಪರ್ಕ ಉಳಿಸಿ')}</Button>
            </form>

            {contact && (
              <div style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid var(--border)' }}>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <Button type="button" variant="secondary" icon={<Link2 size={15} />} disabled={busy} onClick={() => void generateInvite()}>
                    {text('Generate invitation link', 'ಆಹ್ವಾನ ಲಿಂಕ್ ರಚಿಸಿ')}
                  </Button>
                  <Button type="button" variant="danger" icon={<UserX size={15} />} disabled={busy} onClick={() => void withdrawAll()}>
                    {text('Withdraw all sharing', 'ಎಲ್ಲಾ ಹಂಚಿಕೆ ಹಿಂಪಡೆಯಿರಿ')}
                  </Button>
                </div>
                {inviteLink && (
                  <div style={{ marginTop: 10, padding: 10, borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface)' }}>
                    <p style={{ fontSize: 12, margin: '0 0 6px', overflowWrap: 'anywhere' }}>{inviteLink}</p>
                    <Button
                      type="button"
                      variant="ghost"
                      icon={copiedInvite ? <Check size={14} /> : <Copy size={14} />}
                      onClick={() => {
                        void navigator.clipboard?.writeText(inviteLink).then(() => {
                          setCopiedInvite(true);
                          window.setTimeout(() => setCopiedInvite(false), 2500);
                        }).catch(() => {});
                      }}
                    >
                      {copiedInvite ? text('Copied', 'ನಕಲಿಸಲಾಗಿದೆ') : text('Copy invitation link', 'ಆಹ್ವಾನ ಲಿಂಕ್ ನಕಲಿಸಿ')}
                    </Button>
                    {inviteNotice && <p className="muted" style={{ fontSize: 12, marginTop: 6 }}>{inviteNotice}</p>}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="grid-span-6">
          <div className="card form-card">
            <SectionHeading
              title={text('2. Select & draft what to share', '2. ಹಂಚಿಕೊಳ್ಳಲು ಆಯ್ಕೆಮಾಡಿ')}
              description={text('Draft, preview, edit, and explicitly approve each item. Nothing is auto-shared.', 'ಪ್ರತಿ ಅಂಶವನ್ನು ಕರಡು ಮಾಡಿ, ಪರಿಶೀಲಿಸಿ ಮತ್ತು ಅನುಮೋದಿಸಿ.')}
            />
            <form className="form-grid" onSubmit={e => void createDraft(e)}>
              <SelectField label={text('Source', 'ಮೂಲ')} value={sourceType} onChange={e => { setSourceType(e.target.value as 'emotional_concern' | 'timeline_entry' | 'custom_summary'); setSourceId(''); }}>
                <option value="custom_summary">{text('Custom note', 'ಸ್ವಂತ ಟಿಪ್ಪಣಿ')}</option>
                <option value="emotional_concern">{text('Emotional concern', 'ಭಾವನಾತ್ಮಕ ಕಾಳಜಿ')}</option>
                <option value="timeline_entry">{text('Recovery Timeline entry', 'ಚೇತರಿಕೆ ಸಮಯರೇಖೆ')}</option>
              </SelectField>
              {sourceType === 'emotional_concern' && (
                <SelectField label={text('Select concern', 'ಕಾಳಜಿ ಆಯ್ಕೆಮಾಡಿ')} value={sourceId} onChange={e => {
                  const id = e.target.value;
                  setSourceId(id);
                  const found = concerns.find(c => c.id === id);
                  if (found) setDraftInput(`${found.concern_label} (${found.status})`);
                }}>
                  <option value="">{text('Choose an emotional concern', 'ಆಯ್ಕೆಮಾಡಿ')}</option>
                  {concerns.map(c => <option key={c.id} value={c.id}>{c.concern_label} ({c.status})</option>)}
                </SelectField>
              )}
              {sourceType === 'timeline_entry' && (
                <SelectField label={text('Select timeline entry', 'ಸಮಯರೇಖೆ ಆಯ್ಕೆಮಾಡಿ')} value={sourceId} onChange={e => {
                  const id = e.target.value;
                  setSourceId(id);
                  const found = timelineEntries.find(t => t.id === id);
                  if (found) setDraftInput(`${found.label}: ${found.detail}`);
                }}>
                  <option value="">{text('Choose a timeline entry', 'ಆಯ್ಕೆಮಾಡಿ')}</option>
                  {timelineEntries.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
                </SelectField>
              )}
              <TextareaField
                label={text('Message or note to prepare', 'ಸಿದ್ಧಪಡಿಸಲು ಸಂದೇಶ')}
                rows={3}
                value={draftInput}
                onChange={e => setDraftInput(e.target.value)}
                required
                placeholder={text('e.g. I have been feeling overwhelmed and need quiet rest in the evenings.', 'ಉದಾ: ಸಂಜೆ ನನಗೆ ವಿಶ್ರಾಂತಿ ಮತ್ತು ಬೆಂಬಲ ಬೇಕು.')}
              />
              <Checkbox checked={useAiSummary} onChange={setUseAiSummary} label={text('Generate optional AI-assisted supportive wording to preview', 'ಪರಿಶೀಲಿಸಲು AI ಸಹಾಯದ ಸಾರಾಂಶ ರಚಿಸಿ')} />
              <SelectField label={text('Access expiration', 'ಪ್ರವೇಶ ಅವಧಿ')} value={expiresHours} onChange={e => setExpiresHours(e.target.value)}>
                <option value="24">{text('24 hours', '24 ಗಂಟೆ')}</option>
                <option value="168">{text('7 days', '7 ದಿನಗಳು')}</option>
                <option value="720">{text('30 days', '30 ದಿನಗಳು')}</option>
              </SelectField>
              <Button type="submit" icon={<Sparkles size={15} />} disabled={busy || !contact}>{text('Create draft for preview', 'ಪರಿಶೀಲನೆಗೆ ಕರಡು ರಚಿಸಿ')}</Button>
            </form>
          </div>
        </div>

        <div className="grid-span-12">
          <div className="card">
            <SectionHeading
              title={text('3. Preview, edit, approve or revoke', '3. ಪರಿಶೀಲಿಸಿ, ತಿದ್ದಿ, ಅನುಮೋದಿಸಿ ಅಥವಾ ರದ್ದುಗೊಳಿಸಿ')}
              description={text('Any edit to approved content requires renewed approval. Previously viewed or copied content cannot be recalled.', 'ತಿದ್ದುಪಡಿ ಮಾಡಿದರೆ ಮತ್ತೆ ಅನುಮೋದನೆ ಬೇಕಾಗುತ್ತದೆ.')}
            />
            {shares.length === 0 ? (
              <EmptyStateCard icon={<HeartHandshake size={22} />} title={text('No drafts or shared items yet', 'ಇನ್ನೂ ಯಾವುದೇ ಕರಡುಗಳಿಲ್ಲ')} description={text('Create a draft above when you decide you want to share something.', 'ನೀವು ಹಂಚಿಕೊಳ್ಳಲು ಬಯಸಿದಾಗ ಕರಡು ರಚಿಸಿ.')} />
            ) : (
              shares.map(sh => (
                <article className="card" key={sh.id} style={{ marginTop: 12 }}>
                  <div className="card-header">
                    <div className="status-row" style={{ flexWrap: 'wrap' }}>
                      <Badge tone={sh.status === 'REVOKED' || sh.status === 'EXPIRED' ? 'danger' : sh.status === 'APPROVED' || sh.status === 'VIEWED' ? 'success' : 'peach'}>{sh.status}</Badge>
                      <Badge>v{sh.content_version}</Badge>
                      <Badge>{sh.source_type.replaceAll('_', ' ')}</Badge>
                    </div>
                    <span className="muted" style={{ fontSize: 12 }}>{new Date(sh.created_at).toLocaleString()}</span>
                  </div>

                  {editingId === sh.id ? (
                    <div className="form-grid" style={{ marginTop: 8 }}>
                      <TextareaField label={text('Edit exact shared wording', 'ನಿಖರ ಪದಗಳನ್ನು ತಿದ್ದಿ')} rows={3} value={editingText} onChange={e => setEditingText(e.target.value)} />
                      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                        <Button type="button" disabled={busy} onClick={() => void saveEdit(sh.id)}>{text('Save changes', 'ಬದಲಾವಣೆ ಉಳಿಸಿ')}</Button>
                        <Button type="button" variant="ghost" onClick={() => setEditingId(null)}>{text('Cancel', 'ರದ್ದು')}</Button>
                      </div>
                    </div>
                  ) : (
                    <p style={{ marginTop: 8, whiteSpace: 'pre-wrap' }}>{sh.summary_text}</p>
                  )}

                  {sh.status === 'DRAFT' && (
                    <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--border)', display: 'grid', gap: 8 }}>
                      <Checkbox
                        checked={!!confirmRecipientMap[sh.id]}
                        onChange={v => setConfirmRecipientMap(m => ({ ...m, [sh.id]: v }))}
                        label={text(`Confirm recipient: ${contact?.husband_name || 'Husband'}`, `ಸ್ವೀಕೃತಿದಾರರನ್ನು ದೃಢೀಕರಿಸಿ: ${contact?.husband_name || 'ಗಂಡ'}`)}
                      />
                      <Checkbox
                        checked={!!confirmAuthMap[sh.id]}
                        onChange={v => setConfirmAuthMap(m => ({ ...m, [sh.id]: v }))}
                        label={text('I explicitly authorize sharing this exact summary', 'ಈ ನಿಖರ ಸಾರಾಂಶವನ್ನು ಹಂಚಿಕೊಳ್ಳಲು ನಾನು ಒಪ್ಪುತ್ತೇನೆ')}
                      />
                      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                        <Button
                          type="button"
                          disabled={busy || !confirmRecipientMap[sh.id] || !confirmAuthMap[sh.id] || !contact?.recipient_verified}
                          onClick={() => void approve(sh.id)}
                        >
                          {text('Approve & share', 'ಅನುಮೋದಿಸಿ ಮತ್ತು ಹಂಚಿ')}
                        </Button>
                        <Button type="button" variant="secondary" onClick={() => { setEditingId(sh.id); setEditingText(sh.summary_text); }}>
                          {text('Edit wording', 'ತಿದ್ದಿ')}
                        </Button>
                        <Button type="button" variant="danger" onClick={() => void revokeOne(sh.id)}>
                          {text('Revoke', 'ರದ್ದುಗೊಳಿಸಿ')}
                        </Button>
                      </div>
                    </div>
                  )}

                  {(sh.status === 'APPROVED' || sh.status === 'VIEWED') && (
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
                      <Button type="button" variant="secondary" onClick={() => { setEditingId(sh.id); setEditingText(sh.summary_text); }}>
                        {text('Edit (requires re-approval)', 'ತಿದ್ದಿ (ಮತ್ತೆ ಅನುಮೋದನೆ ಬೇಕು)')}
                      </Button>
                      <Button type="button" variant="danger" onClick={() => void revokeOne(sh.id)}>
                        {text('Revoke access', 'ಪ್ರವೇಶ ರದ್ದುಗೊಳಿಸಿ')}
                      </Button>
                    </div>
                  )}
                </article>
              ))
            )}

            {auditHistory.length > 0 && (
              <div style={{ marginTop: 18, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                <h4>{text('Sharing audit history', 'ಹಂಚಿಕೆ ಕ್ರಿಯಾ ಇತಿಹಾಸ')}</h4>
                {auditHistory.slice(0, 8).map(a => (
                  <p key={a.id} className="muted" style={{ fontSize: 12, margin: '4px 0' }}>
                    {new Date(a.created_at).toLocaleString()} · <strong>{a.action}</strong> (v{a.content_version})
                  </p>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </WorkspaceShell>
  );
}

export function AcceptHusbandInvitePage() {
  const { text } = useI18n();
  const params = new URLSearchParams(window.location.search);
  const [token, setToken] = useState(params.get('token') || '');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      await services.acceptHusbandInvite({ token: token.trim(), name: name.trim(), email: email.trim(), phone: phone.trim(), password });
      window.location.assign('/family-support');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to accept invitation.');
    } finally { setBusy(false); }
  };

  return (
    <PublicShell>
      <main className="inner-public">
        <div className="container inner-public__grid">
          <div className="inner-public__copy">
            <PageTop
              eyebrow={text('Family support invitation', 'ಕುಟುಂಬ ಬೆಂಬಲ ಆಹ್ವಾನ')}
              title={text('Verify your invitation.', 'ನಿಮ್ಮ ಆಹ್ವಾನವನ್ನು ದೃಢೀಕರಿಸಿ.')}
              description={text('Only items explicitly approved by your wife will appear here.', 'ನಿಮ್ಮ ಪತ್ನಿ ಅನುಮೋದಿಸಿದ ಮಾಹಿತಿ ಮಾತ್ರ ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತದೆ.')}
            />
            <form className="card form-card form-grid" onSubmit={e => void submit(e)}>
              <Field label={text('Invitation token', 'ಆಹ್ವಾನ ಟೋಕನ್')} value={token} onChange={e => setToken(e.target.value)} required />
              <Field label={text('Your full name', 'ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರು')} value={name} onChange={e => setName(e.target.value)} required />
              <Field label={text('Email', 'ಇಮೇಲ್')} type="email" value={email} onChange={e => setEmail(e.target.value)} required />
              <Field label={text('Your mobile number (must match invited number)', 'ನಿಮ್ಮ ಮೊಬೈಲ್ ಸಂಖ್ಯೆ')} type="tel" value={phone} onChange={e => setPhone(e.target.value)} required />
              <Field label={text('Create password (min 12 chars)', 'ಪಾಸ್‌ವರ್ಡ್ ರಚಿಸಿ')} type="password" minLength={12} value={password} onChange={e => setPassword(e.target.value)} required />
              {error && <Notice tone="danger">{error}</Notice>}
              <Button type="submit" icon={<UserCheck size={16} />} disabled={busy}>{busy ? text('Verifying…', 'ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…') : text('Verify & open Family Support', 'ದೃಢೀಕರಿಸಿ ಮತ್ತು ತೆರೆಯಿರಿ')}</Button>
            </form>
          </div>
          <aside className="side-note">
            <LockKeyhole size={22} color="var(--berry)" />
            <h2>{text('Scoped access only', 'ಸೀಮಿತ ಪ್ರವೇಶ ಮಾತ್ರ')}</h2>
            <p>{text('You will not see medical reports, raw conversations, or private safety disclosures.', 'ವೈದ್ಯಕೀಯ ವರದಿಗಳು, ಸಂಭಾಷಣೆಗಳು ಅಥವಾ ಖಾಸಗಿ ಸುರಕ್ಷತಾ ಮಾಹಿತಿ ಕಾಣಿಸುವುದಿಲ್ಲ.')}</p>
          </aside>
        </div>
      </main>
    </PublicShell>
  );
}

export function HusbandPortalPage() {
  const { text } = useI18n();
  const [data, setData] = useState<{ recipient_name: string; language: 'en' | 'kn'; shared_items: Array<{ id: string; summary_text: string; approved_at: string | null; expires_at: string | null }>; practical_suggestions: string[]; disclaimer: string } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    void services.husbandPortal().then(setData).catch((e: Error) => setError(e.message));
  }, []);

  return (
    <WorkspaceShell role="mother">
      <PageTop
        eyebrow={text('Family support', 'ಕುಟುಂಬ ಬೆಂಬಲ')}
        title={data ? `${text('Welcome', 'ಸ್ವಾಗತ')}, ${data.recipient_name}` : text('Family support', 'ಕುಟುಂಬ ಬೆಂಬಲ')}
        description={text('Only explicitly approved summaries and practical support guidance are shown.', 'ಅನುಮೋದಿಸಿದ ಸಾರಾಂಶಗಳು ಮತ್ತು ಪ್ರಾಯೋಗಿಕ ಬೆಂಬಲ ಸಲಹೆಗಳನ್ನು ಮಾತ್ರ ತೋರಿಸಲಾಗಿದೆ.')}
      />
      {error && <Notice tone="danger">{error}</Notice>}
      {data && (
        <div className="workspace-grid">
          <div className="grid-span-7">
            <div className="card">
              <SectionHeading title={text('Approved updates', 'ಅನುಮೋದಿಸಿದ ಮಾಹಿತಿ')} description={text('Shared by your wife with your consent.', 'ನಿಮ್ಮ ಪತ್ನಿಯ ಸಮ್ಮತಿಯಿಂದ ಹಂಚಿಕೊಳ್ಳಲಾಗಿದೆ.')} />
              {data.shared_items.length === 0 ? (
                <EmptyStateCard icon={<ShieldAlert size={22} />} title={text('Nothing shared right now', 'ಸದ್ಯಕ್ಕೆ ಏನನ್ನೂ ಹಂಚಿಕೊಳ್ಳಲಾಗಿಲ್ಲ')} description={text('Items appear here only after explicit approval.', 'ಅನುಮೋದನೆಯ ನಂತರ ಮಾತ್ರ ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತದೆ.')} />
              ) : (
                data.shared_items.map(item => (
                  <article className="card card--wash" key={item.id} style={{ marginTop: 12 }}>
                    <p style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{item.summary_text}</p>
                    {item.approved_at && <p className="muted" style={{ fontSize: 12, marginTop: 6 }}>{new Date(item.approved_at).toLocaleString()}</p>}
                  </article>
                ))
              )}
            </div>
          </div>
          <div className="grid-span-5">
            <div className="card card--peach">
              <h3>{text('How you can help today', 'ಇಂದು ನೀವು ಹೇಗೆ ಸಹಾಯ ಮಾಡಬಹುದು')}</h3>
              <ul style={{ paddingLeft: 18, margin: '10px 0', display: 'grid', gap: 8 }}>
                {data.practical_suggestions.map((s, idx) => <li key={idx} style={{ fontSize: 14 }}>{s}</li>)}
              </ul>
              <Notice tone="info">{data.disclaimer}</Notice>
            </div>
          </div>
        </div>
      )}
    </WorkspaceShell>
  );
}
