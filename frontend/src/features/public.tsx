import { useEffect, useState } from 'react';
import { Baby, BookOpen, BriefcaseBusiness, Check, HeartHandshake, HeartPulse, Languages, LifeBuoy, LockKeyhole, MessageCircleHeart, Sparkles, Upload, UserRound, UsersRound } from 'lucide-react';
import { PublicShell, PageTop, useNavigate } from '../components/Shells';
import { Eyebrow } from '../components/Brand';
import { MotherHero } from '../components/MotherHero';
import { CareJourney } from '../components/CareJourney';
import { Reveal } from '../components/Reveal';
import { Button, Checkbox, EmptyStateCard, FeatureCard, Field, LinkButton, Notice, PrivacyStrip, SectionHeading, SelectField, TextareaField } from '../components/ui';
import { useI18n } from '../i18n';
import { ServiceError, services } from '../integrations/api/services';
import { useAuth } from '../components/AuthContext';
import { publicStaffLinksVisible } from '../lib/access';

export function LandingPage() {
  const { t, text, language } = useI18n();
  const { user, loading } = useAuth();
  const showStaffLinks = publicStaffLinksVisible(user, loading);
  return <PublicShell><main className="maasaathi-landing">
    <section className="hero"><span className="maasaathi-landing__watermark" aria-hidden="true">MAASAATHI</span><div className="container hero__grid"><Reveal className="hero__copy-reveal"><div className="hero__copy"><Eyebrow>{t('brandTag')}</Eyebrow><h1 className="display">{language === 'en' ? <>Care that stays after <span className="hero__script">childbirth.</span></> : text('Care that stays after childbirth.', 'ಹೆರಿಗೆಯ ನಂತರವೂ ಉಳಿಯುವ ಆರೈಕೆ.')}</h1><p>{text('A gentle voice, your recovery story, and human support when you need it.', 'ಮೃದುವಾದ ಧ್ವನಿ, ನಿಮ್ಮ ಚೇತರಿಕೆಯ ಕಥೆ ಮತ್ತು ಅಗತ್ಯವಿದ್ದಾಗ ಮಾನವ ಬೆಂಬಲ.')}</p><div className="hero__actions"><LinkButton href="/mother/register" variant="primary">{t('getSupport')}</LinkButton><LinkButton href="/how-it-works" variant="secondary">{t('seeHow')}</LinkButton></div></div></Reveal><MotherHero /></div></section><button className="intro-replay" type="button" onClick={() => window.dispatchEvent(new Event('maasaathi:replay-intro'))}>{t('replayIntro')}</button>
    <CareJourney />
    <section className="public-section public-section--tight"><div className="container"><SectionHeading title={text('Your story can start small.', 'ನಿಮ್ಮ ಕಥೆ ಚಿಕ್ಕದಾಗಿ ಆರಂಭವಾಗಬಹುದು.')} description={text('No big dashboard. Just the next useful step, held with care.', 'ದೊಡ್ಡ ಡ್ಯಾಶ್‌ಬೋರ್ಡ್ ಅಲ್ಲ. ಆರೈಕೆಯೊಂದಿಗೆ ಹಿಡಿದಿಡುವ ಮುಂದಿನ ಉಪಯುಕ್ತ ಹೆಜ್ಜೆ.')}/><Reveal><div className="feature-grid"><FeatureCard index="01" icon={<Upload size={21} />} title={text('Add your story', 'ನಿಮ್ಮ ಕಥೆ ಸೇರಿಸಿ')} description={text('Add an optional discharge report when it feels right.', 'ಸರಿಯೆನಿಸಿದಾಗ ಐಚ್ಛಿಕ ಡಿಸ್ಚಾರ್ಜ್ ವರದಿ ಸೇರಿಸಿ.')}/><FeatureCard index="02" icon={<MessageCircleHeart size={21} />} title={text('Talk freely', 'ಮುಕ್ತವಾಗಿ ಮಾತನಾಡಿ')} description={text('A calm English or Kannada voice companion, when connected.', 'ಸಂಪರ್ಕಗೊಂಡಾಗ ಶಾಂತ English ಅಥವಾ ಕನ್ನಡ ಧ್ವನಿ ಸಂಗಾತಿ.')}/><FeatureCard index="03" icon={<HeartHandshake size={21} />} title={text('Get the right help', 'ಸರಿಯಾದ ಬೆಂಬಲ ಪಡೆಯಿರಿ')} description={text('Pause for human review when AI support is not enough.', 'AI ಬೆಂಬಲ ಸಾಕಾಗದಾಗ ಮಾನವ ಪರಿಶೀಲನೆಗೆ ನಿಲ್ಲಿ.')}/></div></Reveal></div></section>
    <section className="public-section"><div className="container"><SectionHeading eyebrow={text('Find your space', 'ನಿಮ್ಮ ಸ್ಥಳವನ್ನು ಆರಿಸಿ')} title={text('One companion. Different ways in.', 'ಒಬ್ಬ ಸಂಗಾತಿ. ಒಳಬರುವ ಹಲವು ದಾರಿಗಳು.')}/><Reveal><div className="role-grid"><RoleCard href="/mother/register" icon={<UserRound size={23} />} title={t('forMothers')} description={text('A calm starting point for postpartum support.', 'ಹೆರಿಗೆಯ ನಂತರದ ಬೆಂಬಲಕ್ಕೆ ಶಾಂತ ಆರಂಭ.')} tone="lavender" />{showStaffLinks && <><RoleCard href="/worker" icon={<UsersRound size={23} />} title={t('forWorkers')} description={text('Help a mother enrol with clear consent.', 'ಸ್ಪಷ್ಟ ಸಮ್ಮತಿಯೊಂದಿಗೆ ತಾಯಿಗೆ ನೋಂದಣಿಯಲ್ಲಿ ಸಹಾಯ ಮಾಡಿ.')} tone="sage" /><RoleCard href="/care-team/apply" icon={<BriefcaseBusiness size={23} />} title={t('joinCare')} description={text('Apply to support referrals after review.', 'ಪರಿಶೀಲನೆಯ ನಂತರ ರೆಫರಲ್ ಬೆಂಬಲಿಸಲು ಅರ್ಜಿ ಹಾಕಿ.')} tone="peach" /></>}</div></Reveal></div></section>
    <section className="public-section" id="privacy"><div className="container"><PrivacyStrip /></div></section>
  </main></PublicShell>;
}

