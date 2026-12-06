import { useEffect, useRef, useState } from 'react';
import { Activity, ArrowUpRight, Baby, CircleAlert, ExternalLink, FileCheck2, FileText, HeartHandshake, HeartPulse, Leaf, Mic, MicOff, PhoneCall, Play, Plus, RefreshCw, ShieldAlert, ShieldCheck, Sparkles, Upload, UserRound, Volume2, Wind } from 'lucide-react';
import { WorkspaceShell, PageTop, useNavigate } from '../components/Shells';
import { useI18n } from '../i18n';
import { ActionCard, Badge, Button, Checkbox, EmptyStateCard, Field, Notice, SectionHeading, SelectField, TextareaField } from '../components/ui';
import { CallOrb } from '../components/CallOrb';
import { ActivityCard } from '../components/ActivityCard';
import { ServiceError, services } from '../integrations/api/services';

export function MotherHomePage() {
  const { t, text } = useI18n();
  const navigate = useNavigate();
  const [checkingProfile, setCheckingProfile] = useState(true);
  const [profileError, setProfileError] = useState('');
  useEffect(() => {
    let active = true;
    services.profile().then(profile => {
      if (!active) return;
      if (!profile.name.trim() || profile.age === null) {
        navigate('/mother/register');
        return;
      }
      setCheckingProfile(false);
    }).catch(error => {
      if (!active) return;
      if (error instanceof ServiceError && error.status === 404) {
        navigate('/mother/register');
      } else if (error instanceof ServiceError && error.status === 401) {
        navigate('/sign-in');
      } else {
        setProfileError(error instanceof Error ? error.message : 'Could not verify your mother profile.');
        setCheckingProfile(false);
      }
    });
    return () => { active = false; };
  }, []);
  if (checkingProfile) return <WorkspaceShell><p>{text('Checking your profile…', 'ನಿಮ್ಮ ಪ್ರೊಫೈಲ್ ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…')}</p></WorkspaceShell>;
  if (profileError) return <WorkspaceShell><Notice tone="danger">{profileError}</Notice></WorkspaceShell>;
  return <WorkspaceShell><PageTop eyebrow={text('Your care space', 'ನಿಮ್ಮ ಆರೈಕೆ ಸ್ಥಳ')} title={text('A little room for you.', 'ನಿಮಗಾಗಿ ಸ್ವಲ್ಪ ಸ್ಥಳ.')} description={text('Choose one gentle next step. Nothing here assumes how you feel today.', 'ಒಂದು ಮೃದುವಾದ ಮುಂದಿನ ಹೆಜ್ಜೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ. ಇಂದು ನಿಮಗೆ ಹೇಗಿದೆ ಎಂದು ಇಲ್ಲಿ ಊಹಿಸಲಾಗುವುದಿಲ್ಲ.')} /><div className="workspace-grid"><div className="grid-span-8"><div className="card card--wash home-talk"><div className="home-talk__orb"><span className="care-symbol" aria-hidden="true"><span /></span></div><div className="home-talk__content"><Badge tone="rose">{text('Talk anytime', 'ಯಾವಾಗ ಬೇಕಾದರೂ ಮಾತನಾಡಿ')}</Badge><h2>{text('Talk to MaaSaathi', 'MaaSaathi ಜೊತೆ ಮಾತನಾಡಿ')}</h2><p>{text('Speak or type in English or Kannada, with optional audio replies.', 'ಇಂಗ್ಲಿಷ್ ಅಥವಾ ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ. ಧ್ವನಿ ಉತ್ತರಗಳೂ ಲಭ್ಯ.')}</p><a className="button button--primary" href="/mother/talk">{text('Open Talk', 'Talk ತೆರೆಯಿರಿ')} <ArrowUpRight size={16} /></a></div></div></div><div className="grid-span-4"><div className="card card--peach"><div className="card-header"><div><h3>{text('Your story', 'ನಿಮ್ಮ ಕಥೆ')}</h3><p>{text('Reports are optional.', 'ವರದಿಗಳು ಐಚ್ಛಿಕ.')}</p></div><FileText size={21} color="var(--berry)" /></div><a className="button button--secondary" href="/mother/reports">{text('View reports', 'ವರದಿಗಳನ್ನು ನೋಡಿ')} <ArrowUpRight size={16} /></a></div></div><div className="grid-span-12"><div className="home-actions"><ActionCard href="/mother/reports" tone="wash" icon={<FileText size={21} />} title={text('My Reports', 'ನನ್ನ ವರದಿಗಳು')} description={text('Add one only if useful.', 'ಉಪಯುಕ್ತವೆನಿಸಿದರೆ ಮಾತ್ರ ಸೇರಿಸಿ.')} /><ActionCard href="/mother/feel-better" tone="peach" icon={<Leaf size={21} />} title={t('feelBetter')} description={text('Optional, gentle activities.', 'ಐಚ್ಛಿಕ, ಮೃದುವಾದ ಚಟುವಟಿಕೆಗಳು.')} /><ActionCard href="/mother/support" tone="white" icon={<HeartHandshake size={21} />} title={text('Human Support', 'ಮಾನವ ಬೆಂಬಲ')} description={text('Ask for a review path.', 'ಪರಿಶೀಲನಾ ದಾರಿ ಕೇಳಿ.')} /><ActionCard href="/mother/family-support" tone="white" icon={<Sparkles size={21} />} title={text('Family Support', 'ಕುಟುಂಬದ ಬೆಂಬಲ')} description={text('Optional sharing with husband.', 'ಪತಿಯೊಂದಿಗೆ ಐಚ್ಛಿಕ ಹಂಚಿಕೆ.')} /></div></div><div className="grid-span-12"><div className="schedule-card"><div><span className="schedule-card__label">{text('Next agreed check-in', 'ಮುಂದಿನ ಒಪ್ಪಿದ check-in')}</span><strong>{text('Check-ins saved in Support', 'ಸಮಯವನ್ನು ಬೆಂಬಲ ಪುಟದಲ್ಲಿ ಉಳಿಸಿ')}</strong></div><a className="button button--ghost" href="/mother/support">{text('Choose a time', 'ಸಮಯ ಆಯ್ಕೆಮಾಡಿ')} <ArrowUpRight size={16} /></a></div></div></div></WorkspaceShell>;
}

