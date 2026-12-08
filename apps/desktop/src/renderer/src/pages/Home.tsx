import { useState } from "react";
import type { AgentOption, ModelsInfo, SessionSummary } from "@shared/core-types";
import type { Project } from "@shared/types";
import { Composer, type Preset, type SendPayload } from "@/components/Composer";
import { Button, Spinner } from "@/components/ui";
import { relativeTime } from "@/lib/format";

const QUICK: { label: string; preset: Omit<Preset, "nonce"> }[] = [
  { label: "Explain this project", preset: { text: "Give me an overview of this project: its structure, main modules and how to run it.", agent: "ask", contexts: ["tree"] } },
  { label: "Find bugs", preset: { text: "Look for likely bugs and risky code in this project and explain the root cause of each.", agent: "debug" } },
  { label: "Review my changes", preset: { text: "Review my uncommitted changes. Point out problems and suggest improvements.", agent: "review", contexts: ["diff"] } },
  { label: "Plan a feature", preset: { text: "Plan the implementation of: ", agent: "plan" } },
  { label: "Write tests", preset: { text: "Find untested code and write tests for it, then run them.", agent: "build" } },
];

interface Props {
  projects: Project[] | null;
  activeId: string | null;
  coreReady: boolean;
  coreError?: string;
  busyReason?: string; // another task is running in this project
  agents: AgentOption[];
  models: ModelsInfo | null;
  recent: SessionSummary[];
  onSelectProject: (id: string) => void;
  onAddProject: () => void;
  onSend: (p: SendPayload) => void;
  onOpenSession: (id: string) => void;
}

export function HomePage(p: Props) {
  const [preset, setPreset] = useState<Preset>();
  const noProjects = p.projects !== null && p.projects.length === 0;
  const disabled = noProjects ? "Open a project folder to start" : !p.activeId ? "Choose a project to start" : !p.coreReady ? (p.coreError ?? "Starting RBit core…") : p.busyReason;
  return (
    <div className="home">
      <div>
        <h1>What should we build?</h1>
        <p className="home__lead">RBit works in your project, edits files and runs commands. Everything runs locally and in the sandbox.</p>
      </div>
      <div className="row" style={{ justifyContent: "center" }}>
        <select className="select" style={{ maxWidth: 260 }} aria-label="Project" value={p.activeId ?? ""} onChange={(e) => e.target.value && p.onSelectProject(e.target.value)}>
          <option value="">{noProjects ? "No projects yet" : "Choose a project…"}</option>
          {p.projects?.map((pr) => <option key={pr.id} value={pr.id}>{pr.pinned ? "★ " : ""}{pr.name}</option>)}
        </select>
        <Button onClick={p.onAddProject}>Open folder…</Button>
        {p.activeId && !p.coreReady && !p.coreError && <Spinner label="Starting RBit core" />}
      </div>
      {p.activeId ? (
        <Composer projectId={p.activeId} agents={p.agents} models={p.models} running={false} disabled={disabled} preset={preset} autoFocus onSend={p.onSend} onStop={() => {}} />
      ) : (
        <div className="composer card" style={{ padding: 16, color: "var(--text-muted)", textAlign: "center" }}>{disabled ?? "Choose a project to start"}</div>
      )}
      {p.activeId && p.coreReady && (
        <div className="quick">
          {QUICK.map((q) => <Button key={q.label} onClick={() => setPreset({ ...q.preset, nonce: Date.now() })}>{q.label}</Button>)}
        </div>
      )}
      {p.recent.length > 0 && (
        <div>
          <div className="sidebar__section" style={{ marginBottom: 8 }}>Recent sessions</div>
          <div className="list">
            {p.recent.slice(0, 4).map((s) => (
              <button key={s.id} type="button" className="card session session__main" style={{ width: "100%" }} onClick={() => p.onOpenSession(s.id)}>
                <div className="session__title">{s.title}</div>
                <div className="session__meta"><span>{relativeTime(s.updated_at)}</span><span>{s.messages} messages</span></div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
