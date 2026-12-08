import { useCallback, useEffect, useRef, useState } from "react";
import type { AgentOption, ChatMessage, ModelsInfo, SessionDetail } from "@shared/core-types";
import { Button, Chip, Spinner } from "@/components/ui";
import { Composer, type SendPayload } from "@/components/Composer";
import { Markdown } from "@/components/Markdown";
import { ToolCard } from "@/components/ToolCard";
import { ApprovalDialog } from "@/components/ApprovalDialog";
import type { CoreClient } from "@/lib/core";
import { formatTokens, relativeTime } from "@/lib/format";
import { elapsedSeconds } from "@/lib/turn";
import { TurnStore, turnStore } from "@/lib/turnStore";
import { useNow, useTurn } from "@/lib/useTurns";

interface Props {
  client: CoreClient;
  projectId: string;
  sessionId: string;
  agents: AgentOption[];
  models: ModelsInfo | null;
  approvalsOn: boolean;
  projectBusy: boolean; // some session of this project is running
  onBack: () => void;
  onChanged: () => void;
}

const secs = (s: number) => (s < 10 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`);

function History({ m }: { m: ChatMessage }) {
  if (m.role === "user") return <div className="bubble">{m.content}</div>;
  if (m.role !== "assistant") return null;
  return (
    <div className="assistant">
      {m.tool_calls.map((t) => <ToolCard key={t.id} tool={{ ...t, durationMs: t.duration_ms }} />)}
      {m.content && <Markdown text={m.content} />}
      <div className="meta">
        {m.model && <span>{m.model}</span>}
        {m.tokens > 0 && <span>{formatTokens(m.tokens)} tokens</span>}
        {m.duration_s > 0 && <span>{secs(m.duration_s)}</span>}
        {m.interrupted && <Chip tone="warning">interrupted</Chip>}
      </div>
    </div>
  );
}

export function Workspace({ client, projectId, sessionId, agents, models, approvalsOn, projectBusy, onBack, onChanged }: Props) {
  const key = TurnStore.key(projectId, sessionId);
  const turn = useTurn(key);
  const running = turn?.phase === "running";
  const now = useNow(running);
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  const load = useCallback(async () => {
    try {
      setDetail(await client.getSession(sessionId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [client, sessionId]);

  useEffect(() => { setDetail(null); void load(); }, [load]);

  // When a turn ends, take the stored result from the core (the source of truth) and drop the live copy.
  const phase = turn?.phase;
  useEffect(() => {
    if (!phase || phase === "running") return;
    let live = true;
    void load().then(() => {
      if (!live) return;
      onChanged();
      if (phase === "done") turnStore.dismiss(key);
    });
    return () => { live = false; };
  }, [phase, key, load, onChanged]);

  // The core titles a new session from its first prompt as soon as the turn starts.
  const liveTitle = turn?.title;
  useEffect(() => { if (liveTitle) onChanged(); }, [liveTitle, onChanged]);

  // Follow the output unless the user scrolled up.
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [turn, detail]);

  const send = useCallback(async (p: SendPayload) => {
    stick.current = true;
    await turnStore.start(projectId, client, { prompt: p.prompt, session_id: sessionId, model: p.model, agent: p.agent, effort: p.effort, attachments: p.attachments });
    onChanged();
  }, [projectId, client, sessionId, onChanged]);

  const retry = () => {
    if (!turn) return;
    const req = turn.request;
    turnStore.dismiss(key);
    void turnStore.start(projectId, client, req);
  };

  const stored = detail?.messages ?? [];
  const last = stored[stored.length - 1];
  // The core stores the user message at once; do not show the live copy of the prompt twice.
  const promptStored = !!turn && last?.role === "user" && last.content === turn.prompt;
  // Once the stored history contains the finished reply, the live copy must not be shown as well.
  const finalStored = !!turn?.final && stored.some((m) => m.id === turn.final!.id);
  const interruptedEarlier = !!detail && !detail.finished && !turn;
  const pendingApproval = turn?.approvals[0];

  return (
    <div className="ws">
      <div className="ws__head">
        <Button className="btn--ghost" onClick={onBack}>← Sessions</Button>
        <div className="ws__title">{liveTitle ?? detail?.title ?? "…"}</div>
        {approvalsOn ? <Chip tone="success"><span className="dot" /> Commands need approval</Chip> : <Chip tone="warning">Auto-approve</Chip>}
        {detail && <Chip>{formatTokens(detail.total_tokens)} tokens</Chip>}
        {running && <Chip tone="warning"><span className="spinner" /> {secs(elapsedSeconds(turn!, now))}</Chip>}
      </div>
      <div className="ws__scroll" ref={scroller} onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
        <div className="ws__inner">
          {error && <div className="banner banner--danger" role="alert">{error}</div>}
          {!detail && !error && <div className="empty"><Spinner /></div>}
          {detail && stored.length === 0 && !turn && <p className="page__lead" style={{ textAlign: "center" }}>Describe a task below to start. The agent works in this project and asks before running commands.</p>}
          {interruptedEarlier && <div className="banner">The previous task in this session did not finish (the app or the core was closed). The history above is saved; send a message to continue.</div>}
          {stored.map((m) => <History key={m.id} m={m} />)}
          {turn && !finalStored && (
            <>
              {running && !promptStored && <div className="bubble">{turn.prompt}</div>}
              <div className="assistant" aria-live="polite">
                {turn.tools.map((t) => <ToolCard key={t.id} tool={t} />)}
                {running && turn.thinking && !turn.text && <div className="live"><Spinner /> Thinking…</div>}
                {turn.reasoning && running && <div className="reasoning">{turn.reasoning.slice(-1200)}</div>}
                {turn.text && phase !== "done" && <Markdown text={turn.text} />}
                {/* The core's free-text status lines are not localised, so the UI derives its own indicator. */}
                {running && !turn.thinking && turn.tools.every((t) => t.status !== "running") && !turn.text && <div className="live"><Spinner /> Working…</div>}
                {phase === "aborted" && <div className="banner">Stopped. {turn.tools.some((t) => t.status === "interrupted") ? "A running step was interrupted; files it already changed stay changed." : ""}</div>}
                {phase === "error" && <div className="banner banner--danger" role="alert">{turn.error}</div>}
                {(phase === "error" || phase === "aborted") && (
                  <div className="row"><Button onClick={retry}>Retry</Button><Button className="btn--ghost" onClick={() => turnStore.dismiss(key)}>Dismiss</Button></div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
      <div className="ws__foot">
        <Composer
          projectId={projectId} agents={agents} models={models} running={!!running}
          disabled={!agents.length ? "Loading agents and models…" : projectBusy && !running ? "Another task is running in this project. Stop it first." : undefined}
          autoFocus placeholder={stored.length ? "Send a follow-up. Enter to send, Shift+Enter for a new line" : undefined}
          onSend={(p) => void send(p)} onStop={() => void turnStore.stop(key).catch((e) => setError(e instanceof Error ? e.message : String(e)))}
        />
        {detail && <div className="meta" style={{ marginTop: 6, justifyContent: "center" }}>Saved {relativeTime(detail.updated_at)} · history is stored by the RBit core in this project</div>}
      </div>
      {pendingApproval && (
        <ApprovalDialog approval={pendingApproval} onAnswer={(ok, always) => void turnStore.answer(key, pendingApproval.id, ok, always).catch((e) => setError(e instanceof Error ? e.message : String(e)))} />
      )}
    </div>
  );
}
