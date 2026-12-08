import { useEffect, useState } from "react";
import type { SessionDetail } from "@shared/core-types";
import { Button, Chip, Spinner } from "@/components/ui";
import type { CoreClient } from "@/lib/core";
import { formatTokens, relativeTime } from "@/lib/format";

/** Read-only transcript of a stored session (the live agent workspace arrives with the agent engine integration). */
export function SessionView({ client, sessionId, onBack }: { client: CoreClient; sessionId: string; onBack: () => void }) {
  const [s, setS] = useState<SessionDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setS(null);
    setErr(null);
    client.getSession(sessionId).then((d) => live && setS(d)).catch((e) => live && setErr(e instanceof Error ? e.message : String(e)));
    return () => { live = false; };
  }, [client, sessionId]);

  return (
    <div className="page">
      <Button className="back btn--ghost" onClick={onBack}>← Sessions</Button>
      {err ? <div className="banner banner--danger" role="alert">{err}</div> : !s ? <div className="empty"><Spinner /></div> : (
        <>
          <h1>{s.title}</h1>
          <div className="row" style={{ marginBottom: 24, flexWrap: "wrap" }}>
            <Chip>{s.model}</Chip><Chip>{s.agent}</Chip><Chip>{s.messages.length} messages</Chip>
            {s.total_tokens > 0 && <Chip>{formatTokens(s.total_tokens)} tokens</Chip>}
            <Chip>{relativeTime(s.updated_at)}</Chip>
          </div>
          {s.messages.length === 0 && <p className="page__lead">This session has no messages yet.</p>}
          <div className="list" style={{ gap: 16 }}>
            {s.messages.map((m) => (
              <div key={m.id} className={`msg${m.role === "user" ? " msg--user" : ""}`}>
                <div className="msg__role">{m.role}</div>
                {m.content}
                {m.tool_calls.map((t) => <div key={t.id} className="toolrow">{t.status === "error" ? "✕" : "✓"} {t.name}{t.summary ? ` — ${t.summary}` : ""}</div>)}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
