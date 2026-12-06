import type { ReactNode, ButtonHTMLAttributes, InputHTMLAttributes, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react';
import { ArrowUpRight, Check, CircleAlert, FileText, LockKeyhole, Sparkles } from 'lucide-react';

export function Button({ children, variant = 'primary', icon, className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; icon?: ReactNode }) {
  return <button className={`button button--${variant} ${className}`} {...props}>{children}{icon && <span className="button__icon">{icon}</span>}</button>;
}

export function LinkButton({ children, href, variant = 'secondary', icon = <ArrowUpRight size={17} />, className = '' }: { children: ReactNode; href: string; variant?: 'primary' | 'secondary' | 'ghost'; icon?: ReactNode; className?: string }) {
  return <a className={`button button--${variant} ${className}`} href={href}>{children}<span className="button__icon">{icon}</span></a>;
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'rose' | 'success' | 'danger' | 'peach' }) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

export function Notice({ children, tone = 'info', icon }: { children: ReactNode; tone?: 'info' | 'warning' | 'danger' | 'success'; icon?: ReactNode }) {
  return <div className={`notice notice--${tone}`} role={tone === 'danger' ? 'alert' : undefined}>{icon ?? <Sparkles size={17} />}<span>{children}</span></div>;
}

export function Field({ label, hint, error, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string }) {
  return <label className="field"><span className="field__label">{label}</span><input {...props} />{hint && <span className="field__hint">{hint}</span>}{error && <span className="field__error">{error}</span>}</label>;
}

export function SelectField({ label, hint, children, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { label: string; hint?: string }) {
  return <label className="field"><span className="field__label">{label}</span><select {...props}>{children}</select>{hint && <span className="field__hint">{hint}</span>}</label>;
}

export function TextareaField({ label, hint, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; hint?: string }) {
  return <label className="field"><span className="field__label">{label}</span><textarea {...props} />{hint && <span className="field__hint">{hint}</span>}</label>;
}

export function Checkbox({ label, description, checked, onChange, disabled = false }: { label: string; description?: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return <label className="checkbox"><input type="checkbox" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} /><span className="checkbox__box"><Check size={14} /></span><span><strong>{label}</strong>{description && <small>{description}</small>}</span></label>;
}

export function SectionHeading({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description?: string; action?: ReactNode }) {
  return <div className="section-heading"><div>{eyebrow && <p className="eyebrow eyebrow--text">{eyebrow}</p>}<h2>{title}</h2>{description && <p>{description}</p>}</div>{action && <div className="section-heading__action">{action}</div>}</div>;
}

export function ActionCard({ icon, title, description, href, tone = 'white' }: { icon: ReactNode; title: string; description: string; href: string; tone?: 'white' | 'wash' | 'peach' }) {
  return <a className={`action-card action-card--${tone}`} href={href}><span className="action-card__icon">{icon}</span><span className="action-card__content"><strong>{title}</strong><span>{description}</span></span><ArrowUpRight className="action-card__arrow" size={20} /></a>;
}

export function FeatureCard({ index, icon, title, description }: { index: string; icon: ReactNode; title: string; description: string }) {
  return <article className="feature-card"><div className="feature-card__top"><span className="feature-card__index">{index}</span><span className="feature-card__icon">{icon}</span></div><h3>{title}</h3><p>{description}</p></article>;
}

export function EmptyStateCard({ icon = <FileText size={24} />, title, description, action }: { icon?: ReactNode; title: string; description: string; action?: ReactNode }) {
  return <div className="empty-card"><span className="empty-card__icon">{icon}</span><div><h3>{title}</h3><p>{description}</p>{action && <div className="empty-card__action">{action}</div>}</div></div>;
}

export function PrivacyStrip() {
  return <div className="privacy-strip"><div><LockKeyhole size={18} /><span><strong>Consent-led</strong><small>You choose what is shared.</small></span></div><div><FileText size={18} /><span><strong>Reports optional</strong><small>Support does not require uploads.</small></span></div><div><CircleAlert size={18} /><span><strong>Urgent help is separate</strong><small>MaaSaathi is not an emergency service.</small></span></div></div>;
}

export function BackLink({ href = '/' }: { href?: string }) {
  return <a className="back-link" href={href}>← Back</a>;
}
