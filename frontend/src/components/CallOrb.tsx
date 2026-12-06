export function CallOrb({ state = 'quiet' }: { state?: 'quiet' | 'listening' | 'unavailable' }) {
  return <div className={`call-orb call-orb--${state}`} aria-hidden="true"><span className="call-orb__ring call-orb__ring--one" /><span className="call-orb__ring call-orb__ring--two" /><span className="call-orb__core"><span /></span></div>;
}