function RoleCard({ href, icon, title, description, tone = 'white' }: { href: string; icon: React.ReactNode; title: string; description: string; tone?: 'white' | 'rose' | 'peach' | 'lavender' | 'sage' }) {
  return <a className={`role-card role-card--${tone}`} href={href}><span className="role-card__icon">{icon}</span><h3>{title}</h3><span className="role-card__link">Explore this space <span>↗</span></span><span className="sr-only">{description}</span></a>;
}

export function HowItWorksPage() {
  const { text } = useI18n();
  return <PublicShell><main className="inner-public"><div className="container inner-public__grid"><div className="inner-public__copy"><Eyebrow>{text('A clear beginning', 'ಸ್ಪಷ್ಟ ಆರಂಭ')}</Eyebrow><h1 className="display">{text('Support that knows when to listen.', 'ಯಾವಾಗ ಕೇಳಬೇಕು ಎಂದು ತಿಳಿದಿರುವ ಬೆಂಬಲ.')}</h1><p>{text('MaaSaathi keeps postpartum support simple: a story when you choose, a conversation when connected, and a human path when needed.', 'MaaSaathi ಸರಳವಾಗಿರುತ್ತದೆ: ನೀವು ಬಯಸಿದಾಗ ಕಥೆ, ಸಂಪರ್ಕಗೊಂಡಾಗ ಸಂಭಾಷಣೆ, ಅಗತ್ಯವಿದ್ದಾಗ ಮಾನವ ಸಹಾಯ.')}</p><div className="story-stack"><div className="story-row"><span className="story-row__number">01</span><div><h3>{text('Start with what is comfortable', 'ಆರಾಮವಾಗಿರುವುದರಿಂದ ಆರಂಭಿಸಿ')}</h3><p>{text('Register with only the details needed to shape a safe first step.', 'ಸುರಕ್ಷಿತ ಮೊದಲ ಹೆಜ್ಜೆಗೆ ಬೇಕಾದ ವಿವರಗಳಿಂದ ಮಾತ್ರ ನೋಂದಾಯಿಸಿ.')}</p></div></div><div className="story-row"><span className="story-row__number">02</span><div><h3>{text('Keep your story yours', 'ನಿಮ್ಮ ಕಥೆ ನಿಮ್ಮದೇ')}</h3><p>{text('Reports are optional. Sharing choices are separate and visible.', 'ವರದಿಗಳು ಐಚ್ಛಿಕ. ಹಂಚಿಕೆಯ ಆಯ್ಕೆಗಳು ಪ್ರತ್ಯೇಕವಾಗಿ ಕಾಣುತ್ತವೆ.')}</p></div></div><div className="story-row"><span className="story-row__number">03</span><div><h3>{text('Move to human support', 'ಮಾನವ ಬೆಂಬಲದತ್ತ ಸಾಗಿರಿ')}</h3><p>{text('When the connected AI cannot help enough, a review path can begin.', 'ಸಂಪರ್ಕಗೊಂಡ AI ಸಾಕಷ್ಟು ಸಹಾಯ ಮಾಡದಾಗ ಪರಿಶೀಲನಾ ದಾರಿ ಆರಂಭವಾಗಬಹುದು.')}</p></div></div></div><LinkButton href="/mother/register" variant="primary">{text('Begin gently', 'ಮೃದುವಾಗಿ ಆರಂಭಿಸಿ')}</LinkButton></div><aside className="side-note"><Sparkles size={22} color="var(--berry)" /><h2>{text('Built around trust.', 'ನಂಬಿಕೆಯನ್ನು ಸುತ್ತುವರಿದು ನಿರ್ಮಿಸಲಾಗಿದೆ.')}</h2><p>{text('MaaSaathi is not a diagnosis service, emergency line, or replacement for professional care.', 'MaaSaathi ರೋಗನಿರ್ಣಯ ಸೇವೆ, ತುರ್ತು ಲೈನ್ ಅಥವಾ ವೃತ್ತಿಪರ ಆರೈಕೆಯ ಬದಲಾವಣೆ ಅಲ್ಲ.')}</p></aside></div></main></PublicShell>;
}

