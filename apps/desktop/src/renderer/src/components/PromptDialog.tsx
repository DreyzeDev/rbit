import { useEffect, useRef, useState } from "react";
import { Button } from "./ui";

/** Asks for one line of text (a file name). Esc cancels; Enter confirms. */
export function PromptDialog({ title, label, initial = "", confirmLabel, error, onSubmit, onCancel }: {
  title: string; label: string; initial?: string; confirmLabel: string; error?: string | null; onSubmit: (value: string) => void; onCancel: () => void;
}) {
  const [value, setValue] = useState(initial);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); input.current?.select(); }, []);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onCancel()}>
      <form className="dialog card" role="dialog" aria-modal="true" aria-label={title} onSubmit={(e) => { e.preventDefault(); if (value.trim()) onSubmit(value.trim()); }}
        onKeyDown={(e) => e.key === "Escape" && onCancel()}>
        <h2>{title}</h2>
        <label className="dialog__body">{label}
          <input ref={input} className="input" value={value} onChange={(e) => setValue(e.target.value)} spellCheck={false} aria-label={label} />
        </label>
        {error && <p className="code-error" role="alert">{error}</p>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onCancel}>Cancel</button>
          <Button variant="primary" type="submit" disabled={!value.trim()}>{confirmLabel}</Button>
        </div>
      </form>
    </div>
  );
}
