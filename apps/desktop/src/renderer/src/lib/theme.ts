import { useCallback, useEffect, useState } from "react";

export type ThemePref = "light" | "dark" | "system";

/** Keeps `data-theme` on <html> in sync with the preference stored by the main process. */
export function useTheme() {
  const [pref, setPrefState] = useState<ThemePref>("system");

  const apply = useCallback(async () => {
    document.documentElement.dataset.theme = await window.rbit.theme.resolved();
  }, []);

  useEffect(() => {
    void window.rbit.theme.get().then(setPrefState);
    void apply();
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [apply]);

  const setPref = useCallback(
    async (t: ThemePref) => {
      setPrefState(t);
      await window.rbit.theme.set(t);
      await apply();
    },
    [apply],
  );

  return { pref, setPref };
}
