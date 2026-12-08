import { useEffect, useMemo, useState } from "react";
import type { GitStatus, SearchResponse } from "@shared/core-types";
import type { CoreClient } from "@/lib/core";
import { decorations, kindLetter, type TreeStore } from "@/lib/fileTree";
import { useStore, errorMessage } from "@/lib/store";
import { baseName, joinPath, parentDir } from "@/lib/languages";
import { ConfirmDialog } from "./Modal";
import { PromptDialog } from "./PromptDialog";
import { Button } from "./ui";

type Dlg = { kind: "new"; type: "file" | "dir"; dir: string } | { kind: "rename"; path: string } | { kind: "delete"; path: string; dir: boolean };

export function FileExplorer({ client, tree, git, activePath, dirty, onOpen, onRenamed, onRemoved, onError }: {
  client: CoreClient; tree: TreeStore; git: GitStatus | null; activePath: string | null; dirty: Set<string>;
  onOpen: (path: string) => void; onRenamed: (from: string, to: string) => void; onRemoved: (path: string) => void; onError: (m: string) => void;
}) {
  const st = useStore(tree);
  const rows = useMemo(() => tree.rows(), [tree, st]);
  const deco = useMemo(() => decorations(git?.files ?? []), [git]);
  const [selected, setSelected] = useState<string>("");
  const [selIsDir, setSelIsDir] = useState(true);
  const [dlg, setDlg] = useState<Dlg | null>(null);
  const [dlgError, setDlgError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<SearchResponse | null>(null);

  useEffect(() => {
    if (!q.trim()) { setFound(null); return; }
    const t = setTimeout(() => client.searchFiles(q.trim()).then(setFound).catch((e) => onError(errorMessage(e))), 200);
    return () => clearTimeout(t);
  }, [q, client, onError]);

  const targetDir = selected ? (selIsDir ? selected : parentDir(selected)) : "";
  const submit = async (value: string) => {
    if (!dlg) return;
    setDlgError(null);
    try {
      if (dlg.kind === "new") {
        const p = joinPath(dlg.dir, value);
        await client.createEntry(p, dlg.type);
        await tree.reveal(p);
        if (dlg.type === "file") onOpen(p);
      } else if (dlg.kind === "rename") {
        const to = joinPath(parentDir(dlg.path), value);
        await client.renameEntry(dlg.path, to);
        onRenamed(dlg.path, to);
      }
      setDlg(null);
      await tree.refresh();
    } catch (e) { setDlgError(errorMessage(e)); }
  };
  const doDelete = async () => {
    if (dlg?.kind !== "delete") return;
    const p = dlg.path;
    setDlg(null);
    try { await client.deleteEntry(p); onRemoved(p); await tree.refresh(); } catch (e) { onError(errorMessage(e)); }
  };

  return (
    <div className="explorer" data-testid="explorer">
      <div className="explorer__bar">
        <input className="input" placeholder="Search files…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search files by name" id="explorer-search" />
        <Button variant="ghost" title="New file" aria-label="New file" onClick={() => setDlg({ kind: "new", type: "file", dir: targetDir })}>＋</Button>
        <Button variant="ghost" title="New folder" aria-label="New folder" onClick={() => setDlg({ kind: "new", type: "dir", dir: targetDir })}>▤</Button>
        <Button variant="ghost" title="Refresh" aria-label="Refresh explorer" onClick={() => void tree.refresh()}>⟳</Button>
      </div>
      <div className="explorer__list" role="tree">
        {found ? (
          <>
            {found.results.map((r) => <button key={r.path} type="button" className="tree__row" onClick={() => { setQ(""); onOpen(r.path); void tree.reveal(r.path); }} title={r.path}><span className="tree__name">{r.name}</span><span className="tree__dim">{parentDir(r.path)}</span></button>)}
            {!found.results.length && <p className="muted pad">No file matches “{q}”.</p>}
            {found.truncated && <p className="muted pad">Showing the first matches only.</p>}
          </>
        ) : rows.map((r) => {
          if (r.kind === "note") return <div key={r.key} className="tree__note" data-tone={r.tone} style={{ paddingLeft: 8 + r.depth * 14 }}>{r.text}</div>;
          const e = r.entry;
          const g = deco.file.get(e.path);
          const isDir = e.type === "dir";
          return (
            <div key={e.path} className="tree__row" role="treeitem" aria-expanded={isDir ? r.expanded : undefined} data-active={activePath === e.path} data-selected={selected === e.path} data-testid={`tree-${e.path}`}
              style={{ paddingLeft: 8 + r.depth * 14 }} title={e.outside ? "Link that leads outside the project" : e.protected ? "Protected file: never read or written" : e.path}>
              <button type="button" className="tree__main" disabled={e.outside || (e.protected && !isDir)}
                onClick={() => { setSelected(e.path); setSelIsDir(isDir); isDir ? void tree.toggle(e.path) : onOpen(e.path); }}>
                <span className="tree__icon" aria-hidden="true">{isDir ? (r.expanded ? "▾" : "▸") : fileGlyph(e.name)}</span>
                <span className="tree__name" data-heavy={e.heavy}>{e.name}{e.symlink ? " ↗" : ""}</span>
                {r.loading && <span className="spinner" />}
              </button>
              {!isDir && dirty.has(e.path) && <span className="dot" title="Unsaved changes" />}
              {g && <span className="gitmark" data-kind={g.kind} title={g.kind}>{kindLetter(g)}</span>}
              {isDir && deco.dirs.has(e.path) && !r.expanded && <span className="dot dot--git" title="Contains changes" />}
              {!e.outside && <span className="tree__acts">
                <button type="button" title="Rename" aria-label={`Rename ${e.name}`} onClick={() => setDlg({ kind: "rename", path: e.path })}>✎</button>
                <button type="button" title="Delete" aria-label={`Delete ${e.name}`} onClick={() => setDlg({ kind: "delete", path: e.path, dir: isDir })}>🗑</button>
              </span>}
            </div>
          );
        })}
        {!found && st.dirs[""]?.loading && !rows.length && <p className="muted pad"><span className="spinner" /> Loading…</p>}
      </div>
      {dlg && dlg.kind !== "delete" && (
        <PromptDialog title={dlg.kind === "rename" ? "Rename" : dlg.type === "dir" ? "New folder" : "New file"} label={dlg.kind === "rename" ? "New name" : `Name (in ${dlg.dir || "project root"})`}
          initial={dlg.kind === "rename" ? baseName(dlg.path) : ""} confirmLabel={dlg.kind === "rename" ? "Rename" : "Create"} error={dlgError} onSubmit={(v) => void submit(v)} onCancel={() => { setDlg(null); setDlgError(null); }} />
      )}
      {dlg?.kind === "delete" && (
        <ConfirmDialog title={`Delete ${baseName(dlg.path)}?`} confirmLabel="Delete" danger onConfirm={() => void doDelete()} onCancel={() => setDlg(null)}>
          {dlg.dir ? "This folder and everything in it will be deleted from disk." : "This file will be deleted from disk."} It does not go to the trash and cannot be undone from here.
        </ConfirmDialog>
      )}
    </div>
  );
}

function fileGlyph(name: string): string {
  const ext = name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
  return ({ py: "🐍", ts: "◩", tsx: "◩", js: "◨", jsx: "◨", json: "{}", md: "¶", css: "#", html: "<>", yml: "≡", yaml: "≡", toml: "≡", sh: "$", rs: "⚙", go: "⚙" } as Record<string, string>)[ext] ?? "·";
}
