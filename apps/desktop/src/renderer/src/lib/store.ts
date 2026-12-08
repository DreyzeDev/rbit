import { useSyncExternalStore } from "react";

/** Minimal observable store: immutable snapshots + subscribe, usable with useSyncExternalStore and in plain tests. */
export class Store<T> {
  private listeners = new Set<() => void>();
  constructor(protected state: T) {}
  getSnapshot = (): T => this.state;
  subscribe = (cb: () => void): (() => void) => {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  };
  protected set(next: T): void {
    this.state = next;
    this.listeners.forEach((l) => l());
  }
  protected patch(p: Partial<T>): void {
    this.set({ ...this.state, ...p });
  }
}

export function useStore<T>(s: Store<T>): T {
  return useSyncExternalStore(s.subscribe, s.getSnapshot);
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
