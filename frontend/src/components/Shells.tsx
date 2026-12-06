import { useEffect, useState } from 'react';
import { ArrowLeft, ChevronDown, ClipboardList, FileText, Globe2, HeartPulse, Home, LifeBuoy, LogOut, Menu, MessageCircleHeart, Moon, ShieldCheck, Sun, UserPlus, Users, X } from 'lucide-react';
import { Brand } from './Brand';
import { useI18n } from '../i18n';
import { services } from '../integrations/api/services';
import { ModeBadge } from './ModeBadge';
import { useAuth } from './AuthContext';
import { homeFor, publicStaffLinksVisible } from '../lib/access';

const go = (event: React.MouseEvent<HTMLAnchorElement>, href: string) => {
  event.preventDefault();
  window.history.pushState({}, '', href);
  window.dispatchEvent(new PopStateEvent('popstate'));
};

type Theme = 'light' | 'dark';
const THEME_KEY = 'maasaathi-theme';

function readTheme(): Theme {
  try {
    return window.localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function ThemeToggle() {
  const { t } = useI18n();
  const [theme, setTheme] = useState<Theme>(readTheme);
  const nextTheme = theme === 'dark' ? 'light' : 'dark';

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_KEY, theme);
    } catch {
      // Storage restrictions should not prevent changing the current theme.
    }
  }, [theme]);

  return <button className="theme-toggle" type="button" onClick={() => setTheme(nextTheme)} aria-label={t(nextTheme === 'dark' ? 'darkMode' : 'lightMode')} aria-pressed={theme === 'dark'} title={t(nextTheme === 'dark' ? 'darkMode' : 'lightMode')}><span className="theme-toggle__icon" aria-hidden="true">{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}</span></button>;
}

export function PublicNav() {
  const { language, setLanguage, t, text } = useI18n();
  const { user, loading } = useAuth();
  const [open, setOpen] = useState(false);
  const [signOutError, setSignOutError] = useState('');
  const showStaffLinks = publicStaffLinksVisible(user, loading);
  const current = window.location.pathname;
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);
  const links = [
    ['/how-it-works', t('howItWorks')],
    ['/mother/register', t('forMothers')],
    ...(showStaffLinks ? [['/worker', t('forWorkers')], ['/care-team/apply', t('joinCare')]] : []),
  ];
  const signOut = async () => {
    try {
      await services.logout();
      window.location.assign('/');
    } catch (error) {
      setSignOutError(error instanceof Error ? error.message : 'Sign out failed.');
    }
  };
  return <header className="public-nav">{open && <div className="nav-backdrop" aria-hidden="true" onClick={() => setOpen(false)} />}<div className="container public-nav__inner"><a href="/" onClick={(e) => go(e, '/')}><Brand /></a><button className="icon-button public-nav__menu" type="button" aria-label={open ? t('close') : t('menu')} aria-expanded={open} aria-controls="public-nav-links" onClick={() => setOpen(!open)}>{open ? <X size={22} /> : <Menu size={22} />}</button><nav id="public-nav-links" className={`public-nav__links ${open ? 'is-open' : ''}`} aria-label="Primary"><div className="public-nav__main">{links.map(([href, label]) => <a key={href} href={href} aria-current={current === href ? 'page' : undefined} onClick={(e) => { setOpen(false); go(e, href); }}>{label}</a>)}</div><div className="public-nav__actions"><ModeBadge /><ThemeToggle /><div className="language-switch" aria-label={t('language')}><Globe2 size={15} /><button className={language === 'en' ? 'is-active' : ''} onClick={() => setLanguage('en')}>EN</button><span>/</span><button className={language === 'kn' ? 'is-active' : ''} onClick={() => setLanguage('kn')}>ಕನ್ನಡ</button></div>{!loading && (user ? <><a className="nav-signin" href={homeFor(user)} onClick={(e) => { setOpen(false); go(e, homeFor(user)); }}>{text('My space', 'ನನ್ನ ಸ್ಥಳ')}</a><button className="nav-signin nav-signout" type="button" onClick={() => void signOut()}>{text('Sign out', 'ಸೈನ್ ಔಟ್')}</button></> : <a className="nav-signin" href="/sign-in" onClick={(e) => { setOpen(false); go(e, '/sign-in'); }}>{t('signIn')}</a>)}</div></nav>{signOutError && <p className="field__error" role="alert">{signOutError}</p>}</div></header>;
}

