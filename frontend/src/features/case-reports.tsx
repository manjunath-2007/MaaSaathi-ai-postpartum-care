import { useCallback, useEffect, useState } from 'react';
import { Download, FileText, Sparkles } from 'lucide-react';
import { Badge, Button, Notice, SectionHeading, TextareaField } from '../components/ui';
import { useAuth } from '../components/AuthContext';
import { useI18n } from '../i18n';
import { services, type ReportSummary, type StaffReport } from '../integrations/api/services';
import { AiSummaryPanel, CATEGORY_LABEL, openDownload } from './reports';

/** Reports the mother explicitly shared with this case. Every view and download is audited server-side. */
export function CaseReportsPanel({ caseId }: { caseId: string }) {
  const { text } = useI18n();
  const { user } = useAuth();
  const canReview = !!user?.permissions.includes('case.review');
  const [reports, setReports] = useState<StaffReport[]>([]);
  const [reason, setReason] = useState<string | null>(null);
  const [summaries, setSummaries] = useState<Record<string, ReportSummary>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const load = useCallback(() => services.caseReports(caseId).then(r => { setReports(r.reports); setReason(r.reason); }).catch((e: Error) => setError(e.message)), [caseId]);
  useEffect(() => { void load(); }, [load]);
  const run = async (key: string, action: () => Promise<unknown>) => {
    setBusy(key); setError('');
    try { await action(); await load(); } catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.'); } finally { setBusy(''); }
  };
  return <div className="card" style={{ marginTop: 18 }}><SectionHeading title={text('Reports shared by the mother', 'ತಾಯಿ ಹಂಚಿದ ವರದಿಗಳು')} description={text('Visible only while she keeps sharing them and you are assigned. Opening or downloading is recorded.', 'ಅವರು ಹಂಚಿಕೆ ಮುಂದುವರಿಸಿದವರೆಗೆ ಮತ್ತು ನೀವು ನಿಯೋಜಿತರಾಗಿರುವವರೆಗೆ ಮಾತ್ರ.')} />
    {error && <Notice tone="danger">{error}</Notice>}
    {reason && <Notice>{reason}</Notice>}
    {!reason && reports.length === 0 && <p className="muted"><FileText size={14} /> {text('No reports shared with this case.', 'ಈ ಕೇಸ್‌ಗೆ ವರದಿಗಳನ್ನು ಹಂಚಿಲ್ಲ.')}</p>}
    {reports.map(r => <article className="card" key={r.id} style={{ marginTop: 12 }}>
      <div className="card-header"><div><h3>{text(...CATEGORY_LABEL[r.category])}</h3><p className="muted">{r.id} · {Math.ceil(r.sizeBytes / 1024)} KB · {new Date(r.uploadedAt).toLocaleString()}</p></div></div>
      <div className="status-row"><Badge tone={r.reviewStatus === 'COMPLETED' ? 'success' : 'rose'}>{r.reviewStatus.replaceAll('_', ' ')}</Badge></div>
      {summaries[r.id] && <AiSummaryPanel summary={summaries[r.id]} />}
      <div className="status-row" style={{ flexWrap: 'wrap', marginTop: 10 }}>
        {r.downloadable ? <Button variant="secondary" icon={<Download size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':dl', () => openDownload(() => services.caseReportDownloadUrl(caseId, r.id)))}>{text('Download', 'ಡೌನ್‌ಲೋಡ್')}</Button> : <span className="muted">{text('File not available', 'ಕಡತ ಲಭ್ಯವಿಲ್ಲ')}</span>}
        {['COMPLETE', 'NEEDS_HUMAN_REVIEW'].includes(r.aiSummaryStatus) && !summaries[r.id] && <Button variant="ghost" icon={<Sparkles size={15} />} disabled={!!busy} onClick={() => void run(r.id + ':sum', async () => { const s = await services.caseReportSummary(caseId, r.id); setSummaries(c => ({ ...c, [r.id]: s })); })}>{text('AI summary (not a diagnosis)', 'AI ಸಾರಾಂಶ (ರೋಗನಿರ್ಣಯವಲ್ಲ)')}</Button>}
      </div>
      {canReview && r.reviewStatus !== 'COMPLETED' && <div className="form-grid" style={{ marginTop: 12 }}>
        {r.reviewStatus === 'IN_PROGRESS' && <TextareaField label={text('Human-review note (private to the care team)', 'ಪರಿಶೀಲನಾ ಟಿಪ್ಪಣಿ')} rows={3} value={notes[r.id] ?? ''} onChange={e => setNotes(n => ({ ...n, [r.id]: e.target.value }))} maxLength={4000} />}
        <Button disabled={!!busy} onClick={() => void run(r.id + ':rv', () => services.reviewReport(caseId, r.id, r.reviewStatus === 'NOT_STARTED' ? 'start' : 'complete', notes[r.id] ?? ''))}>{r.reviewStatus === 'NOT_STARTED' ? text('Start human review', 'ಪರಿಶೀಲನೆ ಆರಂಭಿಸಿ') : text('Complete review', 'ಪರಿಶೀಲನೆ ಮುಗಿಸಿ')}</Button>
      </div>}
    </article>)}
  </div>;
}
