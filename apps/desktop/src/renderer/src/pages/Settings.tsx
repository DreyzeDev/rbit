import { useEffect, useState } from "react";
import type { CoreProbe } from "@shared/types";
import { Chip, Segmented } from "@/components/ui";
import type { ThemePref } from "@/lib/theme";

export function SettingsPage({ theme, onTheme }: { theme: ThemePref; onTheme: (t: ThemePref) => void }) {
  const [core, setCore] = useState<CoreProbe | null>(null);
  useEffect(() => {
    void window.rbit.probeCore().then(setCore);
  }, []);
  return (
    <div className="page">
      <h1>Settings</h1>
      <p className="page__lead">Appearance and information about the installed RBit core.</p>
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
