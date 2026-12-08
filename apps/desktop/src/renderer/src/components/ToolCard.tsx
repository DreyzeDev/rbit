import { useState } from "react";
import { Chip } from "./ui";

export interface ToolView {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: string;
  summary: string;
  output: string;
  diff: string;
  durationMs: number;
}

const MAX_SHOWN = 6000;

/** One-line description of what the tool is doing, taken from its real arguments. */
export function describeTool(t: Pick<ToolView, "name" | "arguments" | "summary">): string {
  if (t.summary) return t.summary;
  const a = t.arguments;
  const pick = ["command", "filePath", "path", "pattern", "query", "url"].find((k) => typeof a[k] === "string");
  return pick ? String(a[pick]).split("\n")[0].slice(0, 160) : "";
}

function Diff({ text }: { text: string }) {
  return (
    <pre className="diff">
      {text.split("\n").map((line, i) => (
        <div key={i} className={line.startsWith("+") && !line.startsWith("+++") ? "diff__add" : line.startsWith("-") && !line.startsWith("---") ? "diff__del" : undefined}>{line || " "}</div>
      ))}
    </pre>
  );
}

const tone = (s: string) => (s === "success" ? "success" : s === "error" || s === "denied" ? "danger" : s === "interrupted" ? "warning" : undefined);

export function ToolCard({ tool }: { tool: ToolView }) {
  const [open, setOpen] = useState(false);
  const running = tool.status === "running";
  const out = tool.output.length > MAX_SHOWN ? tool.output.slice(0, MAX_SHOWN) + `\n… ${tool.output.length - MAX_SHOWN} more characters` : tool.output;
  const expandable = !!(tool.output || tool.diff || Object.keys(tool.arguments).length);
  return (
    <div className="tool" data-status={tool.status}>
      <button type="button" className="tool__head" aria-expanded={open} disabled={!expandable} onClick={() => setOpen((o) => !o)}>
        {running ? <span className="spinner" aria-label="Running" /> : <span className="tool__icon" aria-hidden>{tool.status === "success" ? "✓" : tool.status === "interrupted" ? "■" : "✕"}</span>}
        <span className="tool__name">{tool.name}</span>
        <span className="tool__desc">{describeTool(tool)}</span>
        {tool.durationMs > 0 && <span className="tool__time">{tool.durationMs < 1000 ? `${tool.durationMs} ms` : `${(tool.durationMs / 1000).toFixed(1)} s`}</span>}
        {!running && tool.status !== "success" && <Chip tone={tone(tool.status)}>{tool.status}</Chip>}
      </button>
      {open && (
        <div className="tool__body">
          {tool.diff && <Diff text={tool.diff} />}
          {tool.output && <pre className="tool__out">{out}</pre>}
          {!tool.diff && !tool.output && <pre className="tool__out">{JSON.stringify(tool.arguments, null, 2)}</pre>}
        </div>
      )}
    </div>
  );
}
