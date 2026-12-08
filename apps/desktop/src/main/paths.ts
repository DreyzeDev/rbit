import { realpathSync } from "node:fs";
import { isAbsolute, relative, resolve, sep } from "node:path";

/**
 * Project-relative path (forward slashes) of `file`, or null when it is not inside `root`.
 * Symlinks are resolved first, so a link that points outside the project is rejected.
 */
export function relativeInside(root: string, file: string): string | null {
  let realRoot: string;
  let realFile: string;
  try {
    realRoot = realpathSync(root);
    realFile = realpathSync(resolve(file));
  } catch {
    return null;
  }
  const rel = relative(realRoot, realFile);
  if (!rel || rel === ".." || rel.startsWith(".." + sep) || isAbsolute(rel)) return null;
  return rel.split(sep).join("/");
}
