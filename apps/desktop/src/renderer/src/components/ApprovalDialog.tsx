import { useEffect, useRef } from "react";
import type { ApprovalState } from "@/lib/turn";

/** Core's confirmation for a shell command. It denies on its own after 180 s; Esc and the scrim deny too. */
export function ApprovalDialog({ approval, onAnswer }: { approval: ApprovalState; onAnswer: (approved: boolean, always: boolean) => void }) {
  const deny = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    deny.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onAnswer(false, false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [approval.id, onAnswer]);
  return (
    <div className="scrim">
      <div className="dialog card dialog--wide" role="alertdialog" aria-modal="true" aria-labelledby="appr-title">
        <h2 id="appr-title">Allow the agent to run this {approval.tool === "bash" ? "command" : approval.tool}?</h2>
        {approval.destructive && <div className="banner banner--danger" style={{ marginBottom: 12 }}>This command looks destructive. Read it carefully.</div>}
        <pre className="approval__cmd">{approval.input}</pre>
        <p className="dialog__body">It runs inside the RBit sandbox when one is available. If you do not answer, it is denied after 3 minutes.</p>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button ref={deny} type="button" className="btn" onClick={() => onAnswer(false, false)}>Deny</button>
          <button type="button" className="btn" onClick={() => onAnswer(true, true)} title="Allow commands starting with the same two words for the rest of this task">Always allow similar</button>
          <button type="button" className="btn btn--primary" onClick={() => onAnswer(true, false)}>Allow once</button>
        </div>
      </div>
    </div>
  );
}