export function PublicShell({ children }: { children: React.ReactNode }) {
  return <div className="site-shell"><PublicNav />{children}</div>;
}

const motherPrimaryLinks = [['/mother/home', 'Home'], ['/mother/talk', 'Talk'], ['/mother/reports', 'Reports'], ['/mother/support', 'Support'], ['/mother/privacy', 'Privacy']];
const motherCareLinks = [['/mother/feel-better', 'Feel Better'], ['/mother/family-support', 'Family Support']];

export function WorkspaceShell({ children, role = 'mother' }: { children: React.ReactNode; role?: 'mother' | 'worker' | 'care' | 'admin' }) {
  const { t, language, setLanguage, text } = useI18n();
  const { user } = useAuth();
  const perms = new Set(user?.permissions ?? []);
  const adminLink = perms.has('staff.manage') || perms.has('staff.applications.review') || perms.has('audit.read') ? [['/admin/staff', 'Staff admin']] : [];
  const caseLink = perms.has('case.read.all') || perms.has('case.read.assigned') ? [['/care-team', 'Case queue']] : [];
  const [open, setOpen] = useState(false);
  const [signOutError, setSignOutError] = useState('');
  const current = window.location.pathname;
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);
  const links = role === 'mother' ? motherPrimaryLinks.map(([href, label]) => [href, label === 'Home' ? t('home') : label === 'Talk' ? t('talk') : label === 'My care' ? textForCare(t) : label === 'Support' ? t('support') : label === 'Reports' ? (language === 'kn' ? 'ವರದಿಗಳು' : 'Reports') : (language === 'kn' ? 'ಗೌಪ್ಯತೆ' : 'Privacy')]) : role === 'worker' ? [['/worker/dashboard', 'My work'], ['/worker/enrol', 'Assisted enrolment']] : role === 'admin' ? [...caseLink, ...adminLink] : [['/care-team', 'Case queue'], ...adminLink, ['/care-team/apply', 'Join the team']];
  const iconFor = (href: string) => {
    if (href === '/mother/home') return <Home size={18} aria-hidden="true" />;
    if (href === '/mother/talk') return <MessageCircleHeart size={18} aria-hidden="true" />;
    if (href === '/mother/reports') return <FileText size={18} aria-hidden="true" />;
    if (href === '/mother/recovery') return <HeartPulse size={18} aria-hidden="true" />;
    if (href === '/mother/support') return <LifeBuoy size={18} aria-hidden="true" />;
    if (href === '/mother/privacy') return <ShieldCheck size={18} aria-hidden="true" />;
    if (href === '/worker/enrol') return <UserPlus size={18} aria-hidden="true" />;
    if (href === '/admin/staff') return <Users size={18} aria-hidden="true" />;
    return <ClipboardList size={18} aria-hidden="true" />;
  };
  const roleName = role === 'mother' ? 'Mother space' : role === 'worker' ? 'Health worker space' : role === 'admin' ? 'Administration' : 'Care team space';
  const homeHref = role === 'mother' ? '/mother/home' : role === 'worker' ? '/worker/dashboard' : role === 'admin' ? '/admin/staff' : '/care-team';
  const signOut = async () => {
    try { await services.logout(); window.location.assign('/sign-in'); }
    catch (error) { setSignOutError(error instanceof Error ? error.message : 'Sign out failed.'); }
  };
  return (
    <div className="workspace">
      <header className="workspace__top">
        <div className="container workspace__top-inner">
          <a href={homeHref} onClick={(e) => go(e, homeHref)}><Brand /></a>
          <div className="workspace__role">{roleName}</div>
          <div className="workspace__top-actions">
            <ModeBadge />
            <ThemeToggle />
            <div className="language-switch">
              <Globe2 size={15} />
              <button className={language === 'en' ? 'is-active' : ''} onClick={() => setLanguage('en')}>EN</button>
              <span>/</span>
              <button className={language === 'kn' ? 'is-active' : ''} onClick={() => setLanguage('kn')}>ಕನ್ನಡ</button>
            </div>
            <button className="avatar-button workspace__logout" type="button" aria-label={text('Sign out', 'ಸೈನ್ ಔಟ್')} title={text('Sign out', 'ಸೈನ್ ಔಟ್')} onClick={() => void signOut()}>
              <LogOut size={17} />
              <span>{text('Sign out', 'ಸೈನ್ ಔಟ್')}</span>
            </button>
            <button className="icon-button workspace__menu" type="button" aria-label="Open workspace navigation" aria-expanded={open} aria-controls="workspace-sidebar" onClick={() => setOpen(!open)}>{open ? <X size={21} /> : <Menu size={21} />}</button>
          </div>
        </div>
      </header>
      {signOutError && <p className="field__error" role="alert">{signOutError}</p>}
      {open && <div className="workspace__backdrop" aria-hidden="true" onClick={() => setOpen(false)} />}
      <div className="workspace__body container">
        <aside id="workspace-sidebar" className={`workspace__sidebar ${open ? 'is-open' : ''}`}>
          <div className="sidebar__label">{roleName}</div>
          <nav aria-label="Workspace">{links.map(([href, label]) => <a key={href} className={current === href || (href === '/mother/recovery' && current === '/mother/reports') ? 'is-active' : ''} href={href} onClick={(e) => { setOpen(false); go(e, href); }} aria-current={current === href ? 'page' : undefined}>{label}<ChevronDown size={16} className="sidebar__chevron" /></a>)}</nav>
          {role === 'mother' && <div className="sidebar__care"><div className="sidebar__section-label">{textForCare(t)}</div>{motherCareLinks.map(([href, label]) => <a key={href} href={href} className={current === href ? 'is-active' : ''} onClick={(e) => { setOpen(false); go(e, href); }}>{label}</a>)}</div>}
          <div className="sidebar__bottom"><a href="/" onClick={(e) => go(e, '/')}>{t('back')} to MaaSaathi</a></div>
        </aside>
        <main className="workspace__main">{children}</main>
      </div>
      <nav className="mobile-bottom-nav" aria-label="Mobile quick navigation">
        {links.slice(0, 5).map(([href, label]) => {
          const active = current === href || (href === '/mother/recovery' && current === '/mother/reports');
          return (
            <a key={href} href={href} className={`mobile-bottom-nav__item ${active ? 'is-active' : ''}`} aria-current={active ? 'page' : undefined} onClick={(e) => { setOpen(false); go(e, href); }}>
              {iconFor(href)}
              <span>{label}</span>
            </a>
          );
        })}
      </nav>
    </div>
  );
}

function textForCare(t: (key: string) => string) { return t('myCare') === 'myCare' ? 'My care' : t('myCare'); }

export function useNavigate() {
  return (href: string) => { window.history.pushState({}, '', href); window.dispatchEvent(new PopStateEvent('popstate')); };
}

export function PageTop({ eyebrow, title, description, backHref }: { eyebrow?: string; title: string; description?: string; backHref?: string }) {
  const navigate = useNavigate();
  return <div className="page-top">{backHref && <button className="back-link back-button" onClick={() => navigate(backHref)}><ArrowLeft size={15} /> Back</button>}{eyebrow && <p className="eyebrow eyebrow--text">{eyebrow}</p>}<h1>{title}</h1>{description && <p>{description}</p>}</div>;
}
