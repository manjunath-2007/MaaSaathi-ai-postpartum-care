import { CirclePause, Leaf, Wind } from 'lucide-react';
import { Badge } from './ui';

export function ActivityCard({ kind, title, description }: { kind: 'rest' | 'breath' | 'care'; title: string; description: string }) {
  const Icon = kind === 'rest' ? CirclePause : kind === 'breath' ? Wind : Leaf;
  return <article className="activity-card"><div className="activity-card__visual"><Icon size={34} strokeWidth={1.5} /></div><div className="activity-card__body"><h3>{title}</h3><p>{description}</p><Badge tone="neutral">Optional activity</Badge></div></article>;
}
