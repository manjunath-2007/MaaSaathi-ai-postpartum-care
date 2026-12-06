import { ArrowUpRight, ClipboardCheck } from 'lucide-react';
import { Badge } from './ui';
import type { HandoffCase } from '../integrations/api/contracts';

export function CaseCard({ item }: { item: HandoffCase }) {
  return <article className="case-card"><span className="case-card__icon"><ClipboardCheck size={19} /></span><div><h3>{item.motherReference}</h3><p>{item.reason} · Created {item.createdAt}</p></div><div className="case-card__side"><Badge tone={item.priority === 'urgent' ? 'danger' : 'rose'}>{item.priority}</Badge><a className="button button--ghost" href={`/care-team/case/${item.id}`}>Open <ArrowUpRight size={15} /></a></div></article>;
}
