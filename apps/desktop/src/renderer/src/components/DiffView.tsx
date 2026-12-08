import { useEffect, useRef, useState } from "react";
import { applyTheme, monaco } from "@/lib/monaco";
import { languageForPath } from "@/lib/languages";
import { SOURCE_LABEL, type DiffContent } from "@/lib/diffModel";
import { Button, Chip } from "@/components/ui";

/** Monaco diff editor over two real texts. Side by side or inline; previous/next change. */
export function DiffView({ diff }: { diff: DiffContent }) {
  const host = useRef<HTMLDivElement>(null);
  const ed = useRef<monaco.editor.IStandaloneDiffEditor | null>(null);
  const [inline, setInline] = useState(() => localStorage.getItem("diff.inline") === "1");
  const [count, setCount] = useState(0);

  useEffect(() => {
    if (diff.unsupported || !host.current) return;
    const editor = monaco.editor.createDiffEditor(host.current, {
      theme: applyTheme(), automaticLayout: true, readOnly: true, originalEditable: false, renderSideBySide: !inline, enableSplitViewResizing: true,
      fontFamily: getComputedStyle(document.documentElement).getPropertyValue("--font-mono"), fontSize: 13, minimap: { enabled: false }, scrollBeyondLastLine: false,
      renderOverviewRuler: false, useInlineViewWhenSpaceIsLimited: false,
    });
    ed.current = editor;
    const lang = languageForPath(diff.path);
    const o = monaco.editor.createModel(diff.original.text, lang);
    const m = monaco.editor.createModel(diff.modified.text, lang);
    editor.setModel({ original: o, modified: m });
    const upd = () => setCount(editor.getLineChanges()?.length ?? 0);
    const sub = editor.onDidUpdateDiff(upd);
    return () => { sub.dispose(); editor.setModel(null); o.dispose(); m.dispose(); editor.dispose(); ed.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diff.id, diff.original.text, diff.modified.text, diff.unsupported]);

  useEffect(() => { ed.current?.updateOptions({ renderSideBySide: !inline }); localStorage.setItem("diff.inline", inline ? "1" : "0"); }, [inline]);

  return (
    <div className="diff">
      <div className="diff__bar">
        <div className="diff__row">
          <strong className="diff__title" title={diff.title}>{diff.title}</strong>
          {diff.source && <Chip tone={diff.source === "agent" ? "warning" : undefined}>{SOURCE_LABEL[diff.source] ?? diff.source}</Chip>}
          <span className="grow" />
          {!diff.unsupported && <>
            <span className="muted nowrap" data-testid="diff-count">{count} change{count === 1 ? "" : "s"}</span>
            <Button variant="ghost" title="Previous change" aria-label="Previous change" onClick={() => ed.current?.goToDiff("previous")}>↑</Button>
            <Button variant="ghost" title="Next change" aria-label="Next change" onClick={() => ed.current?.goToDiff("next")}>↓</Button>
            <Button variant="ghost" className="nowrap" onClick={() => setInline((v) => !v)}>{inline ? "Side by side" : "Inline"}</Button>
          </>}
        </div>
        <div className="diff__row diff__row--meta">
          <span className="muted">{diff.originalLabel} → {diff.modifiedLabel}</span>
          {diff.note && <Chip>{diff.note}</Chip>}
        </div>
      </div>
      {diff.unsupported ? <div className="empty"><p className="muted">{diff.unsupported}</p></div> : <div className="code-editor" ref={host} data-testid="diff-host" />}
    </div>
  );
}
