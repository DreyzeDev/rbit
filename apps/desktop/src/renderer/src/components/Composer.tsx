import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { AgentOption, ModelsInfo } from "@shared/core-types";
import { Button } from "./ui";

export interface SendPayload {
  prompt: string;
  attachments: string[];
  model?: string;
  agent: string;
  effort?: string;
}

export interface Preset {
  nonce: number;
  text: string;
  agent?: string;
  contexts?: string[];
}

const CONTEXTS: { id: string; label: string; hint: string }[] = [
  { id: "diff", label: "Uncommitted diff", hint: "Attach the current unstaged git diff" },
  { id: "staged", label: "Staged diff", hint: "Attach the staged git diff" },
  { id: "git", label: "Git status", hint: "Attach git status and recent commits" },
  { id: "tree", label: "File tree", hint: "Attach the project file tree" },
];

const LS = { agent: "composer.agent", model: "composer.model", effort: "composer.effort" };

interface Props {
  projectId: string;
  agents: AgentOption[];
  models: ModelsInfo | null;
  running: boolean;
  disabled?: string; // reason the composer cannot send right now
  preset?: Preset;
  autoFocus?: boolean;
  placeholder?: string;
  onSend: (p: SendPayload) => void;
  onStop: () => void;
}

export function Composer({ projectId, agents, models, running, disabled, preset, autoFocus, placeholder, onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const [contexts, setContexts] = useState<string[]>([]);
  const [agent, setAgent] = useState(() => localStorage.getItem(LS.agent) || "build");
  const [model, setModel] = useState(() => localStorage.getItem(LS.model) || "");
  const [effort, setEffort] = useState(() => localStorage.getItem(LS.effort) || "auto");
  const [note, setNote] = useState<string | null>(null);
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!preset) return;
    setText(preset.text);
    if (preset.agent) setAgent(preset.agent);
    setContexts(preset.contexts ?? []);
    ref.current?.focus();
  }, [preset?.nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (autoFocus) ref.current?.focus(); }, [autoFocus]);

  // Grow with the content up to a limit.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [text]);

  // The core's configured model may be missing from its catalogue (custom endpoints): keep it selectable.
  const options = models ? (models.models.some((m) => m.id === models.current) || !models.current ? models.models : [{ id: models.current, name: models.current, provider: "", context_window: 0, priced: false }, ...models.models]) : [];
  const validModel = options.some((m) => m.id === model) ? model : models?.current ?? "";
  const validAgent = agents.some((a) => a.name === agent) ? agent : agents[0]?.name ?? "build";
  const canSend = !disabled && !running && text.trim().length > 0;

  const send = () => {
    if (!canSend) return;
    onSend({ prompt: text.trim(), attachments: [...contexts, ...files], model: validModel || undefined, agent: validAgent, effort: effort === "auto" ? undefined : effort });
    setText("");
    setFiles([]);
    setContexts([]);
    setNote(null);
  };

  const attach = async () => {
    try {
      const { files: picked, rejected } = await window.rbit.pickFiles(projectId);
      setFiles((f) => [...new Set([...f, ...picked])].slice(0, 15));
      setNote(rejected.length ? `Only files inside the project can be attached. Skipped: ${rejected.map((r) => r.split(/[\\/]/).pop()).join(", ")}` : null);
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    }
  };

  const keep = (key: string, value: string, set: (v: string) => void) => { set(value); localStorage.setItem(key, value); };

  return (
    <div className="composer card">
      {(files.length > 0 || contexts.length > 0) && (
        <div className="composer__chips">
          {contexts.map((c) => <span key={c} className="chip">@{c}<button type="button" aria-label={`Remove ${c}`} onClick={() => setContexts((x) => x.filter((i) => i !== c))}>×</button></span>)}
          {files.map((f) => <span key={f} className="chip" title={f}>{f.split("/").pop()}<button type="button" aria-label={`Remove ${f}`} onClick={() => setFiles((x) => x.filter((i) => i !== f))}>×</button></span>)}
        </div>
      )}
      <textarea
        ref={ref}
        className="composer__input"
        rows={1}
        value={text}
        placeholder={disabled ?? placeholder ?? "Describe a task. Enter to send, Shift+Enter for a new line"}
        aria-label="Task"
        disabled={!!disabled}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.nativeEvent.isComposing) return; // never send while an IME is composing
          if (e.shiftKey && !(e.ctrlKey || e.metaKey)) return; // newline
          e.preventDefault();
          send();
        }}
      />
      {note && <div className="composer__note" role="status">{note}</div>}
      <div className="composer__bar">
        <Button className="btn--ghost" onClick={() => void attach()} disabled={!!disabled} title="Attach files from this project">＋ Attach</Button>
        <select className="select" aria-label="Project context" value="" disabled={!!disabled} onChange={(e) => e.target.value && setContexts((c) => [...new Set([...c, e.target.value])])}>
          <option value="">Context…</option>
          {CONTEXTS.map((c) => <option key={c.id} value={c.id} title={c.hint}>{c.label}</option>)}
        </select>
        <span style={{ flex: 1 }} />
        <select className="select" aria-label="Agent mode" value={validAgent} onChange={(e) => keep(LS.agent, e.target.value, setAgent)} title={agents.find((a) => a.name === validAgent)?.description}>
          {agents.map((a) => <option key={a.name} value={a.name}>{a.title}</option>)}
        </select>
        <select className="select" aria-label="Model" value={validModel} onChange={(e) => keep(LS.model, e.target.value, setModel)} disabled={!models}>
          {options.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
        <select className="select" aria-label="Reasoning effort" value={effort} onChange={(e) => keep(LS.effort, e.target.value, setEffort)} title="Reasoning effort">
          {(models?.efforts ?? ["auto", "low", "medium", "high"]).map((x) => <option key={x} value={x}>{x === "auto" ? "Effort: auto" : x}</option>)}
        </select>
        {running ? (
          <Button className="btn--danger-solid" onClick={onStop}>■ Stop</Button>
        ) : (
          <Button variant="primary" disabled={!canSend} onClick={send} title="Send (Enter or Ctrl/Cmd+Enter)">Send</Button>
        )}
      </div>
    </div>
  );
}
