import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, CircleAlert, FileCheck2, FileText, HeartHandshake, HeartPulse, Plus, Upload } from 'lucide-react';
import { WorkspaceShell, PageTop } from '../components/Shells';
import { useI18n } from '../i18n';
import { Badge, Button, Checkbox, EmptyStateCard, Field, Notice, SelectField, SectionHeading, TextareaField } from '../components/ui';
import { services, type CheckinRecord, type EligibleWorker, type RecoveryEvent } from '../integrations/api/services';

export { MotherReportsPage as ConnectedReportsPage } from './reports';

export function ConnectedRecoveryPage() {
  const { text } = useI18n();
  return (
    <WorkspaceShell>
      <PageTop
        backHref="/mother/home"
        eyebrow={text('Care continuity', 'ಆರೈಕೆ ಮುಂದುವರಿಕೆ')}
        title={text('Recovery timeline', 'ಚೇತರಿಕೆ ಸಮಯರೇಖೆ')}
        description={text('The clinical recovery timeline is maintained in your assigned health worker’s workspace.', 'ಚೇತರಿಕೆ ಸಮಯರೇಖೆಯನ್ನು ನಿಮ್ಮ ನಿಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರ ಕೆಲಸದ ಸ್ಥಳದಲ್ಲಿ ನಿರ್ವಹಿಸಲಾಗುತ್ತದೆ.')}
      />
      <EmptyStateCard
        icon={<HeartPulse size={23} />}
        title={text('Managed by your assigned health worker', 'ನಿಮ್ಮ ನಿಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರು ನಿರ್ವಹಿಸುತ್ತಾರೆ')}
        description={text('You can continue using Talk, My Reports, Feel Better, and Human Support here.', 'ನೀವು ಇಲ್ಲಿ Talk, ನನ್ನ ವರದಿಗಳು, Feel Better ಮತ್ತು ಮಾನವ ಬೆಂಬಲವನ್ನು ಬಳಸಬಹುದು.')}
        action={<a className="button button--secondary" href="/mother/home">{text('Return to Home', 'ಮುಖಪುಟಕ್ಕೆ ಮರಳಿ')} <ArrowUpRight size={16} /></a>}
      />
    </WorkspaceShell>
  );
}

