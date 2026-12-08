import type { Project } from "@shared/types";
import { Button, Chip, EmptyState, Spinner } from "@/components/ui";
import { IconFolder, IconPin, IconPlus, IconTrash } from "@/components/Icons";
import type { SidecarStatus } from "@shared/types";

interface Props {
  projects: Project[] | null;
  error: string | null;
  activeId: string | null;
  status: SidecarStatus | null;
  onRetry: () => void;
  onAdd: () => void;
  onOpen: (id: string) => void;
  onPin: (id: string, pinned: boolean) => void;
  onRemove: (id: string) => void;
}

function CoreStatus({ status, retry }: { status: SidecarStatus | null; retry: () => void }) {
  if (!status || status.state === "starting") {
    return (
      <div className="row">
        <Spinner label="Starting RBit core" />
        <span>Starting RBit core…</span>
      </div>
    );
  }
  if (status.state === "ready") {
    return (
      <Chip tone="success">
        <span className="dot" /> RBit core {status.version && status.version !== "?" ? `v${status.version} ` : ""}running
      </Chip>
    );
  }
  return (
    <div className="banner banner--danger" role="alert">
      <div className="row row--between">
        <strong>RBit core is not available</strong>
        <Button onClick={retry}>Retry</Button>
      </div>
      <pre style={{ margin: "8px 0 0", whiteSpace: "pre-wrap", font: "var(--fs-xs) var(--font-mono)" }}>{status.error ?? "Unknown error"}</pre>
    </div>
  );
}

export function ProjectsPage({ projects, error, activeId, status, onRetry, onAdd, onOpen, onPin, onRemove }: Props) {
  return (
    <div className="page">
      <div className="row row--between" style={{ marginBottom: 8 }}>
        <h1>Projects</h1>
        <Button variant="primary" onClick={onAdd}>
          <IconPlus /> Open folder
        </Button>
      </div>
      <p className="page__lead">Each project runs its own RBit core inside the OS sandbox, so work in one folder never leaks into another.</p>
      {error && <div className="banner banner--danger" role="alert" style={{ marginBottom: 16 }}>{error}</div>}
      {projects === null ? (
        <div className="empty"><Spinner /></div>
      ) : projects.length === 0 ? (
        <EmptyState title="No projects yet" text="Open a folder with your code to start working with RBit." action={<Button variant="primary" onClick={onAdd}><IconFolder /> Open folder</Button>} />
      ) : (
        <div className="list">
          {projects.map((p) => (
            <div key={p.id} className="card">
              <div className="project">
                <IconFolder />
                <button type="button" className="project__main" onClick={() => onOpen(p.id)}>
                  <div className="project__name">{p.name}</div>
                  <div className="project__path" title={p.path}>{p.path}</div>
                </button>
                <Button variant="icon" aria-label={p.pinned ? "Unpin project" : "Pin project"} aria-pressed={p.pinned} onClick={() => onPin(p.id, !p.pinned)} style={p.pinned ? { color: "var(--accent)" } : undefined}>
                  <IconPin />
                </Button>
                <Button variant="icon" aria-label="Remove from list (files are kept)" title="Remove from list (files are kept)" onClick={() => onRemove(p.id)}>
                  <IconTrash />
                </Button>
              </div>
              {activeId === p.id && (
                <div style={{ padding: "0 16px 14px" }}>
                  <CoreStatus status={status} retry={onRetry} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
