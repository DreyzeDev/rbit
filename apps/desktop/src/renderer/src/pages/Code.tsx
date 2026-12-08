import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeRow, GitFile } from "@shared/core-types";
import type { CoreClient } from "@/lib/core";
import { EditorStore, isDirty, type Tab } from "@/lib/editorStore";
import { LocalDraftBackup } from "@/lib/draftBackup";
import { TreeStore } from "@/lib/fileTree";
import { GitStore } from "@/lib/gitStore";
import { ChangesStore, groupByTurn } from "@/lib/changesStore";
import { differs, fromChange, fromGit, type DiffContent } from "@/lib/diffModel";
import { baseName } from "@/lib/languages";
import { disposeModel, knownModelPaths } from "@/lib/monaco";
import { errorMessage, useStore } from "@/lib/store";
import { fitPanels } from "@/lib/layout";
import type { SandboxReport } from "@shared/core-types";
import { Button, Spinner } from "@/components/ui";
import { ConfirmDialog } from "@/components/Modal";
import { FileExplorer } from "@/components/FileExplorer";
import { GitPanel } from "@/components/GitPanel";
import { ChangesPanel } from "@/components/ChangesPanel";
import { MonacoEditor } from "@/components/MonacoEditor";
import { DiffView } from "@/components/DiffView";

type DiffSpec = { kind: "git"; path: string; staged: boolean } | { kind: "change"; id: string };
interface DiffTab { spec: DiffSpec; content: DiffContent }

const num = (k: string, d: number) => Number(localStorage.getItem(k)) || d;
const flag = (k: string) => localStorage.getItem(k) !== "0";

