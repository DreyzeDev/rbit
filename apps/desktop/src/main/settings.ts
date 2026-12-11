import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

export type ShellSandboxMode = "off" | "auto" | "strict";
export const SHELL_SANDBOX_MODES: readonly ShellSandboxMode[] = ["off", "auto", "strict"];

export interface AppSettings {
  theme?: "light" | "dark" | "system";
  shellSandbox?: ShellSandboxMode;
}

export function isShellSandboxMode(v: unknown): v is ShellSandboxMode {
  return typeof v === "string" && (SHELL_SANDBOX_MODES as readonly string[]).includes(v);
}

/** Reads the settings file; a missing or damaged file is "no settings", never an error. Unknown values are dropped. */
export function readSettings(file: string): AppSettings {
  try {
    const raw = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
    const out: AppSettings = {};
    if (raw.theme === "light" || raw.theme === "dark" || raw.theme === "system") out.theme = raw.theme;
    if (isShellSandboxMode(raw.shellSandbox)) out.shellSandbox = raw.shellSandbox;
    return out;
  } catch {
    return {};
  }
}

/** Merges `patch` into the stored settings (so saving the theme never erases the sandbox mode) and writes atomically. */
export function writeSettings(file: string, patch: AppSettings): AppSettings {
  const next = { ...readSettings(file), ...patch };
  mkdirSync(dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  writeFileSync(tmp, JSON.stringify(next), "utf8");
  renameSync(tmp, file);
  return next;
}

/**
 * The mode a core is started with. A valid `RBIT_SHELL_SANDBOX` in the environment wins (a developer's or a CI's
 * explicit choice), then the saved setting, then `auto`. A malformed value is ignored rather than passed on.
 */
export function resolveShellSandbox(env: string | undefined, saved: ShellSandboxMode | undefined): { mode: ShellSandboxMode; source: "environment" | "settings" | "default" } {
  if (isShellSandboxMode(env)) return { mode: env, source: "environment" };
  if (saved) return { mode: saved, source: "settings" };
  return { mode: "auto", source: "default" };
}
