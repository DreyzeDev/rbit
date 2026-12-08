/// <reference types="vite/client" />
declare module "monaco-editor/editor/editor.api.js" {
  import * as monaco from "monaco-editor";
  export = monaco;
}
declare module "monaco-editor/*";
