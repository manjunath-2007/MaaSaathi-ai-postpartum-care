import { useEffect, useState } from 'react';
import { ArrowUpRight, HeartCrack } from 'lucide-react';
import { I18nProvider, useI18n } from './i18n';
import { normalizePath } from './lib/route';
import { Button, EmptyStateCard, Notice } from './components/ui';
import { PublicShell, useNavigate } from './components/Shells';
import { IntroExperience } from './components/IntroExperience';
import { LandingPage, HowItWorksPage, RegisterPage, SignInPage, CareApplyPage } from './features/public';
import { MotherHomePage, ReportsPage, RecoveryPage, TalkPage, FeelBetterPage, SupportPage } from './features/mother';
import { MotherFamilySupportPage, AcceptHusbandInvitePage, HusbandPortalPage } from './features/family-support';
import { WorkerPage, WorkerWorkspacePage, WorkerEnrolPage, CareTeamPage, CareCasePage } from './features/portals';
import { ServiceError, services } from './integrations/api/services';
import { AuthContext, useAuth, type AuthState } from './components/AuthContext';
import { accessFor, homeFor, PUBLIC_ROUTES } from './lib/access';
import { AdminStaffPage } from './features/admin';
import { StaffAcceptPage, StaffStatusPage } from './features/staff-status';
import { PrivacyPage } from './features/privacy';


function RouterView() {
  const [path, setPath] = useState(() => normalizePath(window.location.pathname));
  const auth = useAuth();
  useEffect(() => {
    const onPopState = () => setPath(normalizePath(window.location.pathname));
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const publicRoute = PUBLIC_ROUTES.has(path);
  if (!publicRoute && auth.loading) {
    return <PublicShell><main className="inner-public"><div className="container">Checking your sign-in…</div></main></PublicShell>;
  }
  if (auth.error && !publicRoute) {
    return <PublicShell><main className="inner-public"><div className="container"><Notice tone="danger">{auth.error}</Notice></div></main></PublicShell>;
  }
  // UX only: the backend enforces every one of these rules independently.
  const access = accessFor(path, auth.user);
  if (access === 'signin') {
    const staffRoute = path.startsWith('/worker/') || path === '/care-team' ||
      path.startsWith('/care-team/case/') || path.startsWith('/admin/') || path === '/staff/status';
    return staffRoute ? <CareApplyPage initialCredentialsOpen /> : <SignInPage />;
  }
  if (access === 'pending') return <StaffStatusPage user={auth.user} />;
  if (access === 'denied') return <AccessDeniedPage />;
  switch (path) {
    case '/': return <LandingPage />;
    case '/how-it-works': return <HowItWorksPage />;
    case '/mother/register': return <RegisterPage />;
    case '/mother/home': return <MotherHomePage />;
    case '/mother/reports': return <ReportsPage />;
    case '/mother/privacy': return <PrivacyPage />;
    case '/mother/recovery': return <RecoveryPage />;
    case '/mother/talk': return <TalkPage />;
    case '/mother/feel-better': return <FeelBetterPage />;
    case '/mother/family-support': return <MotherFamilySupportPage />;
    case '/family-support/accept': return <AcceptHusbandInvitePage />;
    case '/family-support': return <HusbandPortalPage />;
    case '/mother/support': return <SupportPage />;
    case '/worker': return <WorkerPage />;
    case '/worker/dashboard': return <WorkerWorkspacePage />;
    case '/worker/enrol': return <WorkerEnrolPage />;
    case '/care-team/apply': return <CareApplyPage />;
    case '/care-team': return <CareTeamPage />;
    case '/sign-in': return <SignInPage />;
    case '/staff/status': return <StaffStatusPage user={auth.user} />;
    case '/staff/accept': return <StaffAcceptPage user={auth.user} />;
    case '/admin/staff': return <AdminStaffPage user={auth.user} />;
    default: return path.startsWith('/care-team/case/') ? <CareCasePage /> : <NotFoundPage />;
  }
}

function NotFoundPage() {
  const { text } = useI18n();
  const navigate = useNavigate();
  return <PublicShell><main className="inner-public"><div className="container"><EmptyStateCard icon={<HeartCrack size={24} />} title={text('This page is not here.', 'ಈ ಪುಟ ಇಲ್ಲ.')} description={text('The route may have moved. MaaSaathi keeps the way back simple.', 'ಈ route ಬದಲಾಗಿರಬಹುದು. MaaSaathi ಹಿಂತಿರುಗುವ ದಾರಿಯನ್ನು ಸರಳವಾಗಿಡುತ್ತದೆ.')} action={<Button onClick={() => navigate('/')} icon={<ArrowUpRight size={16} />}>{text('Return home', 'ಮುಖಪುಟಕ್ಕೆ ಮರಳಿ')}</Button>} /></div></main></PublicShell>;
}

function AccessDeniedPage() {
  const { user } = useAuth();
  const home = homeFor(user);
  return <PublicShell><main className="inner-public"><div className="container"><Notice tone="danger">Your signed-in account does not have access to this workspace.</Notice><a className="button button--secondary" href={home}>Go to your workspace</a></div></main></PublicShell>;
}

function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<AuthState>({ user: null, loading: true, error: '' });
  useEffect(() => {
    let active = true;
    services.me().then(user => {
      if (active) setState({ user, loading: false, error: '' });
    }).catch(error => {
      if (!active) return;
      const status = error instanceof ServiceError ? error.status : 0;
      setState({
        user: null,
        loading: false,
        error: status === 401 ? '' : error instanceof Error ? error.message : 'Could not verify your sign-in.',
      });
    });
    return () => { active = false; };
  }, []);
  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
}

export default function App() {
  return <I18nProvider><AuthProvider><IntroExperience /><RouterView /></AuthProvider></I18nProvider>;
}
