import { useEffect, useRef, type ReactNode } from "react";
import { Button } from "./ui";

/** Confirmation dialog: Esc cancels, focus starts on the safe (cancel) button. */
export function ConfirmDialog({ title, children, confirmLabel, danger, onConfirm, onCancel }: {
  title: string; children: ReactNode; confirmLabel: string; danger?: boolean; onConfirm: () => void; onCancel: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onCancel()}>
      <div className="dialog card" role="alertdialog" aria-modal="true" aria-labelledby="dlg-title">
        <h2 id="dlg-title">{title}</h2>
        <div className="dialog__body">{children}</div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button ref={cancelRef} type="button" className="btn" onClick={onCancel}>Cancel</button>
          <Button variant={danger ? undefined : "primary"} className={danger ? "btn--danger-solid" : ""} onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  );
}
