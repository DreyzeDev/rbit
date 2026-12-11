import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui";
import { IconFolder, IconPin, IconPlus, IconSettings, IconSidebar } from "@/components/Icons";
import { ProjectsPage } from "@/pages/Projects";
import { SessionsPage } from "@/pages/Sessions";
import { HomePage } from "@/pages/Home";
import { Workspace } from "@/pages/Workspace";
import { SettingsPage } from "@/pages/Settings";
// xterm.js is large and only needed once the terminal is opened.
const CodePage = lazy(() => import("@/pages/Code").then((m) => ({ default: m.CodePage })));
const TerminalDock = lazy(() => import("@/components/TerminalDock").then((m) => ({ default: m.TerminalDock })));
import { useTheme } from "@/lib/theme";
import { useProjects, useSidecar } from "@/lib/useProjects";
import { useSessions } from "@/lib/useSessions";
import { useCoreInfo } from "@/lib/useCoreInfo";
import { useAllTurns } from "@/lib/useTurns";
import { turnStore } from "@/lib/turnStore";
import type { SendPayload } from "@/components/Composer";

type Page = "home" | "projects" | "sessions" | "session" | "settings" | "code";
const LS_PROJECT = "active.project";
const LS_SESSION = "active.session";

export function App() {
  const [page, setPage] = useState<Page>("home");
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sidebar.collapsed") === "1");
  const [activeId, setActiveId] = useState<string | null>(() => localStorage.getItem(LS_PROJECT));
  const [sessionId, setSessionId] = useState<string | null>(() => localStorage.getItem(LS_SESSION));
  const [query, setQuery] = useState("");
  const [archived, setArchived] = useState(false);
  const [tick, setTick] = useState(0);
  const [focusSearch, setFocusSearch] = useState(0);
  const [termOpen, setTermOpen] = useState(false);
  const [termHeight, setTermHeight] = useState(() => Number(localStorage.getItem("terminal.height")) || 280);
  const [codeSeen, setCodeSeen] = useState(false);
  const codeDirty = useRef(0);
  const onCodeDirty = useCallback((n: number) => { codeDirty.current = n; }, []);
  const sessionRestored = useRef(false);
  const { pref, setPref } = useTheme();
  const store = useProjects();
  const { status, retry } = useSidecar(activeId);
  const ready = status?.state === "ready";
  const activeProject = useMemo(() => store.projects?.find((p) => p.id === activeId) ?? null, [store.projects, activeId]);

  // Restore after restart: drop a saved project that no longer exists, otherwise reopen its last session.
  useEffect(() => {
    if (store.projects === null) return;
    if (activeId && !activeProject) {
      setActiveId(null);
      setSessionId(null);
    } else if (activeProject && page === "home" && sessionId && !sessionRestored.current) {
      setPage("session");
    }
    sessionRestored.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store.projects]);

  useEffect(() => localStorage.setItem("terminal.height", String(termHeight)), [termHeight]);
  useEffect(() => localStorage.setItem("sidebar.collapsed", collapsed ? "1" : "0"), [collapsed]);
  useEffect(() => { activeId ? localStorage.setItem(LS_PROJECT, activeId) : localStorage.removeItem(LS_PROJECT); }, [activeId]);
  useEffect(() => { sessionId ? localStorage.setItem(LS_SESSION, sessionId) : localStorage.removeItem(LS_SESSION); }, [sessionId]);

  const list = useSessions(activeId, ready, { query, archived, tick });
  const recent = useSessions(activeId, ready, { query: "", archived: false, tick });
  const client = list.client;
  const info = useCoreInfo(client);
  const running = useAllTurns().filter((t) => t.phase === "running");
  const projectBusy = running.some((t) => t.projectId === activeId);

  const bump = useCallback(() => setTick((t) => t + 1), []);
  // A turn whose stream went silent must end in an error, never stay "running" forever.
  useEffect(() => {
    const t = setInterval(() => { if (turnStore.checkStalled().length) bump(); }, 10_000);
    return () => clearInterval(t);
  }, []);
  const [coreNote, setCoreNote] = useState<string | null>(null);
  useEffect(() => {
    if (status?.crashed && status.state === "starting") setCoreNote("The RBit core stopped unexpectedly and is restarting. A task that was running was interrupted and is not resumed automatically.");
    else if (status?.crashed && status.state === "ready") setCoreNote("The RBit core was restarted after it stopped unexpectedly. Your saved sessions and files are intact; a task that was running was interrupted: check the session before running it again.");
    else if (status?.crashed && status.state === "failed") setCoreNote(`The RBit core keeps stopping and was not restarted again. ${status.error ?? ""}`);
  }, [status]);
  const openProject = useCallback((id: string) => {
    if (id !== activeId && codeDirty.current > 0 && !window.confirm("You have unsaved changes in the editor. Switch project and lose them?")) return;
    if (id !== activeId) { setSessionId(null); setCodeSeen(false); codeDirty.current = 0; }
    setActiveId(id);
    setPage("home");
    void store.touch(id);
  }, [activeId, store]);
  const openSession = (id: string) => { setSessionId(id); setPage("session"); };
  const newChat = useCallback(() => { setSessionId(null); setPage("home"); }, []);
  const startFromHome = useCallback(async (p: SendPayload) => {
    if (!client || !activeId) return;
    try {
      const created = await client.createSession();
      setSessionId(created.id);
      setPage("session");
      await turnStore.start(activeId, client, { prompt: p.prompt, session_id: created.id, model: p.model, agent: p.agent, effort: p.effort, attachments: p.attachments });
      bump();
    } catch (e) {
      alert(e instanceof Error ? e.message : String(e));
    }
  }, [client, activeId]);
  const createSession = useCallback(async () => {
    if (!client) return;
    try {
      const s = await client.createSession();
      bump();
      openSession(s.id);
    } catch (e) {
      alert(e instanceof Error ? e.message : String(e));
    }
  }, [client]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "b") { e.preventDefault(); setCollapsed((c) => !c); }
      else if (e.key === ",") { e.preventDefault(); setPage("settings"); }
      else if (k === "k") { e.preventDefault(); setPage("sessions"); setFocusSearch((n) => n + 1); }
      else if (k === "n" && !e.shiftKey) { e.preventDefault(); newChat(); }
      else if (k === "e" && e.shiftKey) { e.preventDefault(); setPage("code"); setCodeSeen(true); }
      else if (e.key === "`") { e.preventDefault(); setTermOpen((o) => !o); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newChat]);

  const pinned = (store.projects ?? []).filter((p) => p.pinned);
  const nav = (id: Page, label: string, icon: JSX.Element, title = label) => (
    <button type="button" className="nav__item" aria-current={page === id || (id === "sessions" && page === "session") ? "page" : undefined} onClick={() => { setPage(id); if (id === "code") setCodeSeen(true); }} title={title}>
      {icon} <span className="nav__label">{label}</span>
    </button>
  );

  return (
    <div className="shell" data-collapsed={collapsed} data-mac={window.rbit.platform === "darwin"}>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="sidebar__top">
          <span className="brand">RBit</span>
          <Button variant="icon" className="btn--ghost" aria-label="Toggle sidebar (Ctrl/Cmd+B)" title="Toggle sidebar (Ctrl/Cmd+B)" onClick={() => setCollapsed((c) => !c)}><IconSidebar /></Button>
        </div>
        <nav className="nav">
          <button type="button" className="nav__item" aria-current={page === "home" ? "page" : undefined} onClick={newChat} title="New chat (Ctrl/Cmd+N)">
            <IconPlus /> <span className="nav__label">New Chat</span>
          </button>
          {nav("projects", "Projects", <IconFolder />)}
          {activeProject && nav("code", "Code", <IconCode />, "Files, editor, Git and agent changes (Ctrl/Cmd+Shift+E)")}
          {nav("sessions", "Sessions", <IconSearchLike />, "Sessions and search (Ctrl/Cmd+K)")}
          {activeProject && ready && (
            <button type="button" className="nav__item" aria-pressed={termOpen} onClick={() => setTermOpen((o) => !o)} title="Terminal (Ctrl/Cmd+`)">
              <IconTerminal /> <span className="nav__label">Terminal</span>
            </button>
          )}
        </nav>
        {running.length > 0 && (
          <>
            <div className="sidebar__section">Running</div>
            <div className="nav">
              {running.map((t) => (
                <button key={t.key} type="button" className="nav__item" onClick={() => { setActiveId(t.projectId); setSessionId(t.sessionId ?? null); setPage("session"); }} title={t.prompt}>
                  <span className="spinner" /> <span className="nav__label" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{t.prompt}</span>
                </button>
              ))}
            </div>
          </>
        )}
        {activeProject && (recent.sessions?.length ?? 0) > 0 && (
          <>
            <div className="sidebar__section">Recent</div>
            <div className="nav">
              {recent.sessions!.slice(0, 6).map((s) => (
                <button key={s.id} type="button" className="nav__item" aria-current={page === "session" && sessionId === s.id ? "page" : undefined} onClick={() => openSession(s.id)} title={s.title}>
                  <span className="nav__label" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{s.title}</span>
                </button>
              ))}
            </div>
          </>
        )}
        <div className="sidebar__section">Pinned</div>
        <div className="sidebar__grow nav">
          {pinned.map((p) => (
            <button key={p.id} type="button" className="nav__item" onClick={() => openProject(p.id)} title={p.path}>
              <IconPin /> <span className="nav__label">{p.name}</span>
            </button>
          ))}
        </div>
        <nav className="nav">{nav("settings", "Settings", <IconSettings />, "Settings (Ctrl/Cmd+,)")}</nav>
      </aside>
      <div className="main-col">
      {coreNote && activeProject && (
        <div className="banner banner--warn core-note" role="alert" data-testid="core-note">
          <span>{coreNote}</span><span className="grow" />
          {status?.state === "failed" && <Button variant="ghost" onClick={() => { setCoreNote(null); retry(); }}>Restart core</Button>}
          <Button variant="ghost" onClick={() => setCoreNote(null)}>Dismiss</Button>
        </div>
      )}
      <main className="main">
        {codeSeen && activeProject && client && ready && (
          <Suspense fallback={page === "code" ? <div className="empty"><span className="spinner" /></div> : null}>
            <CodePage key={activeProject.id} client={client} projectId={activeProject.id} projectName={activeProject.name} active={page === "code"} onDirty={onCodeDirty} />
          </Suspense>
        )}
        {page === "code" ? null : page === "settings" ? (
          <SettingsPage theme={pref} onTheme={setPref} client={ready ? client : null} projectName={activeProject?.name} />
        ) : page === "session" && client && sessionId && activeId ? (
          <Workspace client={client} projectId={activeId} sessionId={sessionId} agents={info.status?.agents ?? []} models={info.models} approvalsOn={info.status?.approvals ?? true} projectBusy={projectBusy} onBack={() => setPage("sessions")} onChanged={bump} />
        ) : page === "home" ? (
          <HomePage
            projects={store.projects} activeId={activeId} coreReady={ready && !!info.status} busyReason={projectBusy ? "A task is already running in this project. Open it under Running, or stop it first." : undefined} coreError={status?.state === "failed" ? status.error : info.error ?? undefined}
            agents={info.status?.agents ?? []} models={info.models} recent={recent.sessions ?? []}
            onSelectProject={openProject}
            onAddProject={async () => { const p = await store.add(); if (p) openProject(p.id); }}
            onSend={(p) => void startFromHome(p)} onOpenSession={openSession}
          />
        ) : page === "sessions" || page === "session" ? (
          <SessionsPage
            projectName={activeProject?.name ?? null} coreReady={ready} sessions={list.sessions} error={list.error}
            query={query} archived={archived} focusSearch={focusSearch} onQuery={setQuery} onArchived={setArchived}
            onOpen={openSession} onCreate={createSession}
            onRename={(id, t) => void list.act(() => client!.renameSession(id, t)).then(bump)}
            onArchive={(id, a) => void list.act(() => client!.archiveSession(id, a)).then(bump)}
            onDelete={(id) => { if (id === sessionId) setSessionId(null); void list.act(() => client!.deleteSession(id)).then(bump); }}
          />
        ) : (
          <ProjectsPage
            projects={store.projects} error={store.error} activeId={activeId} status={status} onRetry={retry}
            onAdd={async () => { const p = await store.add(); if (p) openProject(p.id); }}
            onOpen={openProject} onPin={store.pin}
            onRemove={async (id) => { if (id === activeId) { setActiveId(null); setSessionId(null); } await store.remove(id); }}
          />
        )}
      </main>
      {termOpen && activeProject && client && ready && (
        <Suspense fallback={<div className="term" style={{ height: termHeight }}><div className="empty"><span className="spinner" /></div></div>}>
          <TerminalDock client={client} projectName={activeProject.name} height={termHeight} onResizeHeight={setTermHeight} onClose={() => setTermOpen(false)} />
        </Suspense>
      )}
      </div>
    </div>
  );
}

function IconTerminal() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="4" width="18" height="16" rx="2" /><path d="m7 9 3 3-3 3M13 15h4" />
    </svg>
  );
}

function IconCode() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m8 8-4 4 4 4M16 8l4 4-4 4M14 5l-4 14" />
    </svg>
  );
}

function IconSearchLike() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
    </svg>
  );
}
