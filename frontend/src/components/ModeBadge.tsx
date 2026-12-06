import { useEffect, useState } from 'react';
import { useI18n } from '../i18n';
import { services } from '../integrations/api/services';

type Mode = 'real' | 'unknown';
let cached: Promise<Mode> | null = null;

export function loadMode(): Promise<Mode> {
  cached ??= services.health()
    .then(h => h.data_mode === 'real' && h.status === 'ok' ? 'real' as Mode : 'unknown' as Mode)
    .catch(() => { cached = null; return 'unknown' as Mode; });
  return cached;
}

export function useDataMode(): Mode {
  const [mode, setMode] = useState<Mode>('unknown');
  useEffect(() => { let live = true; void loadMode().then(m => { if (live) setMode(m); }); return () => { live = false; }; }, []);
  return mode;
}

/** Real-data service indicator; only shown when backend confirms real mode. */
export function ModeBadge() {
  const { text } = useI18n();
  const mode = useDataMode();
  if (mode === 'unknown') return null;
  if (mode !== 'real') return null;
  return <span className={`badge badge--success mode-badge`} role="status"
    title={text('Connected to real-data services', 'ನೈಜ ಸೇವೆಗೆ ಸಂಪರ್ಕಿಸಲಾಗಿದೆ')}>
    {text('Connected', 'ಸಂಪರ್ಕಿಸಲಾಗಿದೆ')}
  </span>;
}