export function RegisterPage() {
  const { t, text, language } = useI18n();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [checkingProfile, setCheckingProfile] = useState(true);
  const [name, setName] = useState(user?.name ?? '');
  const [age, setAge] = useState('');
  const [preferredLanguage, setPreferredLanguage] = useState(language);
  const [deliveryDate, setDeliveryDate] = useState('');
  const [contactMethod, setContactMethod] = useState('');
  const [phone, setPhone] = useState('');
  const [altPhone, setAltPhone] = useState('');
  const [contactOwnership, setContactOwnership] = useState('personal');
  const [preferredContactTime, setPreferredContactTime] = useState('morning');
  const [locality, setLocality] = useState('');
  const [followupConsent, setFollowupConsent] = useState(false);
  const [safeToTalk, setSafeToTalk] = useState(false);
  const [aiConsent, setAiConsent] = useState(false);
  const [storeReports, setStoreReports] = useState(false);
  const [professionalConsent, setProfessionalConsent] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let active = true;
    services.profile().then(profile => {
      if (!active) return;
      if (profile.name.trim() && profile.age !== null) {
        navigate('/mother/home');
        return;
      }
      setName(profile.name || user?.name || '');
      setAge(profile.age === null ? '' : String(profile.age));
      setPreferredLanguage(profile.preferredLanguage);
      setDeliveryDate(profile.deliveryDate ?? '');
      setContactMethod(({ personal_phone: 'personal', shared_phone: 'shared', contact_person: 'person', none: 'none' } as Record<string, string>)[profile.contactMethod] ?? '');
      setPhone(profile.phone ?? '');
      setAltPhone(profile.altPhone ?? '');
      setContactOwnership(profile.contactOwnership ?? 'personal');
      setPreferredContactTime(profile.preferredContactTime ?? 'morning');
      setLocality(profile.locality ?? '');
      setFollowupConsent(Boolean(profile.consent.followupContact));
      setAiConsent(profile.consent.aiContact);
      setStoreReports(profile.consent.storeReports);
      setProfessionalConsent(profile.consent.professionalSharing);
      setCheckingProfile(false);
    }).catch((e) => {
      if (!active) return;
      setName(current => current || user?.name || '');
      if (!(e instanceof ServiceError && e.status === 404)) {
        setError(e instanceof Error ? e.message : 'Could not check your existing profile.');
      }
      setCheckingProfile(false);
    });
    return () => { active = false; };
  }, []);
  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const ageValue = Number(age);
    if (!name.trim() || !Number.isInteger(ageValue) || ageValue < 10 || ageValue > 120) {
      setError(text('Enter your name and a valid age from 10 to 120.', 'ಹೆಸರು ಮತ್ತು 10ರಿಂದ 120ರೊಳಗಿನ ಸರಿಯಾದ ವಯಸ್ಸನ್ನು ನಮೂದಿಸಿ.'));
      return;
    }
    if (!preferredLanguage || !deliveryDate || !contactMethod) { setError(text('Choose a language, delivery date and contact option to continue.', 'ಮುಂದುವರಿಸಲು ಭಾಷೆ, ಹೆರಿಗೆಯ ದಿನಾಂಕ ಮತ್ತು ಸಂಪರ್ಕ ಆಯ್ಕೆಯನ್ನು ಆರಿಸಿ.')); return; }
    setError(''); setSaving(true);
    try {
      await services.saveProfile({ name: name.trim(), age: ageValue, preferred_language: preferredLanguage, delivery_date: deliveryDate,
        contact_method: ({ personal: 'personal_phone', shared: 'shared_phone', person: 'contact_person', none: 'none' } as Record<string, string>)[contactMethod],
        phone: phone.trim(), alt_phone: altPhone.trim(), contact_ownership: contactOwnership, preferred_contact_time: preferredContactTime,
        locality: locality.trim(), followup_consent: followupConsent,
        ai_consent: aiConsent, report_consent: storeReports, professional_consent: professionalConsent, not_safe_to_talk_now: safeToTalk });
      navigate('/mother/home');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save your profile.'); }
    finally { setSaving(false); }
  };
  if (checkingProfile) {
    return <PublicShell><main className="inner-public"><div className="container">Checking your existing profile…</div></main></PublicShell>;
  }
  return <PublicShell><main className="inner-public"><div className="container"><div className="inner-public__grid">
    <div className="inner-public__copy"><PageTop eyebrow={text('Mother space', 'ತಾಯಿಯ ಸ್ಥಳ')} title={text('Begin with what feels safe.', 'ಸುರಕ್ಷಿತವೆನಿಸುವುದರಿಂದ ಆರಂಭಿಸಿ.')} description={text('A short first step. Reports can wait, and sharing choices stay separate.', 'ಚಿಕ್ಕ ಮೊದಲ ಹೆಜ್ಜೆ. ವರದಿಗಳು ಕಾಯಬಹುದು, ಹಂಚಿಕೆಯ ಆಯ್ಕೆಗಳು ಪ್ರತ್ಯೇಕವಾಗಿರುತ್ತವೆ.')} /><div className="card card--wash"><Notice>{text('Each consent choice is separate and can be changed later.', 'ಪ್ರತಿ ಅನುಮತಿಯನ್ನು ನಂತರ ಬದಲಿಸಬಹುದು.')}</Notice><p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>{text('MaaSaathi is a support tool, not a medical or emergency service. No telephone contact is made.', 'ಮಾಸಾಥಿ ಬೆಂಬಲ ಸಾಧನವಾಗಿದೆ; ಇದು ವೈದ್ಯಕೀಯ ಅಥವಾ ತುರ್ತು ಸೇವೆಯಲ್ಲ. ದೂರವಾಣಿ ಕರೆ ಮಾಡುವುದಿಲ್ಲ.')}</p></div></div>
    <form className="card form-card" onSubmit={onSubmit} noValidate><div className="form-grid">
      <div className="form-section"><h2 className="form-section__title">{text('A little context', 'ಸ್ವಲ್ಪ ಹಿನ್ನೆಲೆ')}</h2>
        <Field label={text('Your name', 'ನಿಮ್ಮ ಹೆಸರು')} type="text" autoComplete="name" maxLength={120} value={name} onChange={e => setName(e.target.value)} hint={text('Used as your preferred reference in your profile.', 'ನಿಮ್ಮ ಪ್ರೊಫೈಲ್‌ನಲ್ಲಿ ಉಲ್ಲೇಖಕ್ಕೆ ಬಳಸಲಾಗುತ್ತದೆ.')} required />
        <Field label={text('Your age', 'ನಿಮ್ಮ ವಯಸ್ಸು')} type="number" min={10} max={120} step={1} value={age} onChange={e => setAge(e.target.value)} hint={text('Used to personalize mother features; it is not a diagnosis.', 'ತಾಯಂದಿರ ವೈಶಿಷ್ಟ್ಯಗಳನ್ನು ವೈಯಕ್ತೀಕರಿಸಲು ಮಾತ್ರ; ಇದು ರೋಗನಿರ್ಣಯವಲ್ಲ.')} required />
        <SelectField label={text('Preferred language', 'ಆದ್ಯತೆಯ ಭಾಷೆ')} value={preferredLanguage} onChange={(e) => setPreferredLanguage(e.target.value as 'en' | 'kn')}><option value="en">English</option><option value="kn">ಕನ್ನಡ</option></SelectField>
        <Field label={text('Delivery date', 'ಹೆರಿಗೆಯ ದಿನಾಂಕ')} type="date" value={deliveryDate} onChange={(e) => setDeliveryDate(e.target.value)} required />
      </div>
      <div className="form-section"><h2 className="form-section__title">{text('Safe contact', 'ಸುರಕ್ಷಿತ ಸಂಪರ್ಕ')}</h2><SelectField label={text('How should we reach you?', 'ನಿಮ್ಮನ್ನು ಹೇಗೆ ಸಂಪರ್ಕಿಸಬೇಕು?')} value={contactMethod} onChange={(e) => setContactMethod(e.target.value)}><option value="">{text('Choose one', 'ಒಂದನ್ನು ಆಯ್ಕೆಮಾಡಿ')}</option><option value="personal">{text('My phone', 'ನನ್ನ ಫೋನ್')}</option><option value="shared">{text('A shared phone', 'ಹಂಚಿಕೆಯ ಫೋನ್')}</option><option value="person">{text('A trusted contact person', 'ವಿಶ್ವಾಸಾರ್ಹ ಸಂಪರ್ಕ ವ್ಯಕ್ತಿ')}</option><option value="none">{text('No phone for now', 'ಈಗ ಫೋನ್ ಇಲ್ಲ')}</option></SelectField><Field label={text('Personal mobile number (Indian 10-digit)', 'ಮೊಬೈಲ್ ಸಂಖ್ಯೆ (10 ಅಂಕೆ)')} type="tel" value={phone} onChange={e => setPhone(e.target.value)} placeholder="+91 98765 43210" hint={text('User-provided only (no SMS OTP required).', 'ಬಳಕೆದಾರರು ನೀಡಿದ ಸಂಖ್ಯೆ (OTP ಅಗತ್ಯವಿಲ್ಲ).')} /><Field label={text('Optional alternative contact number', 'ಪರ್ಯಾಯ ಸಂಪರ್ಕ ಸಂಖ್ಯೆ (ಐಚ್ಛಿಕ)')} type="tel" value={altPhone} onChange={e => setAltPhone(e.target.value)} placeholder="+91 98765 00000" /><SelectField label={text('Contact ownership', 'ಸಂಪರ್ಕ ಮಾಲೀಕತ್ವ')} value={contactOwnership} onChange={e => setContactOwnership(e.target.value)}><option value="personal">{text('Personal phone', 'ಸ್ವಂತ ಫೋನ್')}</option><option value="shared_family">{text('Shared family phone', 'ಕುಟುಂಬದ ಹಂಚಿಕೆಯ ಫೋನ್')}</option><option value="trusted_person">{text('Trusted person phone', 'ವಿಶ್ವಾಸಾರ್ಹ ವ್ಯಕ್ತಿಯ ಫೋನ್')}</option><option value="none">{text('No phone access', 'ಫೋನ್ ಸೌಲಭ್ಯವಿಲ್ಲ')}</option></SelectField><SelectField label={text('Preferred contact time', 'ಸಂಪರ್ಕಿಸಲು ಉತ್ತಮ ಸಮಯ')} value={preferredContactTime} onChange={e => setPreferredContactTime(e.target.value)}><option value="morning">{text('Morning (9 AM – 12 PM)', 'ಬೆಳಿಗ್ಗೆ')}</option><option value="afternoon">{text('Afternoon (12 PM – 4 PM)', 'ಮಧ್ಯಾಹ್ನ')}</option><option value="evening">{text('Evening (4 PM – 7 PM)', 'ಸಂಜೆ')}</option><option value="anytime">{text('Anytime', 'ಯಾವಾಗ ಬೇಕಾದರೂ')}</option></SelectField><Field label={text('Locality / area', 'ಪ್ರದೇಶ / ವಾರ್ಡ್')} type="text" value={locality} onChange={e => setLocality(e.target.value)} placeholder={text('e.g. Jayanagar, Mysuru', 'ಉದಾ: ಜಯನಗರ, ಮೈಸೂರು')} /><Checkbox label={text('Not safe to talk right now', 'ಈಗ ಮಾತನಾಡುವುದು ಸುರಕ್ಷಿತವಲ್ಲ')} description={text('You can change this later when connected.', 'ಸಂಪರ್ಕಗೊಂಡಾಗ ಇದನ್ನು ಬದಲಾಯಿಸಬಹುದು.')} checked={safeToTalk} onChange={setSafeToTalk} /></div>
      <div className="form-section"><h2 className="form-section__title">{text('Separate choices', 'ಪ್ರತ್ಯೇಕ ಆಯ್ಕೆಗಳು')}</h2><Checkbox label={text('Consent to receive healthcare-related follow-ups', 'ಆರೋಗ್ಯ ಸೇವೆಗಳ ಫಾಲೋ-ಅಪ್‌ಗಳಿಗೆ ಅನುಮತಿ')} description={text('You can withdraw contact consent anytime.', 'ಸಂಪರ್ಕ ಅನುಮತಿಯನ್ನು ಯಾವಾಗ ಬೇಕಾದರೂ ಹಿಂಪಡೆಯಬಹುದು.')} checked={followupConsent} onChange={setFollowupConsent} /><Checkbox label={text('Allow MaaSaathi AI support', 'MaaSaathi AI ಬೆಂಬಲಕ್ಕೆ ಅನುಮತಿ')} description={text('Allow conversations through MaaSaathi.', 'ಮಾಸಾಥಿಯೊಂದಿಗೆ ಸಂಭಾಷಣೆಗೆ ಅನುಮತಿ.')} checked={aiConsent} onChange={setAiConsent} /><Checkbox label={text('Allow encrypted report storage', 'ವರದಿ ಸಂಗ್ರಹಿಸಲು ಅನುಮತಿ')} description={t('optional')} checked={storeReports} onChange={setStoreReports} /><Checkbox label={text('Share selected information for human review', 'ಮಾನವ ಪರಿಶೀಲನೆಗಾಗಿ ಆಯ್ದ ಮಾಹಿತಿಯನ್ನು ಹಂಚಿಕೊಳ್ಳಿ')} description={text('This is separate from AI support.', 'ಇದು AI ಬೆಂಬಲದಿಂದ ಪ್ರತ್ಯೇಕ.')} checked={professionalConsent} onChange={setProfessionalConsent} /></div>
      {error && <p className="field__error" role="alert">{error}</p>}<div className="form-actions"><a className="button button--ghost" href="/">{t('back')}</a><Button type="submit" disabled={saving} icon={<Check size={17} />}>{saving ? text('Saving…', 'ಉಳಿಸಲಾಗುತ್ತಿದೆ…') : t('saveContinue')}</Button></div>
    </div></form>
  </div></div></main></PublicShell>;
}

