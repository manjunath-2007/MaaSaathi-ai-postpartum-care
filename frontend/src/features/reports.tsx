import { useCallback, useEffect, useRef, useState } from 'react';
import { Download, FileCheck2, FileText, HeartHandshake, Plus, ShieldAlert, Sparkles, Trash2, Upload } from 'lucide-react';
import { PageTop, WorkspaceShell } from '../components/Shells';
import { useDataMode } from '../components/ModeBadge';
import { Badge, Button, EmptyStateCard, Notice, SectionHeading, SelectField } from '../components/ui';
import { useI18n } from '../i18n';
import { services, ServiceError, type Report, type ReportCategory, type ReportSummary } from '../integrations/api/services';

export const CATEGORY_LABEL: Record<ReportCategory, [string, string]> = {
  discharge_summary: ['Discharge summary', 'ಡಿಸ್ಚಾರ್ಜ್ ಸಾರಾಂಶ'],
  prescription: ['Prescription', 'ಪ್ರಿಸ್ಕ್ರಿಪ್ಷನ್'],
  lab_or_scan: ['Lab or scan report', 'ಲ್ಯಾಬ್ ಅಥವಾ ಸ್ಕ್ಯಾನ್ ವರದಿ'],
  vaccination_or_appointment: ['Vaccination or appointment', 'ಲಸಿಕೆ ಅಥವಾ ಭೇಟಿ'],
  lactation_or_postpartum: ['Lactation or postpartum care', 'ಹಾಲೂಡಿಕೆ ಅಥವಾ ಹೆರಿಗೆ ನಂತರದ ಆರೈಕೆ'],
  other: ['Other', 'ಇತರೆ'],
};
const BUSY_STATES = new Set(['UPLOADING', 'PROCESSING']);
const STATUS_TONE: Record<string, 'success' | 'danger' | 'rose' | 'neutral' | 'peach'> = {
  READY: 'success', PROCESSING: 'rose', UPLOADING: 'rose', QUARANTINED: 'danger', FAILED: 'danger',
};
const REVIEW_LABEL: Record<string, [string, string]> = {
  NOT_STARTED: ['Waiting for a reviewer', 'ಪರಿಶೀಲಕರಿಗಾಗಿ ಕಾಯುತ್ತಿದೆ'],
  IN_PROGRESS: ['Review in progress', 'ಪರಿಶೀಲನೆ ನಡೆಯುತ್ತಿದೆ'],
  COMPLETED: ['Review completed', 'ಪರಿಶೀಲನೆ ಮುಗಿದಿದೆ'],
};

/** Opens a short-lived, authorization-checked download link. */
export async function openDownload(getUrl: () => Promise<{ url: string }>) {
  const { url } = await getUrl();
  window.location.assign(url);
}

export function AiSummaryPanel({ summary }: { summary: ReportSummary }) {
  const { text } = useI18n();
  return <div className="card card--peach" style={{ marginTop: 12 }} role="note">
    <div className="status-row"><Badge tone="peach"><Sparkles size={12} /> {text('AI reading · awaiting review', 'AI ಓದುವಿಕೆ · ಪರಿಶೀಲನೆ ಬಾಕಿ')}</Badge></div>
    <p style={{ whiteSpace: 'pre-wrap' }}>{summary.text}</p>
    <p style={{ fontSize: 12 }}>{summary.disclaimer}</p>
    {summary.guidance && <Notice tone="warning">{summary.guidance}</Notice>}
  </div>;
}

