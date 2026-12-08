import { useState } from "react";
import type { ChangeRow } from "@shared/core-types";
import { groupByTurn, STATE_LABEL, type ChangesStore, type TurnGroup } from "@/lib/changesStore";
import { baseName, parentDir } from "@/lib/languages";
import { useStore } from "@/lib/store";
import { ConfirmDialog } from "./Modal";
import { Button, Chip } from "./ui";

type Target = { label: string; target: { ids: string[] } | { turnId: string } };

export function ChangesPanel({ changes, onOpenChange }: { changes: ChangesStore; onOpenChange: (c: ChangeRow) => void }) {
  const st = useStore(changes);
  const [ask, setAsk] = useState<Target | null>(null);
  const groups = groupByTurn(st.rows);
  const undoable = (c: ChangeRow) => c.recoverable && !c.undone && c.state !== "reverted";

  const groupBtn = (g: TurnGroup) => (
    <Button variant="ghost" disabled={!g.pending || !!st.busy} title="Undo every change of this task, all or nothing" onClick={() => setAsk({ label: `all ${g.pending} changes of this task`, target: { turnId: g.turnId } })}>Undo task</Button>
  );

  return (
    <div className="changes" data-testid="changes-panel">
      {st.error && <p className="code-error" role="alert">{st.error}</p>}
      {st.last && (
        <div className="git__problem" data-tone={st.last.tone} role="status" data-testid="undo-result">
          <strong>{st.last.title}</strong>
          {st.last.lines.map((l, i) => <p key={i}>{l}</p>)}
          {!!st.last.conflicts.length && <p>Nothing was overwritten. Open the file, compare it with the change, and resolve it by hand.</p>}
          <Button variant="ghost" onClick={() => changes.dismiss()}>Dismiss</Button>
        </div>
      )}
      {st.notes.length > 0 && (
        <div className="git__warn" data-testid="tracking-notes">
          Not everything could be tracked: {[...new Set(st.notes.map((n) => n.text))].slice(-3).join("; ")}.
        </div>
      )}
      <p className="muted pad">Shell commands are tracked by comparing files before and after. Changes by other programs, your own terminal and files over 256 KiB cannot always be undone.</p>
      {!groups.length && <div className="empty"><h2>No agent changes yet</h2><p>Files the agent edits are recorded here with their original content, so you can inspect and undo them.</p></div>}
      {groups.map((g) => (
        <section key={`${g.sessionId}/${g.turnId}`} className="git__sec">
          <h3>{new Date(g.ts * 1000).toLocaleString()} <span className="muted">{g.changes.length} file change{g.changes.length === 1 ? "" : "s"}</span><span className="grow" />{groupBtn(g)}</h3>
          {g.changes.map((c) => (
            <div key={c.id} className="git__file" data-testid={`change-${c.path}`}>
              <button type="button" className="git__open" onClick={() => onOpenChange(c)} title={c.recoverable ? "Inspect this change" : c.reason}>
                <span className="tree__name">{baseName(c.path)}</span><span className="tree__dim">{parentDir(c.path)}</span>
                <Chip tone={c.state === "changed" ? "warning" : c.state === "undone" || c.state === "reverted" ? undefined : "success"}>{c.recoverable ? STATE_LABEL[c.state] ?? c.state : "Not recoverable"}</Chip>
              </button>
              <span className="tree__acts git__acts">
                <button type="button" disabled={!undoable(c) || !!st.busy} title={undoable(c) ? "Undo this change" : c.reason || "Nothing to undo"} aria-label={`Undo ${c.path}`}
                  onClick={() => setAsk({ label: c.path, target: { ids: [c.id] } })}>↶</button>
              </span>
            </div>
          ))}
        </section>
      ))}
      {ask && (
        <ConfirmDialog title="Undo agent change?" confirmLabel="Undo" onCancel={() => setAsk(null)} onConfirm={() => { const t = ask.target; setAsk(null); void changes.undo(t); }}>
          RBit will restore the original content of {ask.label}, but only if the file is still exactly as the agent left it. If you edited it since, nothing is overwritten and you will see a conflict.
        </ConfirmDialog>
      )}
    </div>
  );
}