export function CodePage({ client, projectId, projectName, active, onDirty }: { client: CoreClient; projectId: string; projectName: string; active: boolean; onDirty: (n: number) => void }) {
  const editor = useMemo(() => new EditorStore(client, new LocalDraftBackup(projectId, localStorage)), [client, projectId]);
  const tree = useMemo(() => new TreeStore(client), [client]);
  const git = useMemo(() => new GitStore(client), [client]);
  const changes = useMemo(() => new ChangesStore(client), [client]);
  const ed = useStore(editor);
  const gs = useStore(git);
  const cs = useStore(changes);

  const [diffs, setDiffs] = useState<DiffTab[]>([]);
  const [activeDiff, setActiveDiff] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [closing, setClosing] = useState<string | null>(null);
  const [confirmOver, setConfirmOver] = useState<string | null>(null);
  const [confirmReload, setConfirmReload] = useState<string | null>(null);
  const [explorerW, setExplorerW] = useState(() => num("code.explorerW", 240));
  const [rightW, setRightW] = useState(() => num("code.rightW", 340));
  const [showExplorer, setShowExplorer] = useState(() => flag("code.explorer"));
  const [showRight, setShowRight] = useState(() => flag("code.right"));
  const [rightTab, setRightTab] = useState<"git" | "changes">(() => (localStorage.getItem("code.rightTab") as "git" | "changes") || "git");
  useEffect(() => { localStorage.setItem("code.explorerW", String(explorerW)); localStorage.setItem("code.rightW", String(rightW)); }, [explorerW, rightW]);
  useEffect(() => { localStorage.setItem("code.explorer", showExplorer ? "1" : "0"); localStorage.setItem("code.right", showRight ? "1" : "0"); localStorage.setItem("code.rightTab", rightTab); }, [showExplorer, showRight, rightTab]);

  // What is drawn adapts to the window; the saved preferences are not changed by a narrow window.
  const body = useRef<HTMLDivElement>(null);
  const [bodyW, setBodyW] = useState(1200);
  useEffect(() => {
    const el = body.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setBodyW(el.clientWidth));
    ro.observe(el);
    setBodyW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const fit = fitPanels(bodyW, explorerW, rightW, showExplorer, showRight);
  const [sandbox, setSandbox] = useState<SandboxReport | null>(null);
  useEffect(() => { client.sandboxReport().then(setSandbox).catch(() => setSandbox(null)); }, [client]);

  const dirtyPaths = ed.tabs.filter(isDirty).map((t) => t.path);
  const dirtySet = useMemo(() => new Set(dirtyPaths), [dirtyPaths.join("\n")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => onDirty(dirtyPaths.length), [dirtyPaths.length, onDirty]);
  useEffect(() => {
    if (!dirtyPaths.length) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirtyPaths.length]);

  const fail = useCallback((m: string) => setToast(m), []);

  // Initial load.
  useEffect(() => { void tree.init(); void git.refresh(); void changes.refresh(); }, [tree, git, changes]);

  const loadDiff = useCallback(async (spec: DiffSpec): Promise<DiffContent> => {
    if (spec.kind === "git") return fromGit(await client.gitDiff(spec.path, spec.staged));
    const d = await client.getChange(spec.id);
    return fromChange(d, d.state === "changed" ? "current" : "after");
  }, [client]);

  // Keep everything fresh while the Code page is visible: poll, and refresh when the window regains focus.
  const refreshAll = useCallback(async () => {
    await Promise.all([git.refresh(), changes.refresh(), editor.syncExternal(), tree.refresh()]);
    setDiffs((cur) => {
      cur.forEach((t) => void loadDiff(t.spec).then((c) => setDiffs((now) => now.map((x) => (x.content.id === t.content.id && differs(x.content, c) ? { ...x, content: c } : x)))).catch(() => undefined));
      return cur;
    });
  }, [git, changes, editor, tree, loadDiff]);
  useEffect(() => {
    if (!active) return;
    void refreshAll();
    const t = setInterval(() => void refreshAll(), 4000);
    const f = () => void refreshAll();
    window.addEventListener("focus", f);
    return () => { clearInterval(t); window.removeEventListener("focus", f); };
  }, [active, refreshAll]);

  const openFile = useCallback((p: string) => { setActiveDiff(null); void editor.open(p); }, [editor]);
  const openDiff = useCallback(async (spec: DiffSpec) => {
    try {
      const content = await loadDiff(spec);
      setDiffs((cur) => (cur.some((d) => d.content.id === content.id) ? cur.map((d) => (d.content.id === content.id ? { spec, content } : d)) : [...cur, { spec, content }]));
      setActiveDiff(content.id);
    } catch (e) { fail(errorMessage(e)); }
  }, [loadDiff, fail]);
  const openGitDiff = (f: GitFile, staged: boolean) => void openDiff({ kind: "git", path: f.path, staged: f.untracked ? false : staged });
  const openChange = (c: ChangeRow) => void openDiff({ kind: "change", id: c.id });

  const closeTab = (path: string) => { if (editor.close(path) === "needs-confirm") setClosing(path); else disposeModel(path); };
  const forceClose = (path: string) => { editor.forceClose(path); disposeModel(path); setClosing(null); };

  const current: Tab | undefined = ed.tabs.find((t) => t.path === ed.active);
  const diff = diffs.find((d) => d.content.id === activeDiff);
  const save = useCallback(async () => { if (current && !activeDiff) await editor.save(current.path); }, [current, activeDiff, editor]);

  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "s") { e.preventDefault(); e.shiftKey ? void editor.saveAll() : void save(); }
      else if (k === "w" && ed.active && !activeDiff) { e.preventDefault(); closeTab(ed.active); }
      else if (k === "p" && !e.shiftKey) { e.preventDefault(); setShowExplorer(true); setTimeout(() => document.getElementById("explorer-search")?.focus(), 0); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const onRenamed = (from: string, to: string) => {
    knownModelPaths().filter((p) => p === from || p.startsWith(`${from}/`)).forEach(disposeModel);
    editor.renamed(from, to);
  };

  const drag = (set: (n: number) => void, start: number, dir: 1 | -1) => (e: React.MouseEvent) => {
    e.preventDefault();
    const x0 = e.clientX;
    const move = (m: MouseEvent) => set(Math.max(160, Math.min(640, start + dir * (m.clientX - x0))));
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  const gitCount = gs.status?.files.length ?? 0;
  const pending = groupByTurn(cs.rows).reduce((n, g) => n + g.pending, 0);

  return (
    <div className="code" data-testid="code-page" hidden={!active}>
      <div className="code__bar">
        <strong>{projectName}</strong>
        {sandbox && <span title={sandbox.detail} data-testid="sandbox-state" data-state={sandbox.state} className={`chip chip--${sandbox.state === "sandboxed" ? "success" : "warning"}`}>{sandbox.label}</span>}
        <span className="grow" />
        <Button variant="ghost" aria-pressed={showExplorer} onClick={() => setShowExplorer((v) => !v)} title="Toggle explorer">Explorer</Button>
        <Button variant="ghost" aria-pressed={showRight} onClick={() => setShowRight((v) => !v)} title="Toggle Git and agent changes">Git &amp; Changes</Button>
      </div>
      <div className="code__body" ref={body}>
        {fit.showExplorer && <>
          <aside className="code__side" style={{ width: fit.explorer }}>
            <FileExplorer client={client} tree={tree} git={gs.status} activePath={ed.active} dirty={dirtySet} onOpen={openFile} onRenamed={onRenamed}
              onRemoved={(p) => editor.removed(p)} onError={fail} />
          </aside>
          <div className="code__grip" onMouseDown={drag(setExplorerW, explorerW, 1)} role="separator" aria-orientation="vertical" />
        </>}
        <section className="code__center">
          <div className="tabs" role="tablist">
            {ed.tabs.map((t) => (
              <div key={t.path} className="tab" role="tab" aria-selected={!activeDiff && ed.active === t.path} data-testid={`tab-${t.path}`}>
                <button type="button" onClick={() => { setActiveDiff(null); editor.activate(t.path); }} title={t.path}>{baseName(t.path)}{t.external === "deleted" ? " (deleted)" : ""}</button>
                {isDirty(t) && <span className="dot" title="Unsaved changes" data-testid={`dirty-${t.path}`} />}
                <button type="button" className="tab__x" aria-label={`Close ${t.path}`} onClick={() => closeTab(t.path)}>×</button>
              </div>
            ))}
            {diffs.map((d) => (
              <div key={d.content.id} className="tab tab--diff" role="tab" aria-selected={activeDiff === d.content.id} data-testid={`tab-${d.content.id}`}>
                <button type="button" onClick={() => setActiveDiff(d.content.id)} title={d.content.title}>⇄ {d.content.title}</button>
                <button type="button" className="tab__x" aria-label={`Close ${d.content.title}`} onClick={() => { setDiffs((c) => c.filter((x) => x !== d)); if (activeDiff === d.content.id) setActiveDiff(null); }}>×</button>
              </div>
            ))}
          </div>
          <div className="code__stage">
            {diff ? <DiffView diff={diff.content} /> : current ? (
              <EditorTab key={current.path} tab={current} editor={editor} onOverwrite={() => setConfirmOver(current.path)} onReload={() => setConfirmReload(current.path)} />
            ) : (
              <div className="empty"><h2>No file open</h2><p>Pick a file in the explorer (Ctrl/Cmd+P searches by name), or open a change from the Git panel to see its diff.</p></div>
            )}
          </div>
        </section>
        {fit.showRight && <>
          <div className="code__grip" onMouseDown={drag(setRightW, rightW, -1)} role="separator" aria-orientation="vertical" />
          <aside className="code__side" style={{ width: fit.right }}>
            <div className="seg">
              <button type="button" aria-pressed={rightTab === "git"} onClick={() => setRightTab("git")}>Git{gitCount ? ` (${gitCount})` : ""}</button>
              <button type="button" aria-pressed={rightTab === "changes"} onClick={() => setRightTab("changes")}>Agent changes{pending ? ` (${pending})` : ""}</button>
            </div>
            {rightTab === "git" ? <GitPanel git={git} onOpenDiff={openGitDiff} /> : <ChangesPanel changes={changes} onOpenChange={openChange} />}
          </aside>
        </>}
      </div>
      {toast && <div className="toast" role="alert" onClick={() => setToast(null)}>{toast} <span className="muted">(click to dismiss)</span></div>}
      {closing && (
        <div className="scrim"><div className="dialog card" role="alertdialog" aria-modal="true" aria-label="Unsaved changes">
          <h2>Save changes to {baseName(closing)}?</h2>
          <div className="dialog__body">Your changes will be lost if you do not save them.</div>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button type="button" className="btn" onClick={() => setClosing(null)}>Cancel</button>
            <button type="button" className="btn btn--danger-solid" onClick={() => forceClose(closing)}>Discard</button>
            <Button variant="primary" onClick={() => void editor.save(closing).then((ok) => ok && forceClose(closing))}>Save</Button>
          </div>
        </div></div>
      )}
      {confirmOver && (
        <ConfirmDialog title="Overwrite the file on disk?" confirmLabel="Overwrite" danger onCancel={() => setConfirmOver(null)} onConfirm={() => { const p = confirmOver; setConfirmOver(null); void editor.overwrite(p); }}>
          The file changed on disk after you opened it. Saving now replaces that version with yours.
        </ConfirmDialog>
      )}
      {confirmReload && (
        <ConfirmDialog title="Discard your edits and reload?" confirmLabel="Reload" danger onCancel={() => setConfirmReload(null)} onConfirm={() => { const p = confirmReload; setConfirmReload(null); void editor.reload(p); }}>
          Your unsaved edits to {baseName(confirmReload)} will be replaced by the version on disk.
        </ConfirmDialog>
      )}
    </div>
  );
}

function EditorTab({ tab, editor, onOverwrite, onReload }: { tab: Tab; editor: EditorStore; onOverwrite: () => void; onReload: () => void }) {
  if (tab.status === "loading") return <div className="empty"><Spinner label="Opening file" /></div>;
  if (tab.status === "error") return <div className="empty"><h2>Cannot open {baseName(tab.path)}</h2><p>{tab.error}</p></div>;
  return (
    <div className="editor-wrap">
      {!tab.editable && <div className="banner">Read-only: {tab.readOnlyReason ?? "this file cannot be edited here"}</div>}
      {(tab.conflict || tab.external === "changed") && (
        <div className="banner banner--warn" role="alert" data-testid="conflict-banner">
          This file changed on disk while you have unsaved edits.
          <Button variant="ghost" onClick={onReload}>Reload from disk</Button>
          <Button variant="ghost" onClick={onOverwrite}>Overwrite…</Button>
        </div>
      )}
      {tab.external === "deleted" && <div className="banner banner--warn" role="alert">This file was deleted on disk. Saving will not recreate it silently; copy your text if you need it.</div>}
      {tab.saveError && <div className="banner banner--warn" role="alert">{tab.saveError}</div>}
      {tab.restored === "applied" && <div className="banner" data-testid="restored-banner">Unsaved edits from before the app closed were brought back. Nothing is saved until you save.<Button variant="ghost" onClick={() => editor.discardBackup(tab.path)}>Dismiss</Button></div>}
      {tab.restored === "stale" && (
        <div className="banner banner--warn" role="alert" data-testid="stale-backup-banner">
          You had unsaved edits to this file before the app closed, but the file changed on disk since.
          <Button variant="ghost" onClick={() => editor.applyBackup(tab.path)}>Bring them back as edits</Button>
          <Button variant="ghost" onClick={() => editor.discardBackup(tab.path)}>Discard them</Button>
        </div>
      )}
      <MonacoEditor path={tab.path} text={tab.draft} readOnly={!tab.editable} revision={tab.sha ?? ""} onChange={(t) => editor.setDraft(tab.path, t)} onSave={() => void editor.save(tab.path)} />
    </div>
  );
}
