import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Button({ variant, className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" | "icon" }) {
  const v = variant ? ` btn--${variant}` : "";
  return <button type="button" className={`btn${v} ${className}`} {...rest} />;
}

export function Chip({ tone, children }: { tone?: "success" | "warning" | "danger"; children: ReactNode }) {
  return <span className={`chip${tone ? ` chip--${tone}` : ""}`}>{children}</span>;
}

export function Spinner({ label }: { label?: string }) {
  return <span className="spinner" role="status" aria-label={label ?? "Loading"} />;
}

export function EmptyState({ title, text, action }: { title: string; text: string; action?: ReactNode }) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      <p>{text}</p>
      {action}
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="group">
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
