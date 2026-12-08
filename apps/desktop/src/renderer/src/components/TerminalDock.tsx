import { useCallback, useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import type { TerminalInfo } from "@shared/core-types";
import type { CoreClient } from "@/lib/core";
import { TerminalSession } from "@/lib/terminalSession";
import { Button, Chip, Spinner } from "@/components/ui";

interface Props {
  client: CoreClient;
  projectName: string;
  height: number;
  onResizeHeight: (h: number) => void;
  onClose: () => void;
}

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function xtermTheme() {
  return { background: css("--bg-sunken"), foreground: css("--text"), cursor: css("--accent"), cursorAccent: css("--bg-sunken"), selectionBackground: css("--accent-soft") };
}

/** One xterm.js view of one core terminal. Unmounting only detaches: the shell keeps running in the core. */
function TerminalView({ client, info, onExited }: { client: CoreClient; info: TerminalInfo; onExited: (code: number) => void }) {
  const host = useRef<HTMLDivElement>(null);
  const [note, setNote] = useState<string | null>(null);
  const exited = useRef(onExited);
  exited.current = onExited;

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const term = new Terminal({ fontFamily: css("--font-mono"), fontSize: 13, cursorBlink: true, scrollback: 5000, theme: xtermTheme(), allowProposedApi: false });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(el);
    const session = new TerminalSession(client, info.id, {
      write: (b) => term.write(b),
      exited: (code) => { setNote(`Process exited with code ${code}.`); exited.current(code); },
      lost: (m) => setNote(`Connection to the terminal was lost: ${m}`),
    });
    const refit = () => {
      try { fit.fit(); } catch { /* hidden or zero-sized: fitted again when it is shown */ }
      session.resize(term.cols, term.rows);
    };
    const data = term.onData((d) => session.send(d));
    const observer = new ResizeObserver(refit);
    observer.observe(el);
    const themeObserver = new MutationObserver(() => { term.options.theme = xtermTheme(); });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    refit();
    void session.start();
    term.focus();
    return () => {
      themeObserver.disconnect();
      observer.disconnect();
      data.dispose();
      session.dispose();
      term.dispose();
    };
  }, [client, info.id]);

  return (
    <div className="term__view">
      <div className="term__host" ref={host} />
      {note && <div className="term__note" role="status">{note}</div>}
    </div>
  );
}

export function TerminalDock({ client, projectName, height, onResizeHeight, onClose }: Props) {
  const [terminals, setTerminals] = useState<TerminalInfo[] | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unsupported, setUnsupported] = useState(false);
  const creating = useRef(false);

  const open = useCallback(async () => {
    if (creating.current) return;
    creating.current = true;
    try {
      const made = await client.createTerminal(100, 24);
      setTerminals((t) => [...(t ?? []), made]);
      setActive(made.id);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      creating.current = false;
    }
  }, [client]);

  // Reattach to terminals that are still running in the core; start one when there is none.
  useEffect(() => {
    let live = true;
    setTerminals(null);
    setActive(null);
    client.listTerminals().then((r) => {
      if (!live) return;
      setUnsupported(!r.supported);
      const running = r.terminals.filter((t) => t.running);
      setTerminals(running);
      if (running.length) setActive(running[0].id);
      else if (r.supported) void open();
    }).catch((e) => { if (live) setError(e instanceof Error ? e.message : String(e)); });
    return () => { live = false; };
  }, [client, open]);

  const close = async (id: string) => {
    try { await client.closeTerminal(id); } catch { /* already gone */ }
    setTerminals((list) => {
      const rest = (list ?? []).filter((t) => t.id !== id);
      setActive((a) => (a === id ? rest[rest.length - 1]?.id ?? null : a));
      if (!rest.length) onClose();
      return rest;
    });
  };

  const drag = (e: React.PointerEvent) => {
    const startY = e.clientY, startH = height;
    const move = (ev: PointerEvent) => onResizeHeight(Math.max(120, Math.min(window.innerHeight - 160, startH + (startY - ev.clientY))));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  const current = terminals?.find((t) => t.id === active) ?? null;

  return (
    <section className="term" style={{ height }} aria-label="Terminal">
      <div className="term__grip" onPointerDown={drag} role="separator" aria-orientation="horizontal" aria-label="Resize terminal" />
      <div className="term__bar">
        <div className="term__tabs" role="tablist">
          {(terminals ?? []).map((t, i) => (
            <span key={t.id} className="term__tab" data-active={t.id === active}>
              <button type="button" role="tab" aria-selected={t.id === active} onClick={() => setActive(t.id)}>Terminal {i + 1}</button>
              <button type="button" className="term__x" aria-label={`Close terminal ${i + 1}`} onClick={() => void close(t.id)}>×</button>
            </span>
          ))}
          <Button className="btn--ghost" aria-label="New terminal" title="New terminal" onClick={() => void open()} disabled={unsupported}>＋</Button>
        </div>
        {current && (current.sandboxed
          ? <Chip tone="success"><span className="dot" /> Sandboxed · {current.backend}</Chip>
          : <span title="shell_sandbox is off or this machine has no sandbox backend: this shell can reach everything you can."><Chip tone="warning">Not sandboxed</Chip></span>)}
        <span className="term__cwd" title={current?.cwd}>{current ? current.cwd : projectName}</span>
        <Button className="btn--ghost" aria-label="Hide terminal" title="Hide terminal (Ctrl+`)" onClick={onClose}>Hide</Button>
      </div>
      {error && <div className="banner banner--danger" role="alert">{error}</div>}
      {unsupported && <div className="banner" role="status">Terminals are not available on this platform yet.</div>}
      {!terminals && !error && <div className="empty"><Spinner /></div>}
      {current && <TerminalView key={current.id} client={client} info={current} onExited={() => undefined} />}
    </section>
  );
}
