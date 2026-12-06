import { useEffect, useRef, useState } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import { useI18n } from '../i18n';

const SKIP_INTRO_KEY = 'maasaathi-skip-intro';
const INTRO_SEEN_KEY = 'maasaathi-intro-seen';
const MOBILE_QUERY = '(max-width: 800px)';

function shouldSkipIntro(): boolean {
  try {
    if (window.localStorage.getItem(SKIP_INTRO_KEY) === 'always') return true;
  } catch { /* Session storage may still be available. */ }
  try { return window.sessionStorage.getItem(INTRO_SEEN_KEY) === 'true'; }
  catch { return false; }
}

function markIntroSeen(): void {
  try {
    window.sessionStorage.setItem(INTRO_SEEN_KEY, 'true');
  } catch {
    // The intro still stays dismissed during client-side navigation.
  }
}

export function IntroExperience() {
  const { t } = useI18n();
  const [isOpen, setIsOpen] = useState(() => !shouldSkipIntro());
  const [isMobile, setIsMobile] = useState(() => window.matchMedia(MOBILE_QUERY).matches);
  const [isMuted, setIsMuted] = useState(true);
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const skipButtonRef = useRef<HTMLButtonElement>(null);
  const videoSource = isMobile
    ? '/assets/phone%20website%20video.mp4'
    : '/assets/Desktop%20Website%20Video.mp4';

  useEffect(() => {
    const mediaQuery = window.matchMedia(MOBILE_QUERY);
    const updateDevice = (event: MediaQueryListEvent) => setIsMobile(event.matches);
    mediaQuery.addEventListener('change', updateDevice);
    return () => mediaQuery.removeEventListener('change', updateDevice);
  }, []);

  useEffect(() => {
    if (!isOpen) {
      document.body.classList.remove('intro-open');
      videoRef.current?.pause();
      return;
    }

    document.body.classList.add('intro-open');
    markIntroSeen();
    skipButtonRef.current?.focus();
    setPlaybackBlocked(false);
    setVideoFailed(false);

    const video = videoRef.current;
    if (!video) return;
    video.currentTime = 0;
    void video.play().then(() => setPlaybackBlocked(false)).catch(() => setPlaybackBlocked(true));

    return () => document.body.classList.remove('intro-open');
  }, [isOpen, videoSource]);

  useEffect(() => {
    const replay = () => {
      setPlaybackBlocked(false);
      setVideoFailed(false);
      setIsMuted(true);
      setIsOpen(true);
      const video = videoRef.current;
      if (!video) return;
      video.currentTime = 0;
      video.muted = true;
      void video.play().then(() => setPlaybackBlocked(false)).catch(() => setPlaybackBlocked(true));
    };

    window.addEventListener('maasaathi:replay-intro', replay);
    return () => window.removeEventListener('maasaathi:replay-intro', replay);
  }, []);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      setIsOpen(false);
      return;
    }
    if (event.key !== 'Tab') return;

    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'));
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  };

  const skipAlways = () => {
    try {
      window.localStorage.setItem(SKIP_INTRO_KEY, 'always');
    } catch {
      // The preference remains temporary if browser storage is restricted.
    }
    setIsOpen(false);
  };

  if (!isOpen) return null;

  return <div className="intro-experience" role="dialog" aria-modal="true" aria-label={t('introTitle')} onKeyDown={handleKeyDown}>
    <video ref={videoRef} className="intro-experience__video" src={videoSource} autoPlay playsInline muted={isMuted} preload="auto" aria-hidden="true" onPlay={() => setPlaybackBlocked(false)} onPause={() => {
      const video = videoRef.current;
      if (isOpen && video && !video.ended) setPlaybackBlocked(true);
    }} onEnded={() => setIsOpen(false)} onError={() => setVideoFailed(true)} />
    <div className="intro-experience__veil" aria-hidden="true" />
    <button ref={skipButtonRef} className="intro-experience__skip" type="button" onClick={() => setIsOpen(false)}>{t('skipIntro')}</button>
    {!videoFailed && <button className="intro-experience__audio" type="button" aria-label={t(isMuted ? 'unmuteIntroAudio' : 'muteIntroAudio')} title={t(isMuted ? 'unmuteIntroAudio' : 'muteIntroAudio')} onClick={() => {
      const nextMuted = !isMuted;
      if (videoRef.current) videoRef.current.muted = nextMuted;
      setIsMuted(nextMuted);
    }}>{isMuted ? <VolumeX size={16} /> : <Volume2 size={16} />}</button>}
    <button className="intro-experience__consent" type="button" onClick={skipAlways}>{t('alwaysSkipIntro')}</button>
    {videoFailed
      ? <div className="intro-experience__error" role="alert"><p>{t('introVideoUnavailable')}</p><button type="button" onClick={() => setIsOpen(false)}>{t('continueToSite')}</button></div>
      : playbackBlocked && <div className="intro-experience__controls"><p>{t('introPlaybackBlocked')}</p><button className="intro-experience__begin" type="button" onClick={() => {
        const video = videoRef.current;
        if (!video) return;
        void video.play().then(() => setPlaybackBlocked(false)).catch(() => setPlaybackBlocked(true));
      }}>{t('playIntro')}</button></div>}
  </div>;
}
