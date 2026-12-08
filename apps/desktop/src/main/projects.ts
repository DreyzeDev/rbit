import { randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync, statSync } from "node:fs";
import { basename, dirname, resolve } from "node:path";
import type { Project } from "../shared/types";

/** Project registry persisted as JSON. Writes are atomic (tmp file + rename). */
export class ProjectStore {
  private items: Project[] = [];

  constructor(private readonly file: string) {
    this.items = this.load();
  }

  private load(): Project[] {
    try {
      const raw = JSON.parse(readFileSync(this.file, "utf8"));
      if (!Array.isArray(raw)) return [];
      return raw.filter(
        (p): p is Project =>
          p && typeof p.id === "string" && typeof p.path === "string" && typeof p.name === "string",
      ).map((p) => ({ ...p, pinned: !!p.pinned, lastOpened: Number(p.lastOpened) || 0 }));
    } catch {
      return [];
    }
  }

  private save(): void {
    mkdirSync(dirname(this.file), { recursive: true });
    const tmp = `${this.file}.${process.pid}.tmp`;
    writeFileSync(tmp, JSON.stringify(this.items, null, 2), "utf8");
    renameSync(tmp, this.file);
  }

  list(): Project[] {
    return [...this.items].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.lastOpened - a.lastOpened);
  }

  get(id: string): Project | undefined {
    return this.items.find((p) => p.id === id);
  }

  add(dir: string): Project {
    const path = resolve(dir);
    if (!statSync(path).isDirectory()) throw new Error("not a directory");
    const existing = this.items.find((p) => p.path === path);
    if (existing) {
      existing.lastOpened = Date.now();
      this.save();
      return existing;
    }
    const project: Project = { id: randomUUID(), path, name: basename(path) || path, pinned: false, lastOpened: Date.now() };
    this.items.push(project);
    this.save();
    return project;
  }

  setPinned(id: string, pinned: boolean): void {
    const p = this.get(id);
    if (p) {
      p.pinned = pinned;
      this.save();
    }
  }

  touch(id: string): void {
    const p = this.get(id);
    if (p) {
      p.lastOpened = Date.now();
      this.save();
    }
  }

  /** Removes the project from the list only; files on disk are never touched. */
  remove(id: string): void {
    this.items = this.items.filter((p) => p.id !== id);
    this.save();
  }
}
