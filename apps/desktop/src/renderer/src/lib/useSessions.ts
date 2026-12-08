import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { SessionSummary } from "@shared/core-types";
import { createCoreClient } from "./core";

/** Sessions of one project. Search is debounced and runs in the core (BM25 over titles and messages). */
export function useSessions(projectId: string | null, ready: boolean, opts: { query: string; archived: boolean; tick?: number }) {
  const client = useMemo(() => (projectId && ready ? createCoreClient(projectId) : null), [projectId, ready]);
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);

  const reload = useCallback(async () => {
    if (!client) return;
    const mine = ++seq.current;
    try {
      const list = await client.listSessions({ q: opts.query, archived: opts.archived });
      if (mine === seq.current) {
        setSessions(list);
        setError(null);
      }
    } catch (e) {
      if (mine === seq.current) setError(e instanceof Error ? e.message : String(e));
    }
  }, [client, opts.query, opts.archived, opts.tick]);

  useEffect(() => {
    setSessions(null);
    const t = setTimeout(() => void reload(), opts.query ? 250 : 0);
    return () => clearTimeout(t);
  }, [reload, opts.query]);

  /** Runs a mutation, then refreshes the list; errors surface instead of being swallowed. */
  const act = useCallback(
    async (fn: () => Promise<unknown>) => {
      try {
        await fn();
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
      await reload();
    },
    [reload],
  );

  return { client, sessions, error, reload, act };
}