export function SignInPage() {
  const { text } = useI18n();
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError('');
    if (mode === 'signup') {
      if (!name.trim()) {
        setError(text('Enter your name.', 'ನಿಮ್ಮ ಹೆಸರನ್ನು ನಮೂದಿಸಿ.'));
        return;
      }
      if (password.length < 8) {
        setError(text('Password must be at least 8 characters.', 'ಪಾಸ್‌ವರ್ಡ್ ಕನಿಷ್ಠ 8 ಅಕ್ಷರಗಳಿರಬೇಕು.'));
        return;
      }
    }
    setBusy(true);
    try {
      const res = mode === 'signup'
        ? await services.motherSignup(name.trim(), email.trim(), password, rememberMe)
        : await services.motherLogin(email.trim(), password, rememberMe);
      window.location.assign(res.needs_profile ? '/mother/register' : '/mother/home');
    } catch (e) {
      setError(e instanceof Error ? e.message : text('Authentication failed. Please try again.', 'ಲಾಗಿನ್ ವಿಫಲವಾಗಿದೆ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.'));
    } finally {
      setBusy(false);
    }
  };

  return <PublicShell><main className="inner-public"><div className="container"><div className="signin-card">
    <h2>{mode === 'login' ? text('Welcome back.', 'ಮತ್ತೆ ಸ್ವಾಗತ.') : text('Create your account.', 'ನಿಮ್ಮ ಖಾತೆಯನ್ನು ರಚಿಸಿ.')}</h2>
    <p>{mode === 'login'
      ? text('Sign in to your mother support space with your email and password.', 'ನಿಮ್ಮ ಇಮೇಲ್ ಮತ್ತು ಪಾಸ್‌ವರ್ಡ್‌ನೊಂದಿಗೆ ಸೈನ್ ಇನ್ ಮಾಡಿ.')
      : text('Sign up with your name, email, and a password to begin.', 'ಪ್ರಾರಂಭಿಸಲು ನಿಮ್ಮ ಹೆಸರು, ಇಮೇಲ್ ಮತ್ತು ಪಾಸ್‌ವರ್ಡ್ ನಮೂದಿಸಿ.')}</p>
    <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
      <Button type="button" variant={mode === 'login' ? 'primary' : 'ghost'} onClick={() => { setMode('login'); setError(''); }}>
        {text('Sign in', 'ಸೈನ್ ಇನ್')}
      </Button>
      <Button type="button" variant={mode === 'signup' ? 'primary' : 'ghost'} onClick={() => { setMode('signup'); setError(''); }}>
        {text('Sign up', 'ಸೈನ್ ಅಪ್')}
      </Button>
    </div>
    <form className="form-grid" onSubmit={e => void submit(e)}>
      {mode === 'signup' && (
        <Field label={text('Full name', 'ಪೂರ್ಣ ಹೆಸರು')} type="text" autoComplete="name" value={name} onChange={e => setName(e.target.value)} required />
      )}
      <Field label={text('Email', 'ಇಮೇಲ್')} type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} required />
      <Field label={text('Password', 'ಪಾಸ್‌ವರ್ಡ್')} type="password" autoComplete={mode === 'signup' ? 'new-password' : 'current-password'} value={password} onChange={e => setPassword(e.target.value)} hint={mode === 'signup' ? text('At least 8 characters.', 'ಕನಿಷ್ಠ 8 ಅಕ್ಷರಗಳು.') : undefined} required />
      <Checkbox label={text('Remember me', 'ನನ್ನನ್ನು ನೆನಪಿಟ್ಟುಕೊಳ್ಳಿ')} description={text('Keep me signed in on this browser for 30 days.', 'ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ 30 ದಿನಗಳವರೆಗೆ ಸೈನ್ ಇನ್ ಆಗಿರಿ.')} checked={rememberMe} onChange={setRememberMe} />
      {error && <Notice tone="danger">{error}</Notice>}
      <Button type="submit" variant="primary" className="button--wide" disabled={busy || !email.trim() || !password}>
        {busy ? text('Please wait…', 'ದಯವಿಟ್ಟು ನಿರೀಕ್ಷಿಸಿ…') : mode === 'login' ? text('Sign in', 'ಸೈನ್ ಇನ್') : text('Create account', 'ಖಾತೆ ರಚಿಸಿ')}
      </Button>
    </form>
  </div></div></main></PublicShell>;
}