export function MotherReportsPage() {
  const { text } = useI18n();
  const mode = useDataMode();

  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [category, setCategory] = useState<ReportCategory>('discharge_summary');
  const [reports, setReports] = useState<Report[]>([]);
  const [summaries, setSummaries] = useState<Record<string, ReportSummary>>({});
  const [error, setError] = useState('');
  const [needsConsent, setNeedsConsent] = useState(false);
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const load = useCallback(() => services.reports().then(setReports).catch((e: Error) => setError(e.message)), []);
  useEffect(() => { void load(); }, [load]);
  // Polling fallback while a scan or AI reading is running.
  const pending = reports.some(r => BUSY_STATES.has(r.status) && r.scanStatus !== 'UNAVAILABLE' || r.ocrStatus === 'PENDING' || r.aiSummaryStatus === 'PENDING');
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [pending, load]);

  const run = async (key: string, action: () => Promise<unknown>, success?: string) => {
    setBusy(key); setError(''); setNotice(''); setNeedsConsent(false);
    try { await action(); if (success) setNotice(success); await load(); }
    catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
      if (e instanceof ServiceError && e.status === 403) setNeedsConsent(true);
    } finally { setBusy(''); }
  };
  const choose = (candidate?: File) => {
    if (!candidate) return;
    if (candidate.size === 0 || candidate.size > 10 * 1024 * 1024) { setError(text('Choose a file up to 10 MB.', '10 MB ವರೆಗಿನ ಕಡತ ಆಯ್ಕೆಮಾಡಿ.')); return; }
    setFile(candidate); setError(''); setNotice('');
  };
  const upload = () => file && run('upload', async () => { await services.uploadReport(file, category); setFile(null); },
    text('Upload saved. Opening and processing depend on a completed safety scan.', 'ದಾಖಲೆ ಉಳಿಸಲಾಗಿದೆ. ಸುರಕ್ಷತಾ ಪರಿಶೀಲನೆಯ ನಂತರ ತೆರೆಯಬಹುದು.'));
  const remove = (r: Report) => {
    if (!window.confirm(text(`Delete “${r.filename}” permanently? Anyone you shared it with loses access.`, `“${r.filename}” ಅನ್ನು ಶಾಶ್ವತವಾಗಿ ಅಳಿಸಬೇಕೇ?`))) return;
    void run(r.id + ':delete', () => services.deleteReport(r.id), text('Report deleted.', 'ವರದಿ ಅಳಿಸಲಾಗಿದೆ.'));
  };
  const showSummary = (r: Report) => run(r.id + ':summary', async () => {
    const summary = await services.reportSummary(r.id);
    setSummaries(current => ({ ...current, [r.id]: summary }));
  });

  return <WorkspaceShell><PageTop backHref="/mother/home" eyebrow={text('My story', 'ನನ್ನ ಕಥೆ')} title={text('My reports', 'ನನ್ನ ವರದಿಗಳು')}
    description={text('Upload your medical reports. Sharing is controlled in Privacy & consent.', 'ನಿಮ್ಮ ವೈದ್ಯಕೀಯ ವರದಿಗಳನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ. ಹಂಚಿಕೆಯನ್ನು ಗೌಪ್ಯತೆ ಪುಟದಲ್ಲಿ ನಿಯಂತ್ರಿಸಿ.')} />
    <div className="workspace-grid"><div className="grid-span-5"><div className="card form-card">
      <div className="card-header"><div><h3>{text('Add a report', 'ವರದಿ ಸೇರಿಸಿ')}</h3><p>{text('Your file is stored encrypted and scanned before processing.', 'ಪ್ರಕ್ರಿಯೆಗೂ ಮೊದಲು ಕಡತವನ್ನು ಎನ್‌ಕ್ರಿಪ್ಟ್ ಮಾಡಿ ಪರಿಶೀಲಿಸಲಾಗುತ್ತದೆ.')}</p></div><Upload size={21} color="var(--berry)" /></div>
      <SelectField label={text('What kind of document?', 'ಯಾವ ರೀತಿಯ ದಾಖಲೆ?')} value={category} onChange={e => setCategory(e.target.value as ReportCategory)}>{(Object.keys(CATEGORY_LABEL) as ReportCategory[]).map(c => <option key={c} value={c}>{text(...CATEGORY_LABEL[c])}</option>)}</SelectField>
      <div className="upload-zone" role="button" tabIndex={0} aria-label={text('Choose a PDF or image', 'PDF ಅಥವಾ ಚಿತ್ರ ಆಯ್ಕೆಮಾಡಿ')} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click(); }} onClick={() => inputRef.current?.click()} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); choose(e.dataTransfer.files[0]); }}>
        <span className="upload-zone__icon"><Plus size={24} /></span><strong>{text('Choose a PDF or image', 'PDF ಅಥವಾ ಚಿತ್ರ ಆಯ್ಕೆಮಾಡಿ')}</strong><p>PDF, JPG, PNG · 10 MB</p>
        <input ref={inputRef} type="file" accept="application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png" hidden onChange={e => choose(e.target.files?.[0])} /><span className="button button--secondary">{text('Browse files', 'ಫೈಲ್‌ಗಳನ್ನು ಹುಡುಕಿ')}</span></div>
      {file && <div className="file-row"><div className="file-row__name"><FileCheck2 size={18} color="var(--berry)" /><span>{file.name}</span></div><span className="file-row__size">{Math.ceil(file.size / 1024)} KB</span></div>}
      <Button disabled={!file || !!busy || mode === 'unknown'} onClick={() => void upload()} icon={<Upload size={16} />}>{busy === 'upload' ? text('Checking…', 'ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…') : text('Upload report', 'ವರದಿ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ')}</Button>
      {error && <Notice tone="danger">{error}{needsConsent && <> <a href="/mother/privacy">{text('Open privacy & consent', 'ಗೌಪ್ಯತೆ ಮತ್ತು ಒಪ್ಪಿಗೆ ತೆರೆಯಿರಿ')}</a></>}</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <p style={{ fontSize: 12 }}>{text('Reading a report with AI and sharing it for human review are separate choices in Privacy & consent.', 'AI ಓದುವಿಕೆ ಮತ್ತು ಮಾನವ ಪರಿಶೀಲನೆ ಪ್ರತ್ಯೇಕ ಆಯ್ಕೆಗಳು.')}</p>
    </div></div>
    <div className="grid-span-7"><div className="card"><SectionHeading title={text('Your reports', 'ನಿಮ್ಮ ವರದಿಗಳು')} description={text('Only you can see this list.', 'ಈ ಪಟ್ಟಿಯನ್ನು ನೀವು ಮಾತ್ರ ನೋಡಬಹುದು.')} />
      {reports.length === 0 ? <EmptyStateCard icon={<FileText size={22} />} title={text('No reports yet', 'ಇನ್ನೂ ವರದಿಗಳಿಲ್ಲ')} description={text('Your support does not depend on uploading anything.', 'ಬೆಂಬಲ ಪಡೆಯಲು ಏನನ್ನೂ ಅಪ್‌ಲೋಡ್ ಮಾಡಬೇಕಿಲ್ಲ.')} />
        : reports.map(r => <article className="card" style={{ marginTop: 12 }} key={r.id} aria-busy={BUSY_STATES.has(r.status)}>
          <div className="card-header"><div><h3 style={{ overflowWrap: 'anywhere' }}>{r.filename}</h3><p className="muted">{text(...CATEGORY_LABEL[r.category])} · {Math.ceil(r.sizeBytes / 1024)} KB · {new Date(r.uploadedAt).toLocaleString()}</p></div></div>
          <div className="status-row" style={{ flexWrap: 'wrap' }}><Badge tone={STATUS_TONE[r.status] ?? 'neutral'}>{r.status}</Badge>{r.sharingState === 'SHARED' && <Badge tone="rose">{text('Shared', 'ಹಂಚಲಾಗಿದೆ')}</Badge>}{r.aiSummaryStatus !== 'NOT_REQUESTED' && <Badge>{text('AI reading', 'AI ಓದುವಿಕೆ')}: {r.aiSummaryStatus.replaceAll('_', ' ').toLowerCase()}</Badge>}</div>
          <p style={{ fontSize: 13 }}>{r.status === 'QUARANTINED' && r.scanStatus === 'UNAVAILABLE' ? text('Waiting for the file safety checker, which is not set up yet. You can’t open or share it until it passes.', 'ಸುರಕ್ಷತಾ ಪರಿಶೀಲಕ ಇನ್ನೂ ಸಿದ್ಧವಾಗಿಲ್ಲ.') : r.status === 'QUARANTINED' && r.scanStatus === 'ERROR' ? text('The safety check could not finish. Try again later.', 'ಸುರಕ್ಷತಾ ಪರಿಶೀಲನೆ ಪೂರ್ಣಗೊಂಡಿಲ್ಲ.') : r.statusMessage}</p>
          {r.shares.map(sh => <div className="file-row" key={sh.id}><div className="file-row__name"><HeartHandshake size={16} color="var(--berry)" /><span>{text('Shared for human review', 'ಮಾನವ ಪರಿಶೀಲನೆಗೆ ಹಂಚಲಾಗಿದೆ')} · {text(...(REVIEW_LABEL[sh.reviewStatus] ?? REVIEW_LABEL.NOT_STARTED))}</span></div><Button variant="ghost" disabled={!!busy} onClick={() => void run(sh.id, () => services.revokeReportShare(r.id, sh.id), text('Sharing stopped. Staff can no longer open this report.', 'ಹಂಚಿಕೆ ನಿಲ್ಲಿಸಲಾಗಿದೆ.'))}>{text('Stop sharing', 'ಹಂಚಿಕೆ ನಿಲ್ಲಿಸಿ')}</Button></div>)}
          {summaries[r.id] && <AiSummaryPanel summary={summaries[r.id]} />}
          <div className="status-row" style={{ flexWrap: 'wrap', marginTop: 10 }}>
            {r.downloadable && <Button variant="secondary" icon={<Download size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':dl', () => openDownload(() => services.reportDownloadUrl(r.id)))}>{text('Download', 'ಡೌನ್‌ಲೋಡ್')}</Button>}
            {r.status === 'READY' && r.shares.length === 0 && <Button variant="secondary" icon={<HeartHandshake size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':review', async () => { const res = await services.requestReportReview(r.id); setNotice(res.message); })}>{text('Ask a person to review', 'ವ್ಯಕ್ತಿಯಿಂದ ಪರಿಶೀಲನೆ ಕೇಳಿ')}</Button>}
            {r.downloadable && ['NOT_REQUESTED', 'FAILED', 'UNAVAILABLE'].includes(r.aiSummaryStatus) && <Button variant="ghost" icon={<Sparkles size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':ai', () => services.processReport(r.id), text('Report text extracted and AI summary saved.', 'ವರದಿ ಓದಿ AI ಸಾರಾಂಶ ಉಳಿಸಲಾಗಿದೆ.'))}>{text('Read with AI', 'AI ಮೂಲಕ ಓದಿ')}</Button>}
            {['COMPLETE', 'NEEDS_HUMAN_REVIEW'].includes(r.aiSummaryStatus) && !summaries[r.id] && <Button variant="ghost" icon={<Sparkles size={15} />} disabled={!!busy} onClick={() => void showSummary(r)}>{text('Show AI summary', 'AI ಸಾರಾಂಶ ತೋರಿಸಿ')}</Button>}
            {r.status === 'QUARANTINED' && r.scanStatus !== 'PENDING' && <Button variant="ghost" icon={<ShieldAlert size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':scan', () => services.rescanReport(r.id))}>{text('Retry safety check', 'ಮತ್ತೆ ಪರಿಶೀಲಿಸಿ')}</Button>}
            <Button variant="danger" icon={<Trash2 size={15} />} disabled={!!busy} onClick={() => remove(r)}>{text('Delete', 'ಅಳಿಸಿ')}</Button>
          </div>
        </article>)}
    </div></div></div>
  </WorkspaceShell>;
}
