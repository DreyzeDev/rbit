import { useEffect, useState } from "react";
import type { CoreProbe } from "@shared/types";
import type { SandboxReport } from "@shared/core-types";
import { Chip, Segmented } from "@/components/ui";
import type { CoreClient } from "@/lib/core";
import { MODE_HINT, sandboxNotices, type Mode } from "@/lib/sandboxText";
import type { ThemePref } from "@/lib/theme";

type Saved = { mode: Mode; source: "environment" | "settings" | "default" };

interface Props {
  theme: ThemePref;
  onTheme: (t: ThemePref) => void;
  client?: CoreClient | null;
  projectName?: string;
}

export function SettingsPage({ theme, onTheme, client, projectName }: Props) {
  const [core, setCore] = useState<CoreProbe | null>(null);
  const [saved, setSaved] = useState<Saved | null>(null);
  const [report, setReport] = useState<SandboxReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    void window.rbit.probeCore().then(setCore);
    void window.rbit.sandbox.getMode().then(setSaved).catch((e) => setError(String(e)));
  }, []);
  useEffect(() => {
    setReport(null);
    if (client) client.sandboxReport().then(setReport).catch(() => setReport(null));
  }, [client]);

  const choose = (mode: Mode) => {
    setError(null);
    window.rbit.sandbox.setMode(mode).then(setSaved).catch((e) => setError(String(e)));
  };
  const tone = report?.state === "sandboxed" ? "success" : report?.state === "blocked" ? "danger" : "warning";
  return (
    <div className="page">
      <h1>Settings</h1>
      <p className="page__lead">Appearance, the command sandbox, and information about the installed RBit core.</p>
      <div className="field">
        <div>
          <div className="field__label">Theme</div>
          <div className="field__hint">Follows your system by default.</div>
        </div>
        <Segmented<ThemePref>
          value={theme}
          onChange={onTheme}
          options={[{ value: "system", label: "System" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]}
        />
      </div>
      <div className="field">
        <div>
          <div className="field__label">Command sandbox</div>
          <div className="field__hint">Applies to commands the agent runs, MCP servers and terminals.</div>
        </div>
        <div className="stack" data-testid="sandbox-settings">
          {saved && (
            <Segmented<Mode>
              value={saved.mode}
              onChange={choose}
              options={[{ value: "off", label: "Off" }, { value: "auto", label: "Auto" }, { value: "strict", label: "Strict" }]}
            />
          )}
          {saved && <div className="field__hint">{MODE_HINT[saved.mode]}</div>}
          {error && <div className="banner banner--danger" role="alert">{error}</div>}
          {saved && sandboxNotices({ saved: saved.mode, source: saved.source, report }).map((n, i) => (
            <div key={i} className={`banner${n.tone === "danger" ? " banner--danger" : n.tone === "warn" ? " banner--warn" : ""}`} role="status">{n.text}</div>
          ))}
          <div className="field__hint">
            {client && report ? (
              <>
                {projectName ? `${projectName}: ` : ""}
                <Chip tone={tone}>{report.label}</Chip> on {report.platform}
                {report.terminals && <> · Terminals: {report.terminals.supported ? (report.terminals.confined ? "confined" : "not confined") : "unavailable"}</>}
              </>
            ) : client ? "Reading the core's sandbox status…" : "Open a project to see what its core actually enforces."}
          </div>
          {report?.terminals && <div className="field__hint">{report.terminals.detail}</div>}
        </div>
      </div>
      <div className="field">
        <div>
          <div className="field__label">RBit core</div>
          <div className="field__hint">Python package that runs the agent, tools and sandbox.</div>
        </div>
        <div>
          {!core ? "Checking…" : core.ok ? <Chip tone="success"><span className="dot" /> {core.python} · v{core.version}</Chip> : <Chip tone="danger">{core.error}</Chip>}
        </div>
      </div>
    </div>
  );
}
