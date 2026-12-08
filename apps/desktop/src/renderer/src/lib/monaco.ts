// A trimmed Monaco: the editor core with the features a code editor needs (find/replace, folding, multi-cursor,
// bracket matching, comments, line operations, diff editor, go-to-line, command palette) and syntax highlighting
// for common languages. The heavy language *services* (TypeScript/JSON/CSS/HTML workers) are left out on purpose:
// they would add megabytes and RBit's language intelligence comes from the agent and its LSP, not from here.
import * as monaco from "monaco-editor/editor/editor.api.js";
import EditorWorker from "monaco-editor/editor/editor.worker.js?worker";

import "monaco-editor/editor/browser/coreCommands.js";
import "monaco-editor/editor/browser/widget/codeEditor/codeEditorWidget.js";
import "monaco-editor/editor/browser/widget/diffEditor/diffEditor.contribution.js";
import "monaco-editor/editor/contrib/bracketMatching/browser/bracketMatching.js";
import "monaco-editor/editor/contrib/caretOperations/browser/caretOperations.js";
import "monaco-editor/editor/contrib/clipboard/browser/clipboard.js";
import "monaco-editor/editor/contrib/comment/browser/comment.js";
import "monaco-editor/editor/contrib/contextmenu/browser/contextmenu.js";
import "monaco-editor/editor/contrib/cursorUndo/browser/cursorUndo.js";
import "monaco-editor/editor/contrib/find/browser/findController.js";
import "monaco-editor/editor/contrib/folding/browser/folding.js";
import "monaco-editor/editor/contrib/fontZoom/browser/fontZoom.js";
import "monaco-editor/editor/contrib/indentation/browser/indentation.js";
import "monaco-editor/editor/contrib/linesOperations/browser/linesOperations.js";
import "monaco-editor/editor/contrib/multicursor/browser/multicursor.js";
import "monaco-editor/editor/contrib/readOnlyMessage/browser/contribution.js";
import "monaco-editor/editor/contrib/smartSelect/browser/smartSelect.js";
import "monaco-editor/editor/contrib/tokenization/browser/tokenization.js";
import "monaco-editor/editor/contrib/unicodeHighlighter/browser/unicodeHighlighter.js";
import "monaco-editor/editor/contrib/wordHighlighter/browser/wordHighlighter.js";
import "monaco-editor/editor/contrib/wordOperations/browser/wordOperations.js";
import "monaco-editor/editor/standalone/browser/quickAccess/standaloneGotoLineQuickAccess.js";
import "monaco-editor/editor/standalone/browser/quickAccess/standaloneCommandsQuickAccess.js";
import "../../../../node_modules/monaco-editor/esm/vs/base/browser/ui/codicons/codicon/codicon.css";

import.meta.glob("../../../../node_modules/monaco-editor/esm/vs/languages/definitions/{javascript,typescript,python,css,scss,less,html,markdown,yaml,xml,ini,shell,powershell,bat,sql,go,rust,java,kotlin,swift,scala,cpp,csharp,php,ruby,lua,r,dockerfile,graphql,protobuf}/register.js", { eager: true });
// JSON has no monarch tokenizer in the definitions folder set above: register it as its own language id so it is highlighted.
monaco.languages.register({ id: "json", extensions: [".json", ".jsonc"], aliases: ["JSON"] });
monaco.languages.setMonarchTokensProvider("json", {
  tokenizer: {
    root: [
      [/"(?:[^"\\]|\\.)*"(?=\s*:)/, "type.identifier"],
      [/"(?:[^"\\]|\\.)*"/, "string"],
      [/-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/, "number"],
      [/\b(?:true|false|null)\b/, "keyword"],
      [/\/\/.*$/, "comment"],
      [/\/\*/, "comment", "@comment"],
      [/[{}[\],:]/, "delimiter"],
    ],
    comment: [[/[^/*]+/, "comment"], [/\*\//, "comment", "@pop"], [/[/*]/, "comment"]],
  },
});

(self as unknown as { MonacoEnvironment: unknown }).MonacoEnvironment = { getWorker: () => new EditorWorker() };

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** (Re)defines the Monaco theme from the design tokens, so the editor follows light/dark and the app's colours. */
export function applyTheme(): string {
  const dark = document.documentElement.dataset.theme === "dark";
  const name = dark ? "rbit-dark" : "rbit-light";
  monaco.editor.defineTheme(name, {
    base: dark ? "vs-dark" : "vs",
    inherit: true,
    rules: [],
    colors: {
      "editor.background": css("--bg-elevated") || (dark ? "#232326" : "#ffffff"),
      "editor.foreground": css("--text"),
      "editorLineNumber.foreground": css("--text-faint"),
      "editorLineNumber.activeForeground": css("--text-muted"),
      "editor.lineHighlightBackground": css("--bg-hover"),
      "editor.selectionBackground": css("--accent-soft"),
      "editorCursor.foreground": css("--accent"),
      "editorWidget.background": css("--bg-elevated"),
      "editorWidget.border": css("--border-strong"),
      "diffEditor.insertedLineBackground": dark ? "#1f3a2866" : "#3f7d5826",
      "diffEditor.removedLineBackground": dark ? "#4a222266" : "#b43c3c22",
    },
  });
  monaco.editor.setTheme(name);
  return name;
}

const models = new Map<string, monaco.editor.ITextModel>();

/** One Monaco model per open file, kept while its tab is open so the undo history and folding survive tab switches. */
export function modelFor(path: string, text: string, language: string): monaco.editor.ITextModel {
  let m = models.get(path);
  if (!m || m.isDisposed()) {
    m = monaco.editor.createModel(text, language, monaco.Uri.from({ scheme: "rbit-file", path: `/${path}` }));
    models.set(path, m);
  }
  return m;
}
export function disposeModel(path: string): void {
  models.get(path)?.dispose();
  models.delete(path);
}
export function knownModelPaths(): string[] {
  return [...models.keys()];
}

export { monaco };
