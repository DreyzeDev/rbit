import { useEffect, useRef } from "react";
import { applyTheme, modelFor, monaco } from "@/lib/monaco";
import { languageForPath } from "@/lib/languages";

interface Props {
  path: string;
  text: string; // the draft
  readOnly: boolean;
  onChange: (text: string) => void;
  onSave: () => void;
  /** Bumped by the parent when text was replaced from outside (reload / overwrite). */
  revision: string;
}

/** One Monaco editor; each file keeps its own model, so undo history and folding survive tab switches. */
export function MonacoEditor({ path, text, readOnly, onChange, onSave, revision }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const ed = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const cb = useRef({ onChange, onSave });
  cb.current = { onChange, onSave };

  useEffect(() => {
    const editor = monaco.editor.create(host.current!, {
      model: null, theme: applyTheme(), automaticLayout: true, fontFamily: getComputedStyle(document.documentElement).getPropertyValue("--font-mono"),
      fontSize: 13, minimap: { enabled: false }, scrollBeyondLastLine: false, folding: true, lineNumbers: "on", renderWhitespace: "selection",
      find: { addExtraSpaceOnTop: false }, "semanticHighlighting.enabled": false, occurrencesHighlight: "off", quickSuggestions: false, suggestOnTriggerCharacters: false,
    });
    ed.current = editor;
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => cb.current.onSave());
    const obs = new MutationObserver(() => applyTheme());
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => { obs.disconnect(); editor.dispose(); ed.current = null; };
  }, []);

  useEffect(() => {
    const editor = ed.current;
    if (!editor) return;
    const model = modelFor(path, text, languageForPath(path));
    if (editor.getModel() !== model) editor.setModel(model);
    editor.updateOptions({ readOnly });
    const sub = model.onDidChangeContent(() => cb.current.onChange(model.getValue()));
    return () => sub.dispose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, readOnly]);

  // Text replaced from outside the editor (reload from disk / overwrite): push it into the model.
  useEffect(() => {
    const m = ed.current?.getModel();
    if (m && m.getValue() !== text) m.setValue(text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [revision]);

  return <div className="code-editor" ref={host} data-testid="monaco-host" />;
}
