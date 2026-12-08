/** Monaco language id for a file path (by extension, or by well-known file name). */
const BY_EXT: Record<string, string> = {
  js: "javascript", jsx: "javascript", mjs: "javascript", cjs: "javascript",
  ts: "typescript", tsx: "typescript", mts: "typescript", cts: "typescript",
  json: "json", jsonc: "json", json5: "json", webmanifest: "json",
  py: "python", pyi: "python", pyw: "python",
  rb: "ruby", go: "go", rs: "rust", java: "java", kt: "kotlin", kts: "kotlin", swift: "swift", scala: "scala",
  c: "c", h: "c", cc: "cpp", cpp: "cpp", cxx: "cpp", hpp: "cpp", hh: "cpp", cs: "csharp", php: "php", lua: "lua", r: "r",
  html: "html", htm: "html", vue: "html", svelte: "html", xml: "xml", svg: "xml", xsl: "xml",
  css: "css", scss: "scss", sass: "scss", less: "less",
  md: "markdown", markdown: "markdown", mdx: "markdown",
  yml: "yaml", yaml: "yaml", toml: "ini", ini: "ini", cfg: "ini", conf: "ini", properties: "ini",
  sh: "shell", bash: "shell", zsh: "shell", fish: "shell", ps1: "powershell", psm1: "powershell", bat: "bat", cmd: "bat",
  sql: "sql", graphql: "graphql", gql: "graphql", dockerfile: "dockerfile", proto: "protobuf",
  txt: "plaintext", log: "plaintext", csv: "plaintext", env: "plaintext",
};
const BY_NAME: Record<string, string> = {
  dockerfile: "dockerfile", makefile: "shell", gnumakefile: "shell", ".gitignore": "plaintext", ".dockerignore": "plaintext",
  ".bashrc": "shell", ".zshrc": "shell", ".profile": "shell", "cmakelists.txt": "plaintext", gemfile: "ruby", rakefile: "ruby",
};

export function languageForPath(path: string): string {
  const name = (path.split("/").pop() ?? path).toLowerCase();
  if (BY_NAME[name]) return BY_NAME[name];
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "plaintext";
  return BY_EXT[name.slice(dot + 1)] ?? "plaintext";
}

export function baseName(path: string): string {
  return path.split("/").pop() || path;
}
export function parentDir(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i);
}
export function joinPath(dir: string, name: string): string {
  return dir ? `${dir}/${name}` : name;
}
