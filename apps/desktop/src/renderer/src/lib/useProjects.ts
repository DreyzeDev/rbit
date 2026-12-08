import { useCallback, useEffect, useState } from "react";
import type { Project, SidecarStatus } from "@shared/types";

export function useProjects() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const guard = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    try {
      setError(null);
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return undefined;
    }
  }, []);

  useEffect(() => {
    void guard(() => window.rbit.projects.list()).then((l) => setProjects(l ?? []));
  }, [guard]);

  const refresh = useCallback(async () => setProjects(await window.rbit.projects.list()), []);

  return {
    projects,
    error,
    add: async () => {
      const p = await guard(() => window.rbit.projects.pickAndAdd());
      await refresh();
      return p ?? null;
    },
    pin: async (id: string, pinned: boolean) => {
      const l = await guard(() => window.rbit.projects.setPinned(id, pinned));
      if (l) setProjects(l);
    },
    remove: async (id: string) => {
      const l = await guard(() => window.rbit.projects.remove(id));
      if (l) setProjects(l);
    },
    touch: async (id: string) => {
      const l = await guard(() => window.rbit.projects.touch(id));
      if (l) setProjects(l);
    },
  };
}

/** Starts the core sidecar for a project and reports its state. */
export function useSidecar(projectId: string | null) {
  const [status, setStatus] = useState<SidecarStatus | null>(null);

  useEffect(() => {
    if (!projectId) {
      setStatus(null);
      return;
    }
    let live = true;
    setStatus({ projectId, state: "starting" });
    window.rbit.sidecar
      .start(projectId)
      .then((s) => live && setStatus(s))
      .catch((e) => live && setStatus({ projectId, state: "failed", error: String(e) }));
    // The main process tells us when the core stops by itself, is restarted, or cannot be.
    const off = window.rbit.sidecar.onStatus((s) => live && s.projectId === projectId && setStatus(s));
    return () => {
      live = false;
      off();
    };
  }, [projectId]);

  const retry = useCallback(() => {
    if (!projectId) return;
    setStatus({ projectId, state: "starting" });
    window.rbit.sidecar.start(projectId).then(setStatus);
  }, [projectId]);

  return { status, retry };
}
