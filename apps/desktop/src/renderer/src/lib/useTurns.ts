import { useEffect, useState, useSyncExternalStore } from "react";
import { turnStore, type LiveTurn } from "./turnStore";

export function useAllTurns(): LiveTurn[] {
  return useSyncExternalStore(turnStore.subscribe, turnStore.getSnapshot);
}

export function useTurn(key: string | null): LiveTurn | undefined {
  const all = useAllTurns();
  return key ? all.find((t) => t.key === key) : undefined;
}

/** Re-renders every 500 ms while `active`, for live elapsed-time labels. */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(id);
  }, [active]);
  return active ? now : Date.now();
}