export function ConnectedSupportPage() {
  const { text, language } = useI18n();
  const [role, setRole] = useState('nurse');
  const [details, setDetails] = useState('');
  const [consent, setConsent] = useState(false);
  const [createdCase, setCreatedCase] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [when, setWhen] = useState('');
  const [checkin, setCheckin] = useState<CheckinRecord | null>(null);
  const [assignedWorker, setAssignedWorker] = useState<EligibleWorker | null>(null);
  const [eligibleWorkers, setEligibleWorkers] = useState<EligibleWorker[]>([]);
  const [workerSearch, setWorkerSearch] = useState('');
  const [selectedWorkerId, setSelectedWorkerId] = useState('');
  const [workerMsg, setWorkerMsg] = useState('');
  const [dueCalls, setDueCalls] = useState<Array<{ id: string; scheduledFor: string; language: 'en' | 'kn'; status: string; channel: string; notes: string; isDue: boolean; isOverdue?: boolean }>>([]);
  const [planFrequency, setPlanFrequency] = useState<'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly'>('standard');
  const [planMsg, setPlanMsg] = useState('');

  useEffect(() => {
    void services.motherAssignedWorker().then(r => setAssignedWorker(r.assigned)).catch(() => {});
    void services.dueBrowserCalls().then(setDueCalls).catch(() => {});
  }, []);

  const createSixMonthPlan = async () => {
    setBusy(true); setError(''); setPlanMsg('');
    try {
      const res = await services.scheduleSixMonths(language, 10, planFrequency);
      setPlanMsg(text(`Scheduled ${res.scheduled.length} browser check-ins (${planFrequency}) across 6 months.`, `6 ತಿಂಗಳಿಗಾಗಿ (${planFrequency}) ${res.scheduled.length} ಬ್ರೌಸರ್ ಚೆಕ್-ಇನ್‌ಗಳನ್ನು ನಿಗದಿಪಡಿಸಲಾಗಿದೆ.`));
      setDueCalls(await services.dueBrowserCalls());
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to create 6-month plan.'); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    void services.eligibleWorkers(workerSearch).then(setEligibleWorkers).catch(() => {});
  }, [workerSearch]);

  const assignMyWorker = async () => {
    if (!selectedWorkerId || busy) return;
    setBusy(true); setError(''); setWorkerMsg('');
    try {
      await services.motherSelectWorker(selectedWorkerId);
      const res = await services.motherAssignedWorker();
      setAssignedWorker(res.assigned);
      setWorkerMsg(text('Care worker assigned to your care.', 'ಆರೈಕೆ ಕಾರ್ಯಕರ್ತರನ್ನು ನಿಯೋಜಿಸಲಾಗಿದೆ.'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to assign worker.'); }
    finally { setBusy(false); }
  };
  const request = async () => {
    if (!consent || busy) return;
    setBusy(true); setError('');
    try {
      // Reuses the EXISTING safety + handoff engine, not a second case-creation API.
      const session = await services.startVoice(language === 'kn' ? 'kn-IN' : 'en-IN');
      const result = await services.turn(session.session_id, `I want to speak to a ${role}. ${details.trim()}`);
      if (!result.case_id) throw new Error('The safety service did not confirm a case. No handoff was recorded.');
      setCreatedCase(result.case_id);
    } catch (e) { setError(e instanceof Error ? e.message : 'Human-support request failed.'); }
    finally { setBusy(false); }
  };
  const schedule = async () => {
    if (!when || busy) return;
    setBusy(true); setError('');
    try { const result = await services.scheduleCheckin(new Date(when).toISOString(), language); setCheckin(result); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to save check-in.'); }
    finally { setBusy(false); }
  };
  return <WorkspaceShell><PageTop backHref="/mother/home" eyebrow={text('Human support', 'ಮಾನವ ಬೆಂಬಲ')} title={text('You can ask for a person.', 'ನೀವು ಒಬ್ಬ ವ್ಯಕ್ತಿಯನ್ನು ಕೇಳಬಹುದು.')} description={text('Your request enters the care-team queue. A staff member must acknowledge it.', 'ನಿಮ್ಮ ವಿನಂತಿ ತಂಡದ ಪಟ್ಟಿಗೆ ಸೇರುತ್ತದೆ. ಸಿಬ್ಬಂದಿ ದೃಢೀಕರಿಸಬೇಕು.')} />
    <div className="workspace-grid"><div className="grid-span-7"><div className="card form-card">{createdCase ? <><h3>{text('Support request created', 'ಬೆಂಬಲ ವಿನಂತಿ ರಚಿಸಲಾಗಿದೆ')}</h3><Badge tone="rose">CREATED</Badge><p>{createdCase}</p><Notice tone="warning">{text('Saved to the care-team queue. Assignment or contact is not yet confirmed.', 'ವಿನಂತಿ ಉಳಿಸಲಾಗಿದೆ. ಸಿಬ್ಬಂದಿ ನಿಯೋಜನೆ ಅಥವಾ ಸಂಪರ್ಕ ಇನ್ನೂ ದೃಢಪಟ್ಟಿಲ್ಲ.')}</Notice></> : <div className="form-grid"><SelectField label={text('Who would you like to speak with?', 'ಯಾರೊಂದಿಗೆ ಮಾತನಾಡಲು ಬಯಸುತ್ತೀರಿ?')} value={role} onChange={e => setRole(e.target.value)}><option value="nurse">{text('Postpartum nurse', 'ಹೆರಿಗೆಯ ನಂತರದ ನರ್ಸ್')}</option><option value="counsellor">{text('Emotional-support professional', 'ಸಮಾಲೋಚಕರು')}</option><option value="person">{text('Care coordinator', 'ಆರೈಕೆ ಸಂಯೋಜಕ')}</option></SelectField><TextareaField label={text('Anything you want to share? (optional)', 'ನೀವು ಹಂಚಿಕೊಳ್ಳಲು ಬಯಸುತ್ತೀರಾ? (ಐಚ್ಛಿಕ)')} rows={3} value={details} onChange={e => setDetails(e.target.value)} /><Checkbox checked={consent} onChange={setConsent} label={text('I consent to requesting human support', 'ಮಾನವ ಬೆಂಬಲಕ್ಕಾಗಿ ವಿನಂತಿಸಲು ಒಪ್ಪುತ್ತೇನೆ')} /><Button disabled={!consent || busy} onClick={() => void request()} icon={<HeartHandshake size={16} />}>{busy ? 'Sending…' : text('Request human support', 'ಮಾನವ ಬೆಂಬಲ ಕೇಳಿ')}</Button></div>}{error && <Notice tone="danger">{error}</Notice>}</div>
      <div className="card" style={{ marginTop: 18 }}><SectionHeading title={text('Browser check-ins & 6-month plan', 'ಬ್ರೌಸರ್ ಚೆಕ್-ಇನ್‌ಗಳು ಮತ್ತು 6-ತಿಂಗಳ ಯೋಜನೆ')} description={text('Automated PSTN calling is discontinued; all follow-ups run directly as browser voice sessions.', 'ಸ್ವಯಂಚಾಲಿತ PSTN ಕರೆ ನಿಲ್ಲಿಸಲಾಗಿದೆ; ಎಲ್ಲಾ ಫಾಲೋ-ಅಪ್‌ಗಳು ಬ್ರೌಸರ್ ಧ್ವನಿ ಸಂಭಾಷಣೆಗಳಾಗಿ ನಡೆಯುತ್ತವೆ.')} /><div className="form-grid"><Field label={text('Preferred date and time', 'ದಿನಾಂಕ ಮತ್ತು ಸಮಯ')} type="datetime-local" value={when} onChange={e => setWhen(e.target.value)} /><SelectField label={text('6-month plan frequency', '6-ತಿಂಗಳ ಯೋಜನೆಯ ಆವರ್ತನ')} value={planFrequency} onChange={e => setPlanFrequency(e.target.value as 'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly')}><option value="standard">{text('Standard (Day 7, 14, 30, 60, 90, 120, 150, 180)', 'ಪ್ರಮಾಣಿತ (ದಿನ 7, 14, 30, 60, 90, 120, 150, 180)')}</option><option value="daily">{text('Daily (every day)', 'ಪ್ರತಿದಿನ (ದೈನಂದಿನ)')}</option><option value="every_2_days">{text('Every 2 days', 'ಪ್ರತಿ 2 ದಿನಗಳಿಗೊಮ್ಮೆ')}</option><option value="every_3_days">{text('Every 3 days', 'ಪ್ರತಿ 3 ದಿನಗಳಿಗೊಮ್ಮೆ')}</option><option value="weekly">{text('Weekly (every 7 days)', 'ವಾರಕ್ಕೊಮ್ಮೆ (ಪ್ರತಿ 7 ದಿನಗಳು)')}</option><option value="biweekly">{text('Biweekly (every 14 days)', 'ಎರಡು ವಾರಕ್ಕೊಮ್ಮೆ (ಪ್ರತಿ 14 ದಿನಗಳು)')}</option><option value="monthly">{text('Monthly (every 30 days)', 'ತಿಂಗಳಿಗೊಮ್ಮೆ (ಪ್ರತಿ 30 ದಿನಗಳು)')}</option></SelectField><div className="worker-action-row"><Button variant="secondary" disabled={!when || busy} onClick={() => void schedule()}>{text('Save reminder', 'ಸಮಯ ಉಳಿಸಿ')}</Button><Button variant="ghost" disabled={busy} onClick={() => void createSixMonthPlan()}>{text('Generate 6-month browser plan', '6-ತಿಂಗಳ ಯೋಜನೆ ರಚಿಸಿ')}</Button></div>{checkin && <Notice tone="success">{text('Browser check-in scheduled:', 'ಬ್ರೌಸರ್ ಚೆಕ್-ಇನ್ ನಿಗದಿಪಡಿಸಲಾಗಿದೆ:')} {new Date(checkin.scheduledFor).toLocaleString()}</Notice>}{planMsg && <Notice tone="success">{planMsg}</Notice>}{dueCalls.map(dc => <div className="card" key={dc.id} style={{ padding: 14 }}><div className="card-header"><strong>{new Date(dc.scheduledFor).toLocaleString()}</strong><Badge tone={dc.isOverdue ? 'danger' : dc.isDue ? 'rose' : 'neutral'}>{dc.isOverdue ? text('Overdue', 'ಬಾಕಿ') : dc.isDue ? text('Due now', 'ಈಗ ಸಮಯ') : dc.channel.replaceAll('_', ' ')}</Badge></div><p className="muted" style={{ fontSize: 12, margin: '4px 0 8px' }}>{dc.notes}</p><div className="worker-action-row"><a className="button button--secondary" href="/mother/talk">{text('Start browser voice call', 'ಬ್ರೌಸರ್ ಧ್ವನಿ ಕರೆ ಆರಂಭಿಸಿ')}</a></div></div>)}</div></div>
      <div className="card" style={{ marginTop: 18 }}>
        <SectionHeading title={text('ASHA / Care Worker Assignment', 'ASHA / ಆರೈಕೆ ಕಾರ್ಯಕರ್ತರ ನಿಯೋಜನೆ')} description={text('Search eligible active workers serving your locality.', 'ನಿಮ್ಮ ಪ್ರದೇಶದ ಸಕ್ರಿಯ ಕಾರ್ಯಕರ್ತರನ್ನು ಹುಡುಕಿ.')} />
        {assignedWorker && (
          <div style={{ marginBottom: 14 }}>
            <Badge tone="rose">{text('Assigned', 'ನಿಯೋಜಿತ')}: {assignedWorker.name}</Badge>
            <p className="muted" style={{ fontSize: 13, margin: '6px 0 8px' }}>
              {assignedWorker.role.replaceAll('_', ' ')} · {assignedWorker.locality || text('Locality not set', 'ಪ್ರದೇಶ ನೀಡಿಲ್ಲ')} · {assignedWorker.availability_status}
              {assignedWorker.work_phone ? ` · ${assignedWorker.work_phone}` : ''}
            </p>
            {assignedWorker.work_phone && (
              <a className="button button--secondary" href={`tel:${assignedWorker.work_phone.replace(/[^\d+]/g, '')}`}>
                {text('Call assigned worker', 'ನಿಯೋಜಿತ ಕಾರ್ಯಕರ್ತರಿಗೆ ಕರೆ ಮಾಡಿ')} ({assignedWorker.work_phone})
              </a>
            )}
          </div>
        )}
        <div className="form-grid">
          <Field label={text('Search workers by name or locality', 'ಹೆಸರು ಅಥವಾ ಪ್ರದೇಶದಿಂದ ಹುಡುಕಿ')} value={workerSearch} onChange={e => setWorkerSearch(e.target.value)} placeholder={text('Search locality or name…', 'ಪ್ರದೇಶ ಅಥವಾ ಹೆಸರು…')} />
          <SelectField label={text('Eligible active workers', 'ಅರ್ಹ ಸಕ್ರಿಯ ಕಾರ್ಯಕರ್ತರು')} value={selectedWorkerId} onChange={e => setSelectedWorkerId(e.target.value)}>
            <option value="">{text('Choose a worker', 'ಕಾರ್ಯಕರ್ತರನ್ನು ಆರಿಸಿ')}</option>
            {eligibleWorkers.map(w => (
              <option key={w.id} value={w.id}>
                {w.name} ({w.role.replaceAll('_', ' ')}) · {w.locality || 'General'} · {w.availability_status}{w.work_phone ? ` · ${w.work_phone}` : ''}
              </option>
            ))}
          </SelectField>
          <Button variant="secondary" disabled={!selectedWorkerId || busy} onClick={() => void assignMyWorker()}>{text('Confirm assignment', 'ನಿಯೋಜನೆ ದೃಢೀಕರಿಸಿ')}</Button>
          {workerMsg && <Notice tone="success">{workerMsg}</Notice>}
        </div>
      </div>
    </div><div className="grid-span-5"><div className="card card--peach"><div className="card-header"><div><h3>{text('Need urgent help?', 'ತುರ್ತು ಸಹಾಯ ಬೇಕೇ?')}</h3><p>{text('MaaSaathi cannot call emergency responders.', 'ಮಾಸಾಥಿ ತುರ್ತು ಸೇವೆಗೆ ಕರೆ ಮಾಡಲು ಸಾಧ್ಯವಿಲ್ಲ.')}</p></div><CircleAlert size={22} color="var(--danger)" /></div><p>{text('For immediate danger, contact your local emergency services now.', 'ತಕ್ಷಣದ ಅಪಾಯವಿದ್ದರೆ ಈಗಲೇ ಸ್ಥಳೀಯ ತುರ್ತು ಸೇವೆಗೆ ಕರೆಮಾಡಿ.')}</p><a className="button button--danger" href="tel:112">{text('Emergency help (India 112)', 'ತುರ್ತು ಸಹಾಯ (ಭಾರತ 112)')}</a></div></div></div>
  </WorkspaceShell>;
}
