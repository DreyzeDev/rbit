import { useEffect, useRef, useState } from "react";
import type { SessionSummary } from "@shared/core-types";
import { Button, Chip, EmptyState, Spinner } from "@/components/ui";
import { ConfirmDialog } from "@/components/Modal";
import { IconPlus, IconTrash } from "@/components/Icons";
import { formatTokens, relativeTime } from "@/lib/format";

interface Props {
  projectName: string | null;
  coreReady: boolean;
  sessions: SessionSummary[] | null;
  error: string | null;
  query: string;
  archived: boolean;
  focusSearch: number; // bumps when Ctrl/Cmd+K is pressed
  onQuery: (q: string) => void;
  onArchived: (v: boolean) => void;
  onOpen: (id: string) => void;
  onCreate: () => void;
  onRename: (id: string, title: string) => void;
  onArchive: (id: string, archived: boolean) => void;
  onDelete: (id: string) => void;
}

function Row({ s, onOpen, onRename, onArchive, onAskDelete }: { s: SessionSummary; onOpen: () => void; onRename: (t: string) => void; onArchive: () => void; onAskDelete: () => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(s.title);
  const commit = () => {
    setEditing(false);
    const t = draft.trim();
    if (t && t !== s.title) onRename(t);
    else setDraft(s.title);
  };
  return (
    <div className="card session" data-archived={s.archived}>
      <div style={{ flex: 1, minWidth: 0 }}>
        {editing ? (
          <input className="input" style={{ width: "100%" }} autoFocus value={draft} maxLength={80} aria-label="Session title"
            onChange={(e) => setDraft(e.target.value)} onBlur={commit}
            onKeyDown={(e) => { if (e.key === "Enter") commit(); if (e.key === "Escape") { setEditing(false); setDraft(s.title); } }} />
        ) : (
          <button type="button" className="session__main" style={{ width: "100%" }} onClick={onOpen}>
            <div className="session__title">{s.title}</div>
            <div className="session__preview">{s.snippet || s.preview || "No messages yet"}</div>
            <div className="session__meta">
              <span>{relativeTime(s.updated_at)}</span>
              <span>{s.messages} messages</span>
              {s.tokens > 0 && <span>{formatTokens(s.tokens)} tokens</span>}
              {s.archived && <Chip>Archived</Chip>}
            </div>
          </button>
        )}
      </div>
      <Button onClick={() => { setDraft(s.title); setEditing(true); }}>Rename</Button>
      <Button onClick={onArchive}>{s.archived ? "Restore" : "Archive"}</Button>
      <Button variant="icon" aria-label={`Delete ${s.title}`} onClick={onAskDelete}><IconTrash /></Button>
    </div>
  );
}

export function SessionsPage(p: Props) {
  const searchRef = useRef<HTMLInputElement>(null);
  const [toDelete, setToDelete] = useState<SessionSummary | null>(null);
  useEffect(() => { if (p.focusSearch) searchRef.current?.focus(); }, [p.focusSearch]);

  if (!p.projectName) {
    return <div className="page"><h1>Sessions</h1><EmptyState title="No project selected" text="Open a project first — sessions belong to a project." /></div>;
  }
  return (
    <div className="page">
      <div className="row row--between" style={{ marginBottom: 8 }}>
        <h1>Sessions</h1>
        <Button variant="primary" disabled={!p.coreReady} onClick={p.onCreate}><IconPlus /> New session</Button>
      </div>
      <p className="page__lead">History of <strong>{p.projectName}</strong>, saved by RBit core on disk and restored after a restart.</p>
      <div className="toolbar">
        <input ref={searchRef} className="input" type="search" placeholder="Search sessions (title and messages)" aria-label="Search sessions" value={p.query} onChange={(e) => p.onQuery(e.target.value)} />
        <label className="check"><input type="checkbox" checked={p.archived} onChange={(e) => p.onArchived(e.target.checked)} /> Show archived</label>
      </div>
      {p.error && <div className="banner banner--danger" role="alert" style={{ marginBottom: 12 }}>{p.error}</div>}
      {!p.coreReady || p.sessions === null ? (
        <div className="empty"><Spinner /></div>
      ) : p.sessions.length === 0 ? (
        p.query ? <EmptyState title="Nothing found" text={`No sessions match “${p.query}”.`} />
          : <EmptyState title="No sessions yet" text="Create a session to start a conversation in this project." action={<Button variant="primary" onClick={p.onCreate}><IconPlus /> New session</Button>} />
      ) : (
        <div className="list">
          {p.sessions.map((s) => (
            <Row key={s.id} s={s} onOpen={() => p.onOpen(s.id)} onRename={(t) => p.onRename(s.id, t)} onArchive={() => p.onArchive(s.id, !s.archived)} onAskDelete={() => setToDelete(s)} />
          ))}
        </div>
      )}
      {toDelete && (
        <ConfirmDialog title="Delete session?" confirmLabel="Delete" danger onCancel={() => setToDelete(null)} onConfirm={() => { p.onDelete(toDelete.id); setToDelete(null); }}>
          “{toDelete.title}” and its {toDelete.messages} messages will be permanently deleted. This cannot be undone. Archive it instead to keep it.
        </ConfirmDialog>
      )}
    </div>
  );
}
