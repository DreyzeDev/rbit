import { useEffect, useState } from "react";
import type { CoreStatus, ModelsInfo } from "@shared/core-types";
import type { CoreClient } from "./core";

/** Agents, models and approval mode of the running core. */
export function useCoreInfo(client: CoreClient | null) {
  const [status, setStatus] = useState<CoreStatus | null>(null);
  const [models, setModels] = useState<ModelsInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setStatus(null);
    setModels(null);
    if (!client) return;
    let live = true;
    Promise.all([client.getStatus(), client.listModels()])
      .then(([s, m]) => { if (live) { setStatus(s); setModels(m); setError(null); } })
      .catch((e) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => { live = false; };
  }, [client]);
  return { status, models, error };
}