export { ConnectedReportsPage as ReportsPage, ConnectedRecoveryPage as RecoveryPage, ConnectedSupportPage as SupportPage } from './connected-mother';

export { ConnectedTalkPage as TalkPage } from './voice';

export function FeelBetterPage() {
  const { text } = useI18n();
  const [category, setCategory] = useState('');
  const [langFilter, setLangFilter] = useState('');
  const [showThumbnails, setShowThumbnails] = useState(false);
  const [videos, setVideos] = useState<Array<{
    id: string; video_id: string; url: string; thumbnail_url: string; title: string; publisher: string;
    duration: string; language: string; category: string; description: string; recovery_suitability: string;
    restrictions: string; safety_guidance: string; suitability_note: string; clearance_required: boolean;
    source_verified_at: string; clinical_review_status: string;
  }>>([]);
  const [recoveryCtx, setRecoveryCtx] = useState<{ medical_clearance_required: boolean; has_csection_record: boolean; active_symptom_caution: boolean } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    void services.wellnessVideos(category, langFilter)
      .then(res => { setVideos(res.videos); setRecoveryCtx(res.recovery_context); setError(''); })
      .catch((e: Error) => setError(e.message));
  }, [category, langFilter]);

  return (
    <WorkspaceShell>
      <PageTop
        backHref="/mother/home"
        eyebrow={text('Optional care', 'ಐಚ್ಛಿಕ ಆರೈಕೆ')}
        title={text('Feel a little better.', 'ಸ್ವಲ್ಪ ಆರಾಮವಾಗಿರಿ.')}
        description={text('Gentle activities and verified wellness videos can sit alongside care. They are optional and never a substitute for professional medical or mental health treatment.', 'ಮೃದುವಾದ ಚಟುವಟಿಕೆಗಳು ಮತ್ತು ಪರಿಶೀಲಿತ ವೀಡಿಯೊಗಳು ಆರೈಕೆಯ ಜೊತೆಗೆ ಇರಬಹುದು. ಅವು ವೃತ್ತಿಪರ ಚಿಕಿತ್ಸೆಗೆ ಬದಲಾವಣೆ ಅಲ್ಲ.')}
      />
      <div className="card card--wash" style={{ marginBottom: 18 }}>
        <Notice>
          {text('General relaxation and wellness activities do not treat postpartum depression. Never exercise through pain, bleeding, or dizziness.', 'ಸಾಮಾನ್ಯ ವಿಶ್ರಾಂತಿ ಚಟುವಟಿಕೆಗಳು ಪ್ರಸವೋತ್ತರ ಖಿನ್ನತೆಗೆ ಚಿಕಿತ್ಸೆಯಲ್ಲ. ನೋವು, ರಕ್ತಸ್ರಾವ ಅಥವಾ ತಲೆಸುತ್ತಿದ್ದರೆ ವ್ಯಾಯಾಮ ಮಾಡಬೇಡಿ.')}
        </Notice>
        {recoveryCtx?.medical_clearance_required && (
          <div style={{ marginTop: 10 }}>
            <Notice tone="warning" icon={<ShieldAlert size={16} />}>
              {text('Medical clearance is recommended before physical recovery or pelvic floor exercises (especially in early postpartum, after C-section, or when recovery records are incomplete).', 'ದೈಹಿಕ ವ್ಯಾಯಾಮದ ಮೊದಲು ವೈದ್ಯರ ಸಲಹೆ ಪಡೆಯಿರಿ (ವಿಶೇಷವಾಗಿ ಸಿ-ಸೆಕ್ಷನ್ ನಂತರ ಅಥವಾ ಆರಂಭಿಕ ವಾರಗಳಲ್ಲಿ).')}
            </Notice>
          </div>
        )}
      </div>

      <div className="activity-grid" style={{ marginBottom: 22 }}>
        <ActivityCard kind="rest" title={text('A moment to rest', 'ಸ್ವಲ್ಪ ವಿಶ್ರಾಂತಿ')} description={text('A short, quiet pause.', 'ಚಿಕ್ಕ, ಶಾಂತ ವಿರಾಮ.')} />
        <ActivityCard kind="breath" title={text('Gentle breaths', 'ಮೃದುವಾದ ಉಸಿರು')} description={text('A calm breathing activity.', 'ಶಾಂತ ಉಸಿರಾಟ ಚಟುವಟಿಕೆ.')} />
        <ActivityCard kind="care" title={text('Small self-care', 'ಚಿಕ್ಕ self-care')} description={text('A soft check-in with yourself.', 'ನಿಮ್ಮೊಂದಿಗೆ ಮೃದುವಾದ check-in.')} />
      </div>

      <div className="card">
        <div className="card-header" style={{ flexWrap: 'wrap', gap: 12 }}>
          <div>
            <h3>{text('Curated Postpartum Wellness Videos', 'ಪರಿಶೀಲಿತ ಪ್ರಸವೋತ್ತರ ಆರೈಕೆ ವೀಡಿಯೊಗಳು')}</h3>
            <p className="muted" style={{ fontSize: 13 }}>
              {text('External YouTube links open only when you click. No patient data is sent to YouTube.', 'ನೀವು ಕ್ಲಿಕ್ ಮಾಡಿದಾಗ ಮಾತ್ರ YouTube ತೆರೆಯುತ್ತದೆ. ಯಾವುದೇ ಆರೋಗ್ಯ ಮಾಹಿತಿ ಕಳುಹಿಸಲಾಗುವುದಿಲ್ಲ.')}
            </p>
          </div>
          <button type="button" className="button button--ghost" onClick={() => setShowThumbnails(v => !v)}>
            {showThumbnails ? text('Hide external thumbnails', 'ಚಿತ್ರಗಳನ್ನು ಮರೆಮಾಡಿ') : text('Load YouTube thumbnails (external)', 'YouTube ಚಿತ್ರಗಳನ್ನು ತೋರಿಸಿ')}
          </button>
        </div>

        <div className="form-grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', marginTop: 12 }}>
          <SelectField label={text('Category', 'ವಿಭಾಗ')} value={category} onChange={e => setCategory(e.target.value)}>
            <option value="">{text('All categories', 'ಎಲ್ಲಾ ವಿಭಾಗಗಳು')}</option>
            <option value="postpartum_recovery">{text('Gentle postpartum recovery', 'ಮೃದುವಾದ ಚೇತರಿಕೆ ವ್ಯಾಯಾಮ')}</option>
            <option value="guided_meditation">{text('Guided meditation', 'ಧ್ಯಾನ')}</option>
            <option value="breathing_relaxation">{text('Breathing & relaxation', 'ಉಸಿರಾಟ ಮತ್ತು ವಿಶ್ರಾಂತಿ')}</option>
            <option value="stress_anxiety">{text('Stress & anxiety management', 'ಒತ್ತಡ ಮತ್ತು ಆತಂಕ ನಿರ್ವಹಣೆ')}</option>
            <option value="postpartum_yoga">{text('Postpartum yoga', 'ಪ್ರಸವೋತ್ತರ ಯೋಗ')}</option>
            <option value="sleep_relaxation">{text('Sleep & emotional relaxation', 'ನಿದ್ರೆ ಮತ್ತು ವಿಶ್ರಾಂತಿ')}</option>
            <option value="pelvic_floor">{text('Pelvic floor recovery', 'ಪೆಲ್ವಿಕ್ ಫ್ಲೋರ್ ಚೇತರಿಕೆ')}</option>
          </SelectField>
          <SelectField label={text('Language', 'ಭಾಷೆ')} value={langFilter} onChange={e => setLangFilter(e.target.value)}>
            <option value="">{text('All languages', 'ಎಲ್ಲಾ ಭಾಷೆಗಳು')}</option>
            <option value="en">English</option>
            <option value="kn">ಕನ್ನಡ (Kannada)</option>
          </SelectField>
        </div>

        {error && <Notice tone="danger">{error}</Notice>}

        <div className="workspace-grid" style={{ marginTop: 16 }}>
          {videos.map(v => (
            <article className="card grid-span-6" key={v.id} style={{ display: 'grid', gap: 10, alignContent: 'start' }}>
              {showThumbnails && (
                <img
                  src={v.thumbnail_url}
                  alt={v.title}
                  loading="lazy"
                  style={{ width: '100%', borderRadius: 12, aspectRatio: '16 / 9', objectFit: 'cover' }}
                />
              )}
              <div className="status-row" style={{ flexWrap: 'wrap' }}>
                <Badge tone="rose">{v.category.replaceAll('_', ' ')}</Badge>
                <Badge>{v.language === 'kn' ? 'ಕನ್ನಡ' : 'English'}</Badge>
                <Badge>{v.duration}</Badge>
              </div>
              <h4 style={{ margin: 0 }}>{v.title}</h4>
              <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                {v.publisher} · {text('Source verified', 'ಮೂಲ ಪರಿಶೀಲಿಸಲಾಗಿದೆ')}: {v.source_verified_at} · {v.clinical_review_status.replaceAll('_', ' ')}
              </p>
              <p style={{ fontSize: 13, margin: 0 }}>{v.description}</p>
              <p style={{ fontSize: 12, margin: 0, color: 'var(--berry-dark)' }}><strong>{text('Suitability:', 'ಸೂಕ್ತತೆ:')}</strong> {v.suitability_note}</p>
              <p className="muted" style={{ fontSize: 12, margin: 0 }}>{v.safety_guidance}</p>
              <div>
                <a className="button button--secondary" href={v.url} target="_blank" rel="noopener noreferrer">
                  {text('Watch on YouTube', 'YouTube ನಲ್ಲಿ ನೋಡಿ')} <ExternalLink size={14} />
                </a>
              </div>
            </article>
          ))}
        </div>
      </div>
    </WorkspaceShell>
  );
}