export function CareApplyPage({ initialCredentialsOpen = false }: { initialCredentialsOpen?: boolean } = {}) {
  const { text } = useI18n();
  const { user, loading } = useAuth();
  const showCredentialsToggle = publicStaffLinksVisible(user, loading);
  const [credentialsOpen, setCredentialsOpen] = useState(initialCredentialsOpen);
  const [consent, setConsent] = useState(false);
  const [role, setRole] = useState('Postpartum nurse');
  const [area, setArea] = useState('');
  const [availability, setAvailability] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [organization, setOrganization] = useState('');
  const [registrationBody, setRegistrationBody] = useState('');
  const [registrationNumber, setRegistrationNumber] = useState('');
  const [submissionKey] = useState(() => crypto.randomUUID());
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); if (!consent || busy) return;
    setBusy(true); setError('');
    try {
      const r = await services.professionalApply({ role, area, availability, consent, full_name: fullName,
        email, organization, registration_body: registrationBody, registration_number: registrationNumber }, submissionKey);
      setResult(`${r.id} · ${r.status}`);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not submit the application.'); }
    finally { setBusy(false); }
  };
  return <PublicShell><main className="inner-public"><div className="container inner-public__grid">
    <div className="inner-public__copy"><PageTop eyebrow={text('For professionals', 'ವೃತ್ತಿಪರರಿಗಾಗಿ')} title={text('Bring steadiness to the care team.', 'ಆರೈಕೆ ತಂಡಕ್ಕೆ ಸ್ಥಿರತೆ ತಂದುಕೊಡಿ.')} description={text('Your application must be reviewed and approved before staff access is possible.', 'ಸಿಬ್ಬಂದಿ ಪ್ರವೇಶಕ್ಕೂ ಮೊದಲು ಅರ್ಜಿ ಪರಿಶೀಲನೆ ಮತ್ತು ಅನುಮೋದನೆ ಅಗತ್ಯ.')} /></div>
    <div className="card form-card">
      {showCredentialsToggle && <Button type="button" variant="ghost" className="care-credentials-toggle" aria-expanded={credentialsOpen} aria-controls="care-team-sign-in" onClick={() => setCredentialsOpen(open => !open)}>
        {credentialsOpen ? text('Back to application', 'ಅರ್ಜಿಗೆ ಹಿಂತಿರುಗಿ') : text('Have Credentials', 'ಲಾಗಿನ್ ವಿವರಗಳಿವೆಯೇ?')}
      </Button>}
      {credentialsOpen && user?.account_type !== 'mother' ? <CareTeamLoginForm /> : result ? <EmptyStateCard icon={<Check size={23} />} title={text('Application received — awaiting review', 'ಅರ್ಜಿ ಸ್ವೀಕರಿಸಲಾಗಿದೆ — ಪರಿಶೀಲನೆಗಾಗಿ ಕಾಯುತ್ತಿದೆ')} description={result} action={<a className="button button--secondary" href="/">{text('Return home', 'ಮುಖಪುಟಕ್ಕೆ ಮರಳಿ')}</a>} /> :
      <form className="form-grid" onSubmit={e => void submit(e)}>
        <SelectField label={text('Professional role', 'ವೃತ್ತಿಪರ ಪಾತ್ರ')} value={role} onChange={e => setRole(e.target.value)}><option>Postpartum nurse</option><option>Psychologist / counsellor</option><option>Lactation specialist</option><option>Care coordinator</option><option>ASHA / community health worker</option></SelectField>
        <Field label={text('Full name', 'ಪೂರ್ಣ ಹೆಸರು')} value={fullName} onChange={e => setFullName(e.target.value)} required autoComplete="name" />
        <Field label={text('Work email', 'ಕೆಲಸದ ಇಮೇಲ್')} type="email" value={email} onChange={e => setEmail(e.target.value)} required autoComplete="email" />
        <Field label={text('Organisation / facility', 'ಸಂಸ್ಥೆ')} value={organization} onChange={e => setOrganization(e.target.value)} required />
        <Field label={text('Registration body', 'ನೋಂದಣಿ ಸಂಸ್ಥೆ')} value={registrationBody} onChange={e => setRegistrationBody(e.target.value)} required />
        <Field label={text('Registration number', 'ನೋಂದಣಿ ಸಂಖ್ಯೆ')} value={registrationNumber} onChange={e => setRegistrationNumber(e.target.value)} required />
        <Field label={text('Service area', 'ಸೇವಾ ಪ್ರದೇಶ')} value={area} onChange={e => setArea(e.target.value)} required />
        <Field label={text('Availability', 'ಲಭ್ಯತೆ')} value={availability} onChange={e => setAvailability(e.target.value)} />
        <Checkbox label={text('I confirm these details are accurate and consent to verification by MaaSaathi administrators', 'ಈ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಲು ಅನುಮತಿ ನೀಡುತ್ತೇನೆ')} checked={consent} onChange={setConsent} />
        {error && <Notice tone="danger">{error}</Notice>}
        <Button type="submit" disabled={!consent || busy} icon={<ArrowForwardIcon />}>{busy ? 'Saving…' : text('Submit application', 'ಅರ್ಜಿ ಸಲ್ಲಿಸಿ')}</Button>
      </form>}
    </div>
  </div></main></PublicShell>;
}

