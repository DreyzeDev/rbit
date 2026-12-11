import type { SandboxReport } from "@shared/core-types";

export type Mode = "off" | "auto" | "strict";

export const MODE_HINT: Record<Mode, string> = {
  off: "Commands and terminals run with your own rights. Nothing is confined.",
  auto: "Confined when this machine has a sandbox backend; otherwise they run unconfined and the app says \"Not sandboxed\".",
  strict: "Confined or not run at all. Without a backend the agent's shell and terminals are refused.",
};

export interface SandboxNotice {
  tone: "warn" | "danger" | "info";
  text: string;
}

/** What the person must be told about the saved choice versus what the running core actually does. Pure, so it is tested. */
export function sandboxNotices(opts: {
  saved: Mode;
  source: "environment" | "settings" | "default";
  report: SandboxReport | null;
}): SandboxNotice[] {
  const { saved, source, report } = opts;
  const out: SandboxNotice[] = [];
  if (source === "environment") {
    out.push({ tone: "info", text: `RBIT_SHELL_SANDBOX in the environment sets the mode to "${saved}". The choice below is saved but not used while that variable is set.` });
  }
  if (report && report.mode !== saved) {
    out.push({ tone: "info", text: `This project's core is running in "${report.mode}" mode. "${saved}" applies the next time a project's core starts (reopen the project); a running task is never interrupted.` });
  }
  if (report && saved === "strict" && report.backend === null) {
    out.push({ tone: "danger", text: "Strict mode needs a sandbox backend and this machine has none, so the agent's shell and terminals will be refused." });
  }
  if (report && saved === "off") {
    out.push({ tone: "warn", text: "With the sandbox off, a command the agent runs can read and change everything you can." });
  }
  return out;
}
