import { useEffect, useState } from 'react';
import { ArrowUpRight, ClipboardList, FileText, HeartHandshake, HeartPulse, LockKeyhole, Mic, Phone, RefreshCw, Send, ShieldCheck, Upload, UserPlus } from 'lucide-react';
import { WorkspaceShell, PageTop, PublicShell } from '../components/Shells';
import { useAuth } from '../components/AuthContext';
import { useI18n } from '../i18n';
import { publicStaffLinksVisible } from '../lib/access';
import { Badge, Button, Checkbox, EmptyStateCard, Field, LinkButton, Notice, SelectField, TextareaField } from '../components/ui';
import { AiAuroraBlob } from '../components/lightswind/ai-aurora-blob';
import { CaseReportsPanel } from './case-reports';
import { services, casesWebSocket, type CaseAudit, type CaseDetail, type EligibleWorker, type RecoveryEvent, type Report, type ReportCategory, type VoiceCase, type VoiceMessage, type WorkerPatient } from '../integrations/api/services';

function useCareCases() {
  const [cases, setCases] = useState<VoiceCase[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const refresh = () => services.cases().then(rows => { setCases(rows); setError(''); }).catch((e: Error) => setError(e.message)).finally(() => setLoading(false));
  useEffect(() => {
    void refresh();
    let socket: WebSocket | undefined;
    try {
      socket = casesWebSocket();
      socket.onmessage = (event: MessageEvent<string>) => {
        try {
          const payload = JSON.parse(event.data) as { type: string };
          if (payload.type === 'case_created' || payload.type === 'case_updated') void refresh();
        } catch { /* ignore irrelevant event */ }
      };
    } catch { /* polling fallback */ }
    // WebSocket is a notification only; GET remains authoritative.
    const interval = window.setInterval(() => void refresh(), 30000);
    return () => { window.clearInterval(interval); socket?.close(); };
  }, []);
  return { cases, error, loading, refresh };
}

export function ConnectedWorkerPage() {
  const { text } = useI18n();
  const { cases, error, loading } = useCareCases();
  const [patients, setPatients] = useState<WorkerPatient[]>([]);
  const [patientSearch, setPatientSearch] = useState('');
  const [selectedPatientId, setSelectedPatientId] = useState<string>('');
  const [workerTab, setWorkerTab] = useState<'mothers' | 'visits' | 'cases'>('mothers');
  const [motherTab, setMotherTab] = useState<'overview' | 'timeline' | 'reports'>('overview');
  const [myContact, setMyContact] = useState({ full_name: '', locality: '', availability_status: 'available', work_phone: '' });
  const [contactMsg, setContactMsg] = useState('');
  const [contactErr, setContactErr] = useState('');
  const [assistTarget, setAssistTarget] = useState<WorkerPatient | null>(null);
  const [assistConsent, setAssistConsent] = useState(false);
  const [assistIdentity, setAssistIdentity] = useState(false);
  const [assistLang, setAssistLang] = useState<'en-IN' | 'kn-IN'>('en-IN');
  const [assistSession, setAssistSession] = useState<{ session_id: string; patient_name: string } | null>(null);
  const [assistMsgs, setAssistMsgs] = useState<VoiceMessage[]>([]);
  const [assistDraft, setAssistDraft] = useState('');
  const [assistBusy, setAssistBusy] = useState(false);
  const [dueVisits, setDueVisits] = useState<Array<{ id: string; patient_id: string; patient_name: string; scheduledFor: string; language: 'en' | 'kn'; channel: string; status: string; notes: string; isDue?: boolean; isOverdue?: boolean }>>([]);
  const [workerPlanFreq, setWorkerPlanFreq] = useState<'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly'>('standard');
  const [planNotice, setPlanNotice] = useState('');
  const [visitOutcomeNotes, setVisitOutcomeNotes] = useState<Record<string, string>>({});
  const [timelineItems, setTimelineItems] = useState<RecoveryEvent[]>([]);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineErr, setTimelineErr] = useState('');
  const [motherReports, setMotherReports] = useState<Report[]>([]);
  const [reportsLoading, setReportsLoading] = useState(false);
  const [reportCategory, setReportCategory] = useState<ReportCategory>('lab_or_scan');
  const [reportFile, setReportFile] = useState<File | null>(null);
  const [reportInPerson, setReportInPerson] = useState(true);
  const [reportBusy, setReportBusy] = useState(false);
  const [reportMsg, setReportMsg] = useState('');
  const [reportErr, setReportErr] = useState('');

  useEffect(() => {
    void services.workerPatients().then(list => {
      setPatients(list);
      if (list.length > 0) setSelectedPatientId(prev => prev || list[0].id);
    }).catch(() => {});
    void services.workerDueBrowserCalls().then(setDueVisits).catch(() => {});
    void services.staffMyContact().then(c => setMyContact({
      full_name: c.full_name, locality: c.locality, availability_status: c.availability_status, work_phone: c.work_phone,
    })).catch(() => {});
  }, []);

  const selectedPatient = patients.find(p => p.id === selectedPatientId) ?? patients[0] ?? null;

  const loadTimeline = async (patientId: string) => {
    setTimelineLoading(true); setTimelineErr('');
    try {
      setTimelineItems(await services.workerPatientTimeline(patientId));
    } catch (err) {
      setTimelineErr(err instanceof Error ? err.message : 'Unable to load recovery timeline.');
    } finally {
      setTimelineLoading(false);
    }
  };

  const loadReports = async (patientId: string) => {
    setReportsLoading(true); setReportErr('');
    try {
      setMotherReports(await services.workerPatientReports(patientId));
    } catch (err) {
      setReportErr(err instanceof Error ? err.message : 'Unable to load reports.');
    } finally {
      setReportsLoading(false);
    }
  };

  useEffect(() => {
    if (!selectedPatient) return;
    if (motherTab === 'timeline') void loadTimeline(selectedPatient.id);
    if (motherTab === 'reports') void loadReports(selectedPatient.id);
  }, [selectedPatient?.id, motherTab]);

  const filteredPatients = patients.filter(p => {
    const q = patientSearch.trim().toLowerCase();
    if (!q) return true;
    return p.full_name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q) || (p.locality || '').toLowerCase().includes(q);
  });

  const saveContact = async (e: React.FormEvent) => {
    e.preventDefault();
    setContactErr(''); setContactMsg('');
    try {
      await services.staffUpdateMyContact(myContact);
      setContactMsg(text('Professional contact details saved.', 'ವೃತ್ತಿಪರ ಸಂಪರ್ಕ ವಿವರಗಳನ್ನು ಉಳಿಸಲಾಗಿದೆ.'));
    } catch (err) { setContactErr(err instanceof Error ? err.message : 'Unable to save contact.'); }
  };

  const launchAssisted = async () => {
    if (!assistTarget || !assistConsent || !assistIdentity || assistBusy) return;
    setAssistBusy(true); setContactErr('');
    try {
      const res = await services.workerStartAssistedSession(assistTarget.id, {
        language: assistLang, maternal_consent_confirmed: assistConsent, maternal_identity_confirmed: assistIdentity,
      });
      setAssistSession({ session_id: res.session_id, patient_name: res.patient_name });
      setAssistMsgs([{ role: 'assistant', text: res.greeting, created_at: new Date().toISOString() }]);
    } catch (err) { setContactErr(err instanceof Error ? err.message : 'Could not start assisted session.'); }
    finally { setAssistBusy(false); }
  };

  const sendAssistedTurn = async () => {
    if (!assistSession || !assistDraft.trim() || assistBusy) return;
    const msgText = assistDraft.trim();
    setAssistDraft('');
    setAssistBusy(true);
    setAssistMsgs(prev => [...prev, { role: 'mother', text: msgText, created_at: new Date().toISOString() }]);
    try {
      const res = await services.turn(assistSession.session_id, msgText);
      setAssistMsgs(prev => [...prev, { role: 'assistant', text: res.reply, created_at: new Date().toISOString() }]);
    } catch (err) { setContactErr(err instanceof Error ? err.message : 'Turn failed.'); }
    finally { setAssistBusy(false); }
  };

  const uploadMotherReport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPatient || !reportFile || reportBusy) return;
    setReportBusy(true); setReportErr(''); setReportMsg('');
    try {
      await services.workerUploadReport(selectedPatient.id, reportFile, reportCategory, reportInPerson);
      setReportFile(null);
      setReportMsg(text('Report uploaded and linked to mother’s follow-ups.', 'ವರದಿಯನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ ತಾಯಿಯ ಫಾಲೋ-ಅಪ್‌ಗಳಿಗೆ ಜೋಡಿಸಲಾಗಿದೆ.'));
      await loadReports(selectedPatient.id);
    } catch (err) {
      setReportErr(err instanceof Error ? err.message : 'Unable to upload report.');
    } finally {
      setReportBusy(false);
    }
  };

  return <WorkspaceShell role="worker"><PageTop eyebrow={text('Health-worker workspace', 'ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರ ಕೆಲಸದ ಸ್ಥಳ')} title={text('Keep the next step clear.', 'ಮುಂದಿನ ಹೆಜ್ಜೆಯನ್ನು ಸ್ಪಷ್ಟವಾಗಿಡಿ.')} description={text('Only cases and mothers assigned to you are shown. Access requires an approved staff account.', 'ನಿಮಗೆ ನಿಯೋಜಿಸಿದ ಕೇಸ್‌ಗಳು ಮತ್ತು ತಾಯಂದಿರು ಮಾತ್ರ.')} />
  <div className="worker-tabs" role="tablist" aria-label={text('Worker sections', 'ಕಾರ್ಯಕರ್ತರ ವಿಭಾಗಗಳು')}>
    <button type="button" role="tab" aria-selected={workerTab === 'mothers'} className={`worker-tab ${workerTab === 'mothers' ? 'is-active' : ''}`} onClick={() => setWorkerTab('mothers')}>
      {text('Assigned mothers', 'ನಿಯೋಜಿತ ತಾಯಂದಿರು')} ({patients.length})
    </button>
    <button type="button" role="tab" aria-selected={workerTab === 'visits'} className={`worker-tab ${workerTab === 'visits' ? 'is-active' : ''}`} onClick={() => setWorkerTab('visits')}>
      {text('Follow-up check-ins', 'ಫಾಲೋ-ಅಪ್ ಚೆಕ್-ಇನ್‌ಗಳು')} ({dueVisits.length})
    </button>
    <button type="button" role="tab" aria-selected={workerTab === 'cases'} className={`worker-tab ${workerTab === 'cases' ? 'is-active' : ''}`} onClick={() => setWorkerTab('cases')}>
      {text('Support requests', 'ಬೆಂಬಲ ವಿನಂತಿಗಳು')} ({cases.length})
    </button>
  </div>
  <div className="workspace-grid"><div className="grid-span-8">
    {workerTab === 'mothers' && (
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header" style={{ flexWrap: 'wrap', gap: 10 }}>
          <h3>{text('Assigned mothers', 'ನಿಯೋಜಿತ ತಾಯಂದಿರು')}</h3>
          {patients.length > 0 && (
            <input
              className="input"
              style={{ maxWidth: 260 }}
              placeholder={text('Search mother by name, ID, locality…', 'ಹೆಸರು, ID ಅಥವಾ ಪ್ರದೇಶ ಹುಡುಕಿ…')}
              value={patientSearch}
              onChange={e => setPatientSearch(e.target.value)}
            />
          )}
        </div>
        {patients.length === 0 ? <EmptyStateCard icon={<UserPlus size={22} />} title={text('No mothers assigned yet', 'ಇನ್ನೂ ತಾಯಂದಿರನ್ನು ನಿಯೋಜಿಸಲಾಗಿಲ್ಲ')} description={text('Register a mother with assisted enrolment or ask a coordinator to assign.', 'ಸಹಾಯದ ನೋಂದಣಿ ಮೂಲಕ ತಾಯಿಯನ್ನು ಸೇರಿಸಿ.')} /> : (
          <>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12 }}>
              {filteredPatients.map(p => (
                <button
                  key={p.id}
                  type="button"
                  className={`worker-tab ${selectedPatient?.id === p.id ? 'is-active' : ''}`}
                  onClick={() => { setSelectedPatientId(p.id); setPlanNotice(''); }}
                >
                  {p.full_name} · {p.locality || p.id}
                </button>
              ))}
            </div>
            {selectedPatient && (
              <div className="card card--wash" style={{ marginTop: 14 }}>
                <div className="card-header" style={{ flexWrap: 'wrap', gap: 8 }}>
                  <div>
                    <h3 style={{ margin: 0 }}>{selectedPatient.full_name}</h3>
                    <p className="muted" style={{ fontSize: 13, margin: '4px 0 0' }}>{selectedPatient.id} · {selectedPatient.locality || text('No locality', 'ಪ್ರದೇಶ ನೀಡಿಲ್ಲ')} · {selectedPatient.followup_method}</p>
                  </div>
                  <Badge tone="rose">{selectedPatient.contact_method.replaceAll('_', ' ')}</Badge>
                </div>

                <div className="worker-tabs" role="tablist" aria-label={text('Mother workspace tabs', 'ತಾಯಿಯ ವಿಭಾಗಗಳು')}>
                  <button type="button" role="tab" aria-selected={motherTab === 'overview'} className={`worker-tab ${motherTab === 'overview' ? 'is-active' : ''}`} onClick={() => setMotherTab('overview')}>
                    {text('Overview & follow-ups', 'ಅವಲೋಕನ ಮತ್ತು ಫಾಲೋ-ಅಪ್')}
                  </button>
                  <button type="button" role="tab" aria-selected={motherTab === 'timeline'} className={`worker-tab ${motherTab === 'timeline' ? 'is-active' : ''}`} onClick={() => setMotherTab('timeline')}>
                    <HeartPulse size={14} style={{ marginRight: 5, verticalAlign: '-2px' }} />
                    {text('Recovery timeline', 'ಚೇತರಿಕೆ ಸಮಯರೇಖೆ')}
                  </button>
                  <button type="button" role="tab" aria-selected={motherTab === 'reports'} className={`worker-tab ${motherTab === 'reports' ? 'is-active' : ''}`} onClick={() => setMotherTab('reports')}>
                    <FileText size={14} style={{ marginRight: 5, verticalAlign: '-2px' }} />
                    {text('Medical reports', 'ವೈದ್ಯಕೀಯ ವರದಿಗಳು')}
                  </button>
                </div>

                {motherTab === 'overview' && (
                  <>
                    <div className="worker-action-row">
                      <Button variant="secondary" icon={<Mic size={15} />} onClick={() => { setAssistTarget(selectedPatient); setAssistSession(null); setAssistConsent(false); setAssistIdentity(false); setAssistLang(selectedPatient.preferred_language === 'kn' ? 'kn-IN' : 'en-IN'); }}>
                        {text('Assisted voice visit', 'ಸಹಾಯದ ಧ್ವನಿ ಭೇಟಿ')}
                      </Button>
                      {selectedPatient.contact_phone && selectedPatient.contact_method !== 'none' && (
                        <a className="button button--secondary" href={`tel:${selectedPatient.contact_phone.replace(/[^\d+]/g, '')}`}>
                          <Phone size={15} /> {text('Call mother', 'ತಾಯಿಗೆ ಕರೆ ಮಾಡಿ')} ({selectedPatient.contact_phone})
                        </a>
                      )}
                    </div>
                    <div className="worker-action-row" style={{ marginTop: 14 }}>
                      <SelectField label={text('Plan frequency', 'ಯೋಜನೆ ಆವರ್ತನ')} value={workerPlanFreq} onChange={e => setWorkerPlanFreq(e.target.value as 'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly')}>
                        <option value="standard">{text('Standard (8 milestones)', 'ಪ್ರಮಾಣಿತ')}</option>
                        <option value="daily">{text('Daily (every day)', 'ಪ್ರತಿದಿನ (ದೈನಂದಿನ)')}</option>
                        <option value="every_2_days">{text('Every 2 days', 'ಪ್ರತಿ 2 ದಿನಗಳಿಗೊಮ್ಮೆ')}</option>
                        <option value="every_3_days">{text('Every 3 days', 'ಪ್ರತಿ 3 ದಿನಗಳಿಗೊಮ್ಮೆ')}</option>
                        <option value="weekly">{text('Weekly', 'ವಾರಕ್ಕೊಮ್ಮೆ')}</option>
                        <option value="biweekly">{text('Biweekly', 'ಎರಡು ವಾರಕ್ಕೊಮ್ಮೆ')}</option>
                        <option value="monthly">{text('Monthly', 'ತಿಂಗಳಿಗೊಮ್ಮೆ')}</option>
                      </SelectField>
                      <Button variant="secondary" onClick={() => void services.workerScheduleSixMonths(selectedPatient.id, selectedPatient.preferred_language, 10, workerPlanFreq).then(r => { setPlanNotice(text(`Scheduled ${r.scheduled.length} follow-up check-ins (${workerPlanFreq}).`, `${r.scheduled.length} ಫಾಲೋ-ಅಪ್ ಚೆಕ್-ಇನ್‌ಗಳನ್ನು ನಿಗದಿಪಡಿಸಲಾಗಿದೆ.`)); return services.workerDueBrowserCalls().then(setDueVisits); })}>
                        {text('Schedule 6-month plan', '6-ತಿಂಗಳ ಯೋಜನೆ')}
                      </Button>
                    </div>
                    {planNotice && <div style={{ marginTop: 10 }}><Notice tone="success">{planNotice}</Notice></div>}
                  </>
                )}

                {motherTab === 'timeline' && (
                  <div>
                    <div className="card-header" style={{ marginBottom: 10 }}>
                      <span className="muted" style={{ fontSize: 13 }}>{text('Visible only to assigned health workers.', 'ನಿಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರಿಗೆ ಮಾತ್ರ ಕಾಣಿಸುತ್ತದೆ.')}</span>
                      <Button variant="ghost" icon={<RefreshCw size={14} />} onClick={() => void loadTimeline(selectedPatient.id)}>{text('Refresh', 'ರಿಫ್ರೆಶ್')}</Button>
                    </div>
                    {timelineErr && <Notice tone="danger">{timelineErr}</Notice>}
                    {timelineLoading ? <p className="muted">{text('Loading recovery timeline…', 'ಚೇತರಿಕೆ ಸಮಯರೇಖೆ ಲೋಡ್ ಆಗುತ್ತಿದೆ…')}</p> : timelineItems.length === 0 ? (
                      <EmptyStateCard icon={<HeartPulse size={22} />} title={text('No recovery events yet', 'ಇನ್ನೂ ಚೇತರಿಕೆ ಘಟನೆಗಳಿಲ್ಲ')} description={text('Events from visits, reports, and follow-ups for this mother will appear here.', 'ಈ ತಾಯಿಯ ಭೇಟಿಗಳು, ವರದಿಗಳು ಮತ್ತು ಫಾಲೋ-ಅಪ್‌ಗಳ ಘಟನೆಗಳು ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತವೆ.')} />
                    ) : timelineItems.map(item => (
                      <div className="card" key={item.id} style={{ marginTop: 10 }}>
                        <div className="card-header">
                          <strong>{item.label}</strong>
                          <Badge tone={item.status === 'pending_review' ? 'rose' : 'neutral'}>{item.status.replaceAll('_', ' ')}</Badge>
                        </div>
                        <p className="muted" style={{ fontSize: 12, margin: '4px 0' }}>{new Date(item.occurredAt).toLocaleString()}</p>
                        <p style={{ margin: '4px 0 8px' }}>{item.detail}</p>
                        <Badge>{item.source.replaceAll('_', ' ')}</Badge>
                      </div>
                    ))}
                  </div>
                )}

                {motherTab === 'reports' && (
                  <div>
                    <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
                      {text('Upload as many reports as needed with no time limit. Uploaded reports automatically reflect in the mother’s follow-ups.', 'ಸಮಯ ಮಿತಿಯಿಲ್ಲದೆ ಎಷ್ಟು ಬೇಕಾದರೂ ವರದಿಗಳನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ. ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ವರದಿಗಳು ತಾಯಿಯ ಫಾಲೋ-ಅಪ್‌ಗಳಲ್ಲಿ ಸ್ವಯಂಚಾಲಿತವಾಗಿ ಕಾಣಿಸುತ್ತವೆ.')}
                    </p>
                    <form className="form-grid" onSubmit={e => void uploadMotherReport(e)} style={{ marginBottom: 14 }}>
                      <SelectField label={text('Report category', 'ವರದಿ ವರ್ಗ')} value={reportCategory} onChange={e => setReportCategory(e.target.value as ReportCategory)}>
                        <option value="lab_or_scan">{text('Lab report / Scan', 'ಲ್ಯಾಬ್ ವರದಿ / ಸ್ಕ್ಯಾನ್')}</option>
                        <option value="discharge_summary">{text('Discharge summary', 'ಡಿಸ್ಚಾರ್ಜ್ ಸಾರಾಂಶ')}</option>
                        <option value="prescription">{text('Prescription', 'ಔಷಧಿ ಚೀಟಿ')}</option>
                        <option value="lactation_or_postpartum">{text('Lactation / Postpartum note', 'ಸ್ತನ್ಯಪಾನ / ಪ್ರಸವೋತ್ತರ ಟಿಪ್ಪಣಿ')}</option>
                        <option value="vaccination_or_appointment">{text('Vaccination / Appointment', 'ಲಸಿಕೆ / ಭೇಟಿ')}</option>
                        <option value="other">{text('Other medical record', 'ಇತರ ವೈದ್ಯಕೀಯ ದಾಖಲೆ')}</option>
                      </SelectField>
                      <label className="field">
                        <span>{text('Report file (PDF, JPG, PNG · max 10 MB each)', 'ವರದಿ ಫೈಲ್ (PDF, JPG, PNG)')}</span>
                        <input type="file" accept=".pdf,image/jpeg,image/png" onChange={e => setReportFile(e.target.files?.[0] ?? null)} />
                      </label>
                      <Checkbox label={text('Confirmed in person with mother', 'ತಾಯಿಯೊಂದಿಗೆ ನೇರವಾಗಿ ದೃಢಪಡಿಸಲಾಗಿದೆ')} checked={reportInPerson} onChange={setReportInPerson} />
                      <Button type="submit" variant="secondary" icon={<Upload size={15} />} disabled={!reportFile || reportBusy}>
                        {reportBusy ? text('Uploading…', 'ಅಪ್‌ಲೋಡ್ ಆಗುತ್ತಿದೆ…') : text('Upload report', 'ವರದಿ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ')}
                      </Button>
                    </form>
                    {reportMsg && <Notice tone="success">{reportMsg}</Notice>}
                    {reportErr && <Notice tone="danger">{reportErr}</Notice>}
                    {reportsLoading ? <p className="muted">{text('Loading reports…', 'ವರದಿಗಳು ಲೋಡ್ ಆಗುತ್ತಿವೆ…')}</p> : motherReports.length === 0 ? (
                      <p className="muted">{text('No reports uploaded for this mother yet.', 'ಈ ತಾಯಿಗಾಗಿ ಇನ್ನೂ ಯಾವುದೇ ವರದಿ ಅಪ್‌ಲೋಡ್ ಮಾಡಿಲ್ಲ.')}</p>
                    ) : motherReports.map(rep => (
                      <div className="card" key={rep.id} style={{ marginTop: 10 }}>
                        <div className="card-header">
                          <strong>{rep.filename}</strong>
                          <Badge tone={rep.status === 'READY' ? 'rose' : 'danger'}>{rep.status}</Badge>
                        </div>
                        <p className="muted" style={{ fontSize: 12, margin: '4px 0 0' }}>
                          {rep.category.replaceAll('_', ' ')} · {new Date(rep.uploadedAt).toLocaleString()} · OCR: {rep.ocrStatus}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    )}

    {workerTab === 'visits' && (
      <div className="card" style={{ marginBottom: 18 }}>
        <h3>{text('Upcoming assisted browser check-ins', 'ಮುಂದಿನ ಸಹಾಯದ ಬ್ರೌಸರ್ ಚೆಕ್-ಇನ್‌ಗಳು')}</h3>
        {dueVisits.length === 0 ? (
          <EmptyStateCard icon={<ClipboardList size={22} />} title={text('No scheduled check-ins', 'ನಿಗದಿತ ಚೆಕ್-ಇನ್‌ಗಳಿಲ್ಲ')} description={text('Schedule a 6-month plan from the Assigned mothers tab.', 'ನಿಯೋಜಿತ ತಾಯಂದಿರ ಟ್ಯಾಬ್‌ನಿಂದ 6-ತಿಂಗಳ ಯೋಜನೆ ರಚಿಸಿ.')} />
        ) : dueVisits.map(v => {
          const note = visitOutcomeNotes[v.id] ?? '';
          return (
            <div key={v.id} style={{ display: 'grid', gap: 8, padding: '10px 0', borderTop: '1px solid var(--border)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 13 }}><strong>{v.patient_name}</strong> · {new Date(v.scheduledFor).toLocaleString()} · <span className="muted">{v.notes}</span></span>
                <Badge tone={v.isOverdue ? 'danger' : v.isDue ? 'rose' : 'neutral'}>{v.isOverdue ? text('Overdue', 'ಬಾಕಿ') : v.isDue ? text('Due now', 'ಈಗ ಸಮಯ') : v.channel.replaceAll('_', ' ')}</Badge>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <input
                  className="input"
                  style={{ flex: 1, minWidth: 180 }}
                  placeholder={text('Documented follow-up outcome (min 5 chars)…', 'ದಾಖಲಿತ ಫಾಲೋ-ಅಪ್ ಫಲಿತಾಂಶ…')}
                  value={note}
                  onChange={e => setVisitOutcomeNotes(prev => ({ ...prev, [v.id]: e.target.value }))}
                />
                <Button
                  variant="secondary"
                  disabled={note.trim().length < 5}
                  onClick={() => void services.workerCompleteBrowserCall(v.id, undefined, note.trim()).then(() => services.workerDueBrowserCalls().then(setDueVisits))}
                >
                  {text('Complete with outcome', 'ಫಲಿತಾಂಶದೊಂದಿಗೆ ಪೂರ್ಣಗೊಳಿಸಿ')}
                </Button>
              </div>
            </div>
          );
        })}
      </div>
    )}

    {assistTarget && (
      <div className="card card--wash" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <Badge tone="peach">{text('ASSISTED HOME-VISIT SESSION', 'ಸಹಾಯದ ಮನೆ-ಭೇಟಿ ಸಂಭಾಷಣೆ')}</Badge>
            <h3 style={{ marginTop: 8 }}>{assistTarget.full_name} ({assistTarget.id})</h3>
          </div>
          <Button variant="ghost" onClick={() => { setAssistTarget(null); setAssistSession(null); }}>{text('Close', 'ಮುಚ್ಚಿ')}</Button>
        </div>
        {!assistSession ? (
          <div className="form-grid" style={{ marginTop: 12 }}>
            <SelectField label={text('Visit language', 'ಭೇಟಿಯ ಭಾಷೆ')} value={assistLang} onChange={e => setAssistLang(e.target.value as 'en-IN' | 'kn-IN')}>
              <option value="en-IN">English</option>
              <option value="kn-IN">ಕನ್ನಡ</option>
            </SelectField>
            <Checkbox label={text('I confirmed the mother’s identity', 'ತಾಯಿಯ ಗುರುತನ್ನು ದೃಢಪಡಿಸಲಾಗಿದೆ')} checked={assistIdentity} onChange={setAssistIdentity} />
            <Checkbox label={text('Mother explicitly consents to this assisted MaaSaathi voice session', 'ಈ ಸಹಾಯದ ಮಾಸಾಥಿ ಸಂಭಾಷಣೆಗೆ ತಾಯಿ ಒಪ್ಪಿದ್ದಾರೆ')} checked={assistConsent} onChange={setAssistConsent} />
            <Button disabled={!assistConsent || !assistIdentity || assistBusy} onClick={() => void launchAssisted()}>{assistBusy ? 'Starting…' : text('Begin assisted voice session', 'ಸಹಾಯದ ಸಂಭಾಷಣೆ ಆರಂಭಿಸಿ')}</Button>
          </div>
        ) : (
          <div style={{ marginTop: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 12 }}>
              <AiAuroraBlob size={180} variant={assistBusy ? 'thinking' : 'listening'} color1="#10b981" color2="#6366f1" isListening={!assistBusy} />
            </div>
            <div className="voice-transcript" role="log" aria-live="polite">
              {assistMsgs.map((m, i) => (
                <div className={`voice-message voice-message--${m.role}`} key={`${i}-${m.created_at}`}>
                  <strong>{m.role === 'mother' ? assistSession.patient_name : 'MaaSaathi AI'}</strong>
                  <p>{m.text}</p>
                </div>
              ))}
            </div>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <TextareaField label={text('Mother response', 'ತಾಯಿಯ ಮಾತು')} rows={2} value={assistDraft} onChange={e => setAssistDraft(e.target.value)} placeholder={text('e.g. Yes, I am comfortable…', 'ಉದಾ: ಹೌದು, ಆರಾಮದಾಯಕವಾಗಿದೆ…')} />
              <Button disabled={!assistDraft.trim() || assistBusy} icon={<Send size={15} />} onClick={() => void sendAssistedTurn()}>{assistBusy ? 'Thinking…' : text('Send', 'ಕಳುಹಿಸಿ')}</Button>
            </div>
          </div>
        )}
      </div>
    )}

    {workerTab === 'cases' && (
      <div className="card"><h3>{text('Assigned support requests', 'ನಿಯೋಜಿತ ಬೆಂಬಲ ವಿನಂತಿಗಳು')}</h3>{error && <Notice tone="danger">{error}</Notice>}{loading && <p>Loading…</p>}{cases.length === 0 ? <EmptyStateCard icon={<ClipboardList size={23} />} title={text('No cases assigned yet', 'ಇನ್ನೂ ಕೇಸ್ ನಿಯೋಜಿಸಲಾಗಿಲ್ಲ')} description={text('Assigned support requests appear here.', 'ನಿಯೋಜಿತ ವಿನಂತಿಗಳು ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತವೆ.')} /> : cases.slice(0, 8).map(item => <div className="card" style={{ marginTop: 12 }} key={item.id}><div className="card-header"><h3>{item.id}</h3><Badge tone={item.priority === 'urgent' ? 'danger' : 'rose'}>{item.priority}</Badge></div><p>{item.reason} · {item.status}</p><a className="button button--secondary" href={`/care-team/case/${item.id}`}>{text('Open case', 'ಕೇಸ್ ತೆರೆಯಿರಿ')} <ArrowUpRight size={16} /></a></div>)}</div>
    )}</div><div className="grid-span-4"><div className="card card--peach" style={{ marginBottom: 18 }}><h3>{text('Assisted enrolment', 'ಸಹಾಯದ ನೋಂದಣಿ')}</h3><p>{text('Register a mother with or without a phone and record explicit consent.', 'ಫೋನ್ ಇರಲಿ ಅಥವಾ ಇಲ್ಲದಿರಲಿ ತಾಯಿಯನ್ನು ನೋಂದಾಯಿಸಿ.')}</p><a className="button button--secondary" href="/worker/enrol">{text('Open enrolment', 'ನೋಂದಣಿ ತೆರೆಯಿರಿ')} <UserPlus size={16} /></a></div>
    <form className="card form-card" onSubmit={e => void saveContact(e)}>
      <div className="card-header"><h3>{text('My professional contact', 'ನನ್ನ ವೃತ್ತಿಪರ ಸಂಪರ್ಕ')}</h3><Phone size={18} color="var(--berry)" /></div>
      <div className="form-grid" style={{ marginTop: 12 }}>
        <Field label={text('Display name', 'ಹೆಸರು')} value={myContact.full_name} onChange={e => setMyContact(s => ({ ...s, full_name: e.target.value }))} />
        <Field label={text('Assigned locality', 'ಪ್ರದೇಶ')} value={myContact.locality} onChange={e => setMyContact(s => ({ ...s, locality: e.target.value }))} placeholder="e.g. Jayanagar, Mysuru" />
        <Field label={text('Designated work phone', 'ವೃತ್ತಿಪರ ಫೋನ್ ಸಂಖ್ಯೆ')} type="tel" value={myContact.work_phone} onChange={e => setMyContact(s => ({ ...s, work_phone: e.target.value }))} placeholder="+91 98765 43210" />
        <SelectField label={text('Availability', 'ಲಭ್ಯತೆ')} value={myContact.availability_status} onChange={e => setMyContact(s => ({ ...s, availability_status: e.target.value }))}>
          <option value="available">Available</option>
          <option value="busy">Busy</option>
          <option value="unavailable">Unavailable</option>
        </SelectField>
        <Button type="submit" variant="secondary">{text('Save contact', 'ಸಂಪರ್ಕ ಉಳಿಸಿ')}</Button>
        {contactMsg && <Notice tone="success">{contactMsg}</Notice>}
        {contactErr && <Notice tone="danger">{contactErr}</Notice>}
      </div>
    </form></div></div></WorkspaceShell>;
}

export function PublicWorkerPage() {
  const { text } = useI18n();
  const { user, loading } = useAuth();
  return <PublicShell><main className="inner-public"><div className="container inner-public__grid">
    <div className="inner-public__copy">
      <PageTop eyebrow={text('For health workers', 'ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರಿಗಾಗಿ')} title={text('Support a mother’s next step.', 'ತಾಯಿಯ ಮುಂದಿನ ಹೆಜ್ಜೆಗೆ ಬೆಂಬಲ ನೀಡಿ.')} description={text('The case queue and enrolment tools are available to authorized workers.', 'ಅನುಮೋದಿತ ಸಿಬ್ಬಂದಿಗೆ ಕೇಸ್ ಮತ್ತು ನೋಂದಣಿ ಸಾಧನಗಳು ಲಭ್ಯ.')}/>
      {publicStaffLinksVisible(user, loading) && <div className="hero__actions"><LinkButton href="/worker/dashboard" variant="primary">{text('Open worker workspace', 'Worker workspace ತೆರೆಯಿರಿ')}</LinkButton><LinkButton href="/care-team/apply" variant="secondary">{text('Apply to join the care team', 'ಆರೈಕೆ ತಂಡಕ್ಕೆ ಅರ್ಜಿ ಹಾಕಿ')}</LinkButton></div>}
    </div>
    <aside className="side-note"><ShieldCheck size={22} color="var(--berry)" /><h2>{text('Care tools stay protected.', 'ಆರೈಕೆ ಸಾಧನಗಳು ಸುರಕ್ಷಿತವಾಗಿರುತ್ತವೆ.')}</h2><p>{text('Staff sign-in and backend permissions protect care-team records.', 'ಸಿಬ್ಬಂದಿ ಪ್ರವೇಶ ಮತ್ತು ಅನುಮತಿಗಳು ಆರೈಕೆ ತಂಡದ ದಾಖಲೆಗಳನ್ನು ರಕ್ಷಿಸುತ್ತವೆ.')}</p></aside>
  </div></main></PublicShell>;
}

export function ConnectedWorkerEnrolPage() {
  const { text } = useI18n();
  const [fullName, setFullName] = useState('');
  const [age, setAge] = useState('');
  const [locality, setLocality] = useState('');
  const [deliveryDate, setDeliveryDate] = useState('');
  const [language, setLanguage] = useState<'en' | 'kn'>('kn');
  const [contactMethod, setContactMethod] = useState<'personal_phone' | 'shared_phone' | 'contact_person' | 'none'>('none');
  const [contactPhone, setContactPhone] = useState('');
  const [altPhone, setAltPhone] = useState('');
  const [contactPersonName, setContactPersonName] = useState('');
  const [contactPersonRel, setContactPersonRel] = useState('');
  const [contactPersonPurpose, setContactPersonPurpose] = useState('');
  const [preferredTime, setPreferredTime] = useState('morning');
  const [consent, setConsent] = useState(false);
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const save = async (event: React.FormEvent) => {
    event.preventDefault(); if (!consent) return;
    setBusy(true); setError('');
    try {
      const item = await services.workerRegisterPatient({
        full_name: fullName.trim(),
        age: age ? Number(age) : undefined,
        preferred_language: language,
        contact_method: contactMethod,
        contact_phone: contactPhone.trim(),
        alt_phone: altPhone.trim(),
        contact_person_name: contactPersonName.trim(),
        contact_person_relationship: contactPersonRel.trim(),
        contact_person_purpose: contactPersonPurpose.trim(),
        preferred_contact_time: preferredTime,
        locality: locality.trim(),
        delivery_date: deliveryDate || undefined,
        consent_granted: consent,
        consent_basis: 'in_person_verbal',
        followup_method: contactMethod === 'none' ? 'worker_visit' : 'phone_call',
      });
      setResult(`${item.id} · ${item.followup_method} · Claim token: ${item.claim_token}`);
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to register mother.'); }
    finally { setBusy(false); }
  };
  return <WorkspaceShell role="worker"><PageTop backHref="/worker/dashboard" eyebrow={text('Assisted enrolment', 'ಸಹಾಯದ ನೋಂದಣಿ')} title={text('Register a mother with consent.', 'ಸಮ್ಮತಿಯೊಂದಿಗೆ ತಾಯಿಯನ್ನು ನೋಂದಾಯಿಸಿ.')} description={text('Works even if the mother has no personal phone or email address.', 'ಸ್ವಂತ ಫೋನ್ ಅಥವಾ ಇಮೇಲ್ ಇಲ್ಲದಿದ್ದರೂ ನೋಂದಾಯಿಸಬಹುದು.')} /><div className="workspace-grid"><div className="grid-span-7"><div className="card form-card">{result ? <EmptyStateCard icon={<ShieldCheck size={23} />} title={text('Mother registered', 'ತಾಯಿ ನೋಂದಾಯಿಸಲಾಗಿದೆ')} description={result} action={<Button variant="secondary" onClick={() => { setFullName(''); setAge(''); setContactPhone(''); setAltPhone(''); setConsent(false); setResult(''); }}>{text('Register another mother', 'ಮತ್ತೊಬ್ಬ ತಾಯಿಯನ್ನು ನೋಂದಾಯಿಸಿ')}</Button>} /> : <form className="form-grid" onSubmit={e => void save(e)}>
    <Field label={text('Mother full name', 'ತಾಯಿಯ ಪೂರ್ಣ ಹೆಸರು')} value={fullName} onChange={e => setFullName(e.target.value)} required placeholder="e.g. Lakshmi Devi" />
    <Field label={text('Age', 'ವಯಸ್ಸು')} type="number" min={10} max={120} value={age} onChange={e => setAge(e.target.value)} placeholder="25" />
    <Field label={text('Locality / village / ward', 'ಪ್ರದೇಶ / ಗ್ರಾಮ / ವಾರ್ಡ್')} value={locality} onChange={e => setLocality(e.target.value)} placeholder="e.g. Nanjangud" />
    <Field label={text('Delivery date (optional)', 'ಹೆರಿಗೆ ದಿನಾಂಕ (ಐಚ್ಛಿಕ)')} type="date" value={deliveryDate} onChange={e => setDeliveryDate(e.target.value)} />
    <SelectField label={text('Language', 'ಭಾಷೆ')} value={language} onChange={e => setLanguage(e.target.value as 'en' | 'kn')}><option value="kn">ಕನ್ನಡ</option><option value="en">English</option></SelectField>
    <SelectField label={text('Contact type', 'ಸಂಪರ್ಕದ ಪ್ರಕಾರ')} value={contactMethod} onChange={e => setContactMethod(e.target.value as 'personal_phone' | 'shared_phone' | 'contact_person' | 'none')}><option value="none">No phone access</option><option value="personal_phone">Personal mobile</option><option value="shared_phone">Shared family phone</option><option value="contact_person">Trusted person phone</option></SelectField>
    {contactMethod !== 'none' && <Field label={text('Primary mobile (Indian 10-digit)', 'ಮುಖ್ಯ ಮೊಬೈಲ್')} type="tel" value={contactPhone} onChange={e => setContactPhone(e.target.value)} placeholder="+91 98765 43210" />}
    {contactMethod !== 'none' && <Field label={text('Optional alternative number', 'ಪರ್ಯಾಯ ಸಂಖ್ಯೆ (ಐಚ್ಛಿಕ)')} type="tel" value={altPhone} onChange={e => setAltPhone(e.target.value)} placeholder="+91 98765 00000" />}
    {contactMethod === 'contact_person' && <>
      <Field label={text('Trusted person name', 'ವಿಶ್ವಾಸಾರ್ಹ ವ್ಯಕ್ತಿಯ ಹೆಸರು')} value={contactPersonName} onChange={e => setContactPersonName(e.target.value)} required />
      <Field label={text('Relationship to mother', 'ತಾಯಿಯೊಂದಿಗಿನ ಸಂಬಂಧ')} value={contactPersonRel} onChange={e => setContactPersonRel(e.target.value)} required placeholder="e.g. Sister / Mother" />
      <Field label={text('Permitted contact purpose', 'ಸಂಪರ್ಕದ ಉದ್ದೇಶ')} value={contactPersonPurpose} onChange={e => setContactPersonPurpose(e.target.value)} required placeholder="e.g. Scheduling home visit only" />
    </>}
    <SelectField label={text('Preferred contact time', 'ಸಂಪರ್ಕಿಸಲು ಉತ್ತಮ ಸಮಯ')} value={preferredTime} onChange={e => setPreferredTime(e.target.value)}><option value="morning">Morning</option><option value="afternoon">Afternoon</option><option value="evening">Evening</option><option value="anytime">Anytime</option></SelectField>
    <Checkbox label={text('Mother has consented to assisted registration', 'ಸಹಾಯದ ನೋಂದಣಿಗೆ ತಾಯಿ ಒಪ್ಪಿದ್ದಾರೆ')} checked={consent} onChange={setConsent} />
    <Button type="submit" disabled={!consent || busy} icon={<UserPlus size={16} />}>{busy ? 'Saving…' : text('Register mother', 'ತಾಯಿಯನ್ನು ನೋಂದಾಯಿಸಿ')}</Button>
  </form>}{error && <Notice tone="danger">{error}</Notice>}</div></div><div className="grid-span-5"><div className="card card--peach"><LockKeyhole size={21} color="var(--berry)" /><h3>{text('Shared phones need care', 'ಹಂಚಿದ ಫೋನ್‌ಗಳಿಗೆ ಎಚ್ಚರಿಕೆ')}</h3><p>{text('Private health details are not shared with the owner of a shared phone.', 'ಹಂಚಿಕೆಯ ಫೋನ್ ಮಾಲೀಕರಿಗೆ ಖಾಸಗಿ ಆರೋಗ್ಯ ಮಾಹಿತಿ ನೀಡುವುದಿಲ್ಲ.')}</p></div></div></div></WorkspaceShell>;
}

export function ConnectedCareTeamPage() {
  const { text } = useI18n();
  const auth = useAuth();
  const canAssign = !!auth.user?.permissions.includes('case.assign');
  const { cases, error, loading, refresh } = useCareCases();
  const [patients, setPatients] = useState<WorkerPatient[]>([]);
  const [workers, setWorkers] = useState<EligibleWorker[]>([]);
  const [workerSearch, setWorkerSearch] = useState('');
  const [selPatient, setSelPatient] = useState('');
  const [selWorker, setSelWorker] = useState('');
  const [assignMsg, setAssignMsg] = useState('');
  const [assignErr, setAssignErr] = useState('');
  useEffect(() => {
    if (!canAssign) return;
    void services.workerPatients().then(setPatients).catch(() => {});
  }, [canAssign]);
  useEffect(() => {
    if (!canAssign) return;
    void services.eligibleWorkers(workerSearch).then(setWorkers).catch(() => {});
  }, [canAssign, workerSearch]);
  const assignPatient = async () => {
    if (!selPatient || !selWorker) return;
    setAssignErr(''); setAssignMsg('');
    try {
      const res = await services.workerAssignPatient(selPatient, selWorker);
      setAssignMsg(`${res.status}: ${selPatient}`);
      void services.workerPatients().then(setPatients).catch(() => {});
    } catch (e) { setAssignErr(e instanceof Error ? e.message : 'Assignment failed.'); }
  };
  return <WorkspaceShell role="care"><PageTop eyebrow={text('Care-team workspace', 'ಆರೈಕೆ ತಂಡದ ಸ್ಥಳ')} title={text('Review with care.', 'ಕಾಳಜಿಯಿಂದ ಪರಿಶೀಲಿಸಿ.')} description={text('Review recorded support cases and coordinate follow-up.', 'ಬೆಂಬಲ ವಿನಂತಿಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ಮುಂದಿನ ಕ್ರಮ ನಿರ್ವಹಿಸಿ.')} /><div className="workspace-grid"><div className="grid-span-8"><div className="card"><div className="card-header"><div><h3>{text('Case queue', 'ಕೇಸ್ ಪಟ್ಟಿ')}</h3><p>{text('Live WebSocket alerts + server-confirmed status.', 'ಲೈವ್ ಸೂಚನೆಗಳು ಮತ್ತು ಸರ್ವರ್ ದೃಢಪಡಿಸಿದ ಸ್ಥಿತಿ.')}</p></div></div>{error && <Notice tone="danger">{error}</Notice>}{loading && <p>Loading…</p>}{cases.length === 0 ? <EmptyStateCard icon={<ClipboardList size={24} />} title={text('No handoffs yet', 'ಇನ್ನೂ ಹ್ಯಾಂಡಾಫ್ ಇಲ್ಲ')} description={text('Create one by asking for a human in the voice conversation.', 'ಧ್ವನಿ ಸಂಭಾಷಣೆಯಲ್ಲಿ ಮಾನವ ಸಹಾಯ ಕೇಳಿ.')} /> : cases.map(item => <article className="case-card" key={item.id}><span className="case-card__icon"><HeartHandshake size={20} /></span><div><h3>{item.id}</h3><p>{item.reason} · {item.status}</p><small>{new Date(item.created_at).toLocaleString()}</small></div><div className="case-card__side"><Badge tone={item.priority === 'urgent' ? 'danger' : 'rose'}>{item.priority}</Badge><a className="button button--ghost" href={`/care-team/case/${encodeURIComponent(item.id)}`}>Open <ArrowUpRight size={15} /></a></div></article>)}<Button variant="ghost" onClick={() => void refresh()}>{text('Refresh list', 'ಪಟ್ಟಿಯನ್ನು ನವೀಕರಿಸಿ')}</Button></div>
  {canAssign && <div className="card" style={{ marginTop: 18 }}><h3>{text('Assign / Reassign Mother to ASHA or Coordinator', 'ತಾಯಿಯನ್ನು ASHA ಅಥವಾ ಸಂಯೋಜಕರಿಗೆ ನಿಯೋಜಿಸಿ')}</h3><div className="form-grid" style={{ marginTop: 12 }}>
    <SelectField label={text('Mother / Patient', 'ತಾಯಿ / ರೋಗಿ')} value={selPatient} onChange={e => setSelPatient(e.target.value)}><option value="">Choose mother</option>{patients.map(p => <option key={p.id} value={p.id}>{p.full_name} ({p.id}) · {p.locality || 'General'}</option>)}</SelectField>
    <Field label={text('Search active eligible worker', 'ಸಕ್ರಿಯ ಕಾರ್ಯಕರ್ತರನ್ನು ಹುಡುಕಿ')} value={workerSearch} onChange={e => setWorkerSearch(e.target.value)} placeholder="Name or locality…" />
    <SelectField label={text('Eligible worker', 'ಅರ್ಹ ಕಾರ್ಯಕರ್ತ')} value={selWorker} onChange={e => setSelWorker(e.target.value)}><option value="">Choose worker</option>{workers.map(w => <option key={w.id} value={w.id}>{w.name} ({w.role.replaceAll('_', ' ')}) · {w.locality || 'General'} · {w.availability_status}{w.work_phone ? ` · ${w.work_phone}` : ''}</option>)}</SelectField>
    <Button variant="secondary" disabled={!selPatient || !selWorker} onClick={() => void assignPatient()}>{text('Assign mother', 'ನಿಯೋಜಿಸಿ')}</Button>
    {assignMsg && <Notice tone="success">{assignMsg}</Notice>}
    {assignErr && <Notice tone="danger">{assignErr}</Notice>}
  </div></div>}
  </div><div className="grid-span-4"><div className="card card--wash"><h3>{text('Status is not clinical care', 'ಸ್ಥಿತಿ ವೈದ್ಯಕೀಯ ಆರೈಕೆ ಅಲ್ಲ')}</h3><div className="form-grid" style={{ marginTop: 16 }}><Badge tone="rose">CREATED · awaiting assignment</Badge><Badge>ACKNOWLEDGED · staff acknowledged</Badge><Badge>CONTACT_ATTEMPTED · contact recorded</Badge><Badge tone="danger">ESCALATED · urgency flagged</Badge></div><Notice tone="warning">{text('Staff access requires administrator approval and is limited to assigned cases.', 'ಸಿಬ್ಬಂದಿ ಪ್ರವೇಶಕ್ಕೆ ನಿರ್ವಾಹಕರ ಅನುಮೋದನೆ ಅಗತ್ಯ; ನಿಯೋಜಿತ ಕೇಸ್‌ಗಳಿಗೆ ಮಾತ್ರ.')}</Notice></div></div></div></WorkspaceShell>;
}

export function ConnectedCareCasePage() {
  const { text } = useI18n();
  const auth = useAuth();
  const canAssign = !!auth.user?.permissions.includes('case.assign');
  const [staffOptions, setStaffOptions] = useState<Array<{ id: string; email: string; role: string }>>([]);
  const [selectedStaff, setSelectedStaff] = useState('');
  const [assigning, setAssigning] = useState(false);
  const id = decodeURIComponent(window.location.pathname.split('/').pop() || '');
  const [item, setItem] = useState<CaseDetail | null>(null);
  const [audit, setAudit] = useState<CaseAudit[]>([]);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('ACKNOWLEDGED');
  const [detail, setDetail] = useState('');
  const [busy, setBusy] = useState(false);
  const load = async () => {
    try {
      const detail = await services.caseDetail(id);
      setItem(detail);
      setStatus(current => detail.allowed_transitions.includes(current) ? current : detail.allowed_transitions[0] ?? '');
      setAudit(await services.caseAudit(id));
      setError('');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load case.'); }
  };
  useEffect(() => { void load(); }, [id]);
  useEffect(() => { if (canAssign) void services.assignableStaff().then(setStaffOptions).catch(e => setError(e instanceof Error ? e.message : 'Could not load staff list.')); }, [canAssign]);
  const save = async () => {
    if (!item || busy) return;
    setBusy(true); setError('');
    if (!status || !item.allowed_transitions.includes(status)) return;
    try { await services.updateCaseVersioned(item.id, status, detail, item.version); await load(); setDetail(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Update failed.'); }
    finally { setBusy(false); }
  };
  return <WorkspaceShell role="care"><PageTop backHref="/care-team" eyebrow={item ? text('Support request', 'ಬೆಂಬಲ ವಿನಂತಿ') : text('Support request', 'ಬೆಂಬಲ ವಿನಂತಿ')} title={item ? item.id : text('Case detail', 'ಕೇಸ್ ವಿವರ')} description={text('Every status change is recorded. Updates do not place a telephone call.', 'ಪ್ರತಿ ಸ್ಥಿತಿ ಬದಲಾವಣೆ ದಾಖಲಾಗುತ್ತದೆ. ಸ್ವಯಂಚಾಲಿತ ಕರೆ ಮಾಡುವುದಿಲ್ಲ.')} /><div className="workspace-grid"><div className="grid-span-8"><div className="card">{error && <Notice tone="danger">{error}</Notice>}{!item ? <EmptyStateCard title={text('Case not found', 'ಕೇಸ್ ಸಿಕ್ಕಿಲ್ಲ')} description={text('Return to the queue to choose an existing case.', 'ಅಸ್ತಿತ್ವದಲ್ಲಿರುವ ಕೇಸ್ ಆಯ್ಕೆ ಮಾಡಲು ಹಿಂದಿರುಗಿ.')} /> : <><div className="card-header"><h3>{item.reason}</h3><Badge tone={item.priority === 'urgent' ? 'danger' : 'rose'}>{item.priority}</Badge></div><p>{item.summary}</p><div className="status-row"><Badge tone="rose">{item.status}</Badge><Badge>{item.assigned_role}</Badge></div><p className="muted">{item.mother_id} · {new Date(item.created_at).toLocaleString()}</p>{canAssign && <div className="form-grid" style={{ marginTop: 20 }}>
            <SelectField label={text('Assign to approved care-team member', 'ಅನುಮೋದಿತ ಸಿಬ್ಬಂದಿಗೆ ನಿಯೋಜಿಸಿ')} value={selectedStaff} onChange={e => setSelectedStaff(e.target.value)}>
              <option value="">{text('Choose staff member', 'ಸಿಬ್ಬಂದಿಯನ್ನು ಆರಿಸಿ')}</option>
              {staffOptions.map(s => <option key={s.id} value={s.id}>{s.email} · {s.role}</option>)}
            </SelectField>
            <Button variant="secondary" disabled={!selectedStaff || assigning} onClick={() => { setAssigning(true); setError(''); void services.assignCase(id, selectedStaff).then(() => { setSelectedStaff(''); return load(); }).catch(e => setError(e instanceof Error ? e.message : 'Assignment failed.')).finally(() => setAssigning(false)); }}>{text('Assign case', 'ಕೇಸ್ ನಿಯೋಜಿಸಿ')}</Button>
          </div>}
          <div className="form-grid" style={{ marginTop: 20 }}>{item.allowed_transitions.length === 0 ? <Notice>{text('No status changes are available to you for this case.', 'ಈ ಕೇಸ್‌ಗೆ ನಿಮಗೆ ಯಾವುದೇ ಸ್ಥಿತಿ ಬದಲಾವಣೆ ಲಭ್ಯವಿಲ್ಲ.')}</Notice> : <SelectField label={text('Next status', 'ಮುಂದಿನ ಸ್ಥಿತಿ')} value={status} onChange={e => setStatus(e.target.value)}>{item.allowed_transitions.map(s => <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>)}</SelectField>}<TextareaField label={text('Note for the audit log', 'ಕ್ರಿಯಾ ಟಿಪ್ಪಣಿ')} value={detail} onChange={e => setDetail(e.target.value)} rows={2} /><Button onClick={() => void save()} disabled={busy || !status}>{busy ? 'Saving…' : text('Save status', 'ಸ್ಥಿತಿ ಉಳಿಸಿ')}</Button></div></>}</div>{item && <CaseReportsPanel caseId={item.id} />}</div><div className="grid-span-4"><div className="card card--peach"><h3>{text('Audit history', 'ಕ್ರಿಯಾ ಇತಿಹಾಸ')}</h3>{audit.map((a, i) => <div key={`${i}-${a.created_at}`} style={{ marginTop: 14 }}><Badge>{a.action}</Badge><p style={{ fontSize: 12 }}>{a.actor} · {new Date(a.created_at).toLocaleString()}</p><p style={{ fontSize: 12 }}>{a.detail}</p></div>)}</div></div></div></WorkspaceShell>;
}