function CareTeamLoginForm() {
  const { text } = useI18n();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      await services.staffLogin(email.trim(), password, rememberMe);
      const user = await services.me();
      window.location.assign(user.role === 'worker' ? '/worker/dashboard' : user.role === 'admin' || user.role === 'auditor' ? '/admin/staff' : '/care-team');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to sign in.');
    } finally {
      setBusy(false);
    }
  };
  return <form id="care-team-sign-in" className="form-grid" onSubmit={e => void submit(e)}>
    <h2>{text('Care-team sign in', 'ಆರೈಕೆ ತಂಡದ ಸೈನ್ ಇನ್')}</h2>
    <Field label={text('Work email', 'ಕೆಲಸದ ಇಮೇಲ್')} type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required />
    <Field label={text('Password', 'ಪಾಸ್‌ವರ್ಡ್')} type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required />
    <Checkbox label={text('Remember me', 'ನನ್ನನ್ನು ನೆನಪಿಟ್ಟುಕೊಳ್ಳಿ')} checked={rememberMe} onChange={setRememberMe} />
    {error && <Notice tone="danger">{error}</Notice>}
    <Button type="submit" disabled={busy || !email.trim() || !password}>{busy ? text('Signing in…', 'ಸೈನ್ ಇನ್ ಆಗುತ್ತಿದೆ…') : text('Sign in to care team', 'ಆರೈಕೆ ತಂಡಕ್ಕೆ ಸೈನ್ ಇನ್')}</Button>
  </form>;
}

function ArrowForwardIcon() { return <span aria-hidden="true">↗</span>; }
