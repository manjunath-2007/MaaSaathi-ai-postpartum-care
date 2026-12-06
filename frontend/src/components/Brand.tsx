import { Heart } from 'lucide-react';

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <span className={`brand ${compact ? 'brand--compact' : ''}`} aria-label="MaaSaathi">
      <span className="brand__mark" aria-hidden="true">
        <img src="/maasaathi-logo.png" alt="" style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
      </span>
      {!compact && <span className="brand__name">MaaSaathi</span>}
    </span>
  );
}

export function Eyebrow({ children }: { children: React.ReactNode }) {
  return <div className="eyebrow"><Heart size={13} strokeWidth={2.3} aria-hidden="true" />{children}</div>;
}
