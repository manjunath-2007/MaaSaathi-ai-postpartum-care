import { createContext, useContext, useMemo, useState, type ReactNode } from 'react';

export type Language = 'en' | 'kn';

type Dictionary = Record<string, string>;

const en: Dictionary = {
  brandTag: 'Postpartum care, held gently',
  howItWorks: 'How it works',
  forMothers: 'For Mothers',
  forWorkers: 'For Health Workers',
  joinCare: 'Join the Care Team',
  signIn: 'Sign in',
  getSupport: 'Get support',
  seeHow: 'See how it works',
  language: 'Language',
  english: 'English',
  kannada: 'ಕನ್ನಡ',
  home: 'Home',
  talk: 'Talk',
  recovery: 'My Recovery',
  myCare: 'My care',
  feelBetter: 'Feel Better',
  support: 'Support',
  continue: 'Continue',
  back: 'Back',
  saveContinue: 'Continue to MaaSaathi',
  unavailable: 'Not connected yet',
  unavailableDetail: 'This space is ready for the future service connection.',
  optional: 'Optional',
  privacy: 'Privacy',
  accessibility: 'Accessibility',
  contact: 'Contact',
  aiNotEmergency: 'AI support, not emergency care.',
  menu: 'Open menu',
  close: 'Close menu',
  darkMode: 'Switch to dark mode',
  lightMode: 'Switch to light mode',
  introTitle: 'MaaSaathi introduction',
  skipIntro: 'Skip intro',
  alwaysSkipIntro: 'Always skip intro',
  replayIntro: 'Replay Intro',
  muteIntroAudio: 'Mute intro audio',
  unmuteIntroAudio: 'Turn intro audio on',
  introPlaybackBlocked: 'Tap to play the introduction or continue to the website.',
  introVideoUnavailable: 'The introduction video could not be loaded.',
  continueToSite: 'Continue to MaaSaathi',
  playIntro: 'Play intro',
  open: 'Open',
  view: 'View',
  request: 'Request support',
  applicationNotApproval: 'Applying does not mean approval.',
};

const kn: Dictionary = {
  brandTag: 'ಹೆರಿಗೆಯ ನಂತರದ ಆರೈಕೆ, ಮೃದುವಾಗಿ',
  howItWorks: 'ಇದು ಹೇಗೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ',
  forMothers: 'ತಾಯಂದಿರಿಗಾಗಿ',
  forWorkers: 'ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರಿಗಾಗಿ',
  joinCare: 'ಆರೈಕೆ ತಂಡಕ್ಕೆ ಸೇರಿ',
  signIn: 'ಸೈನ್ ಇನ್',
  getSupport: 'ಬೆಂಬಲ ಪಡೆಯಿರಿ',
  seeHow: 'ಇದು ಹೇಗೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ ನೋಡಿ',
  language: 'ಭಾಷೆ',
  english: 'English',
  kannada: 'ಕನ್ನಡ',
  home: 'ಮುಖಪುಟ',
  talk: 'ಮಾತನಾಡಿ',
  recovery: 'ನನ್ನ ಚೇತರಿಕೆ',
  myCare: 'ನನ್ನ ಆರೈಕೆ',
  feelBetter: 'ಸ್ವಲ್ಪ ಆರಾಮ',
  support: 'ಬೆಂಬಲ',
  continue: 'ಮುಂದುವರಿಸಿ',
  back: 'ಹಿಂದೆ',
  saveContinue: 'MaaSaathi ಗೆ ಮುಂದುವರಿಸಿ',
  unavailable: 'ಇನ್ನೂ ಸಂಪರ್ಕಗೊಂಡಿಲ್ಲ',
  unavailableDetail: 'ಭವಿಷ್ಯದ ಸೇವಾ ಸಂಪರ್ಕಕ್ಕೆ ಈ ಸ್ಥಳ ಸಿದ್ಧವಾಗಿದೆ.',
  optional: 'ಐಚ್ಛಿಕ',
  privacy: 'ಗೌಪ್ಯತೆ',
  accessibility: 'ಪ್ರವೇಶಸಾಧ್ಯತೆ',
  contact: 'ಸಂಪರ್ಕ',
  aiNotEmergency: 'AI ಬೆಂಬಲ, ತುರ್ತು ಆರೈಕೆ ಅಲ್ಲ.',
  menu: 'ಮೆನು ತೆರೆಯಿರಿ',
  close: 'ಮೆನು ಮುಚ್ಚಿರಿ',
  darkMode: 'ಡಾರ್ಕ್ ಮೋಡ್‌ಗೆ ಬದಲಾಯಿಸಿ',
  lightMode: 'ಲೈಟ್ ಮೋಡ್‌ಗೆ ಬದಲಾಯಿಸಿ',
  introTitle: 'MaaSaathi ಪರಿಚಯ',
  skipIntro: 'ಪರಿಚಯ ವೀಡಿಯೊ ಬಿಟ್ಟುಬಿಡಿ',
  alwaysSkipIntro: 'ಪರಿಚಯ ವೀಡಿಯೊವನ್ನು ಯಾವಾಗಲೂ ಬಿಟ್ಟುಬಿಡಿ',
  replayIntro: 'ಪರಿಚಯವನ್ನು ಮತ್ತೆ ವೀಕ್ಷಿಸಿ',
  muteIntroAudio: 'ಪರಿಚಯದ ಧ್ವನಿ ನಿಲ್ಲಿಸಿ',
  unmuteIntroAudio: 'ಪರಿಚಯದ ಧ್ವನಿ ಆನ್ ಮಾಡಿ',
  introPlaybackBlocked: 'ಪರಿಚಯ ವೀಡಿಯೊ ಆರಂಭಿಸಲು ಒತ್ತಿ ಅಥವಾ ವೆಬ್‌ಸೈಟ್‌ಗೆ ಮುಂದುವರಿಸಿ.',
  introVideoUnavailable: 'ಪರಿಚಯ ವೀಡಿಯೊ ಲೋಡ್ ಆಗಲಿಲ್ಲ.',
  continueToSite: 'MaaSaathi ಗೆ ಮುಂದುವರಿಸಿ',
  playIntro: 'ಪರಿಚಯ ವೀಡಿಯೊ ಪ್ಲೇ ಮಾಡಿ',
  open: 'ತೆರೆಯಿರಿ',
  view: 'ನೋಡಿ',
  request: 'ಬೆಂಬಲ ವಿನಂತಿಸಿ',
  applicationNotApproval: 'ಅರ್ಜಿಯು ಅನುಮೋದನೆ ಎಂದಲ್ಲ.',
};

interface I18nValue {
  language: Language;
  setLanguage: (language: Language) => void;
  t: (key: string) => string;
  text: (english: string, kannada: string) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState<Language>(() => {
    try {
      return window.localStorage.getItem('maasaathi-language') === 'kn' ? 'kn' : 'en';
    } catch {
      return 'en';
    }
  });

  const value = useMemo<I18nValue>(() => ({
    language,
    setLanguage: (next) => {
      setLanguage(next);
      try {
        window.localStorage.setItem('maasaathi-language', next);
      } catch {
        // The selected language still applies for this session if storage is restricted.
      }
    },
    t: (key) => (language === 'kn' ? kn[key] : en[key]) ?? key,
    text: (english, kannada) => language === 'kn' ? kannada : english,
  }), [language]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (!value) throw new Error('useI18n must be used inside I18nProvider');
  return value;
}
