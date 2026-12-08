import { useEffect, useState } from "react";
import { Button } from "@/components/ui";
import { IconFolder, IconPin, IconSettings, IconSidebar } from "@/components/Icons";
import { ProjectsPage } from "@/pages/Projects";
import { SettingsPage } from "@/pages/Settings";
import { useTheme } from "@/lib/theme";
import { useProjects } from "@/lib/useProjects";

type Page = "projects" | "settings";

export function App() {
  const [page, setPage] = useState<Page>("projects");
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sidebar.collapsed") === "1");
  const [activeId, setActiveId] = useState<string | null>(null);
  const { pref, setPref } = useTheme();
  const store = useProjects();

  useEffect(() => localStorage.setItem("sidebar.collapsed", collapsed ? "1" : "0"), [collapsed]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      if (e.key.toLowerCase() === "b") {
        e.preventDefault();
        setCollapsed((c) => !c);
      } else if (e.key === ",") {
        e.preventDefault();
        setPage("settings");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const open = (id: string) => {
    setActiveId(id);
    setPage("projects");
    void store.touch(id);
  };

  const pinned = (store.projects ?? []).filter((p) => p.pinned);

  return (
    <div className="shell" data-collapsed={collapsed} data-mac={window.rbit.platform === "darwin"}>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="sidebar__top">
          <span className="brand">RBit</span>
          <Button variant="icon" className="btn--ghost" aria-label="Toggle sidebar (Ctrl/Cmd+B)" title="Toggle sidebar (Ctrl/Cmd+B)" onClick={() => setCollapsed((c) => !c)}>
            <IconSidebar />
          </Button>
        </div>
        <nav className="nav">
          <button type="button" className="nav__item" aria-current={page === "projects" ? "page" : undefined} onClick={() => setPage("projects")} title="Projects">
            <IconFolder /> <span className="nav__label">Projects</span>
          </button>
        </nav>
        <div className="sidebar__section">Pinned</div>
        <div className="sidebar__grow nav">
          {pinned.map((p) => (
            <button key={p.id} type="button" className="nav__item" onClick={() => open(p.id)} title={p.path}>
              <IconPin /> <span className="nav__label">{p.name}</span>
            </button>
          ))}
        </div>
        <nav className="nav">
          <button type="button" className="nav__item" aria-current={page === "settings" ? "page" : undefined} onClick={() => setPage("settings")} title="Settings (Ctrl/Cmd+,)">
            <IconSettings /> <span className="nav__label">Settings</span>
          </button>
        </nav>
      </aside>
      <main className="main">
        {page === "settings" ? (
          <SettingsPage theme={pref} onTheme={setPref} />
        ) : (
          <ProjectsPage
            projects={store.projects}
            error={store.error}
            activeId={activeId}
            onAdd={async () => {
              const p = await store.add();
              if (p) open(p.id);
            }}
            onOpen={open}
            onPin={store.pin}
            onRemove={async (id) => {
              if (id === activeId) setActiveId(null);
              await store.remove(id);
            }}
          />
        )}
      </main>
    </div>
  );
}
