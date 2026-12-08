import { useState } from "react";
import type { GitFile } from "@shared/core-types";
import { branchLabel, groupStatus, KIND_LABEL, syncLabel, type GitStore } from "@/lib/gitStore";
import { kindLetter } from "@/lib/fileTree";
import { baseName, parentDir } from "@/lib/languages";
import { useStore } from "@/lib/store";
import { ConfirmDialog } from "./Modal";
import { Button, Spinner } from "./ui";

export function GitPanel({ git, onOpenDiff }: { git: GitStore; onOpenDiff: (f: GitFile, staged: boolean) => void }) {
  const st = useStore(git);
  const [msg, setMsg] = useState("");
  const [confirm, setConfirm] = useState<string[] | null>(null);
  const s = st.status;
  const g = groupStatus(s);
  const can = git.canCommit(msg);
  const busy = !!st.busy;

  if (!s) return <div className="empty">{st.problem ? <p className="code-error">{st.problem.message}</p> : <Spinner label="Reading Git status" />}</div>;
  if (!s.is_git) return <div className="empty"><h2>Not a Git repository</h2><p>Run <code>git init</code> in the terminal to track this project with Git.</p></div>;

  const row = (f: GitFile, staged: boolean) => (
    <div key={`${staged}:${f.path}`} className="git__file" data-testid={`git-${staged ? "staged" : "wt"}-${f.path}`}>
      <button type="button" className="git__open" onClick={() => onOpenDiff(f, staged)} title={`${KIND_LABEL[f.kind] ?? f.kind}: ${f.path}`}>
        <span className="gitmark" data-kind={f.kind}>{kindLetter(f)}</span>
        <span className="tree__name">{baseName(f.path)}</span><span className="tree__dim">{parentDir(f.path)}</span>
        {f.source === "agent" && <span className="chip chip--warning" title="Changed by the agent">agent</span>}
      </button>
      <span className="tree__acts git__acts">
        {staged
          ? <button type="button" disabled={busy} title="Unstage" aria-label={`Unstage ${f.path}`} onClick={() => void git.unstage([f.path])}>−</button>
          : <>
              {!f.conflict && <button type="button" disabled={busy} title="Discard changes" aria-label={`Discard ${f.path}`} onClick={() => setConfirm([f.path])}>↶</button>}
              <button type="button" disabled={busy} title="Stage" aria-label={`Stage ${f.path}`} onClick={() => void git.stage([f.path])}>＋</button>
            </>}
      </span>
    </div>
  );
  const section = (title: string, files: GitFile[], staged: boolean, bulk?: React.ReactNode) => files.length ? (
    <section className="git__sec"><h3>{title} <span className="muted">{files.length}</span><span className="grow" />{bulk}</h3>{files.map((f) => row(f, staged))}</section>
  ) : null;

  return (
    <div className="git" data-testid="git-panel">
      <div className="git__head">
        <strong data-testid="git-branch">{branchLabel(s)}</strong>
        <span className="muted">{syncLabel(s)}</span>
        <span className="grow" />
        <Button variant="ghost" disabled={busy} title="Refresh" aria-label="Refresh Git status" onClick={() => void git.refresh()}>⟳</Button>
        <Button variant="ghost" disabled={busy || !s.has_remote} title={s.has_remote ? "Fetch" : "No remote"} onClick={() => void git.fetch()}>Fetch</Button>
        <Button variant="ghost" disabled={busy || !s.has_remote || !s.upstream} title={s.upstream ? "Pull (fast-forward only)" : "No upstream branch"} onClick={() => void git.pull()}>Pull</Button>
        <Button variant="ghost" disabled={busy || !s.has_remote} title="Push" onClick={() => void git.push(false)}>Push</Button>
      </div>
      {s.operation && <p className="git__warn">A {s.operation} is in progress. Resolve it in the terminal; RBit will not overwrite anything.</p>}
      {st.problem && (
        <div className="git__problem" role="alert">
          <pre>{st.problem.message}</pre>
          <div className="row">
            {st.problem.needsPublish && <Button onClick={() => void git.push(true)}>Publish branch</Button>}
            <Button variant="ghost" onClick={() => git.dismissProblem()}>Dismiss</Button>
          </div>
        </div>
      )}
      {st.notice && <p className="git__notice" role="status">{st.notice}</p>}
      {!!s.hooks?.length && (
        <p className="git__warn" data-testid="hooks-warning">
          This repository has Git hooks ({s.hooks.join(", ")}). Commits made here do <strong>not run them</strong>, so checks they enforce (formatting, tests, commit-message rules) are skipped. Commit in the terminal if you need them.
        </p>
      )}
      <div className="git__commit">
        <textarea className="input" rows={3} placeholder="Commit message" value={msg} onChange={(e) => setMsg(e.target.value)} aria-label="Commit message" />
        <Button variant="primary" disabled={!can.ok || busy} title={can.reason ?? "Commit staged changes"} onClick={() => void git.commit(msg).then((ok) => ok && setMsg(""))}>
          {st.busy === "commit" ? "Committing…" : `Commit${g.staged.length ? ` (${g.staged.length})` : ""}`}
        </Button>
      </div>
      <div className="git__lists">
        {section("Merge conflicts", g.conflicts, false)}
        {section("Staged", g.staged, true, <button type="button" className="linkbtn" disabled={busy} onClick={() => void git.unstage(g.staged.map((f) => f.path))}>Unstage all</button>)}
        {section("Changes", g.changes, false, <button type="button" className="linkbtn" disabled={busy} onClick={() => void git.stage(g.changes.map((f) => f.path))}>Stage all</button>)}
        {section("Untracked", g.untracked, false, <button type="button" className="linkbtn" disabled={busy} onClick={() => void git.stage(g.untracked.map((f) => f.path))}>Stage all</button>)}
        {s.clean && !s.files.length && <p className="muted pad">Working tree clean.</p>}
      </div>
      {confirm && (
        <ConfirmDialog title="Discard changes?" confirmLabel="Discard" danger onCancel={() => setConfirm(null)}
          onConfirm={() => { const p = confirm; setConfirm(null); void git.discard(p, true); }}>
          Your changes to {confirm.length === 1 ? <code>{confirm[0]}</code> : `${confirm.length} files`} will be lost. Untracked files are deleted. This cannot be undone.
        </ConfirmDialog>
      )}
    </div>
  );
}
