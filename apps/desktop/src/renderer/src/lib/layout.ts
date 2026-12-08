/** Panel widths that fit the window. The preferences stay as the user set them; only what is drawn adapts. */
export interface PanelFit { explorer: number; right: number; showExplorer: boolean; showRight: boolean }

const MIN_SIDE = 160;
export const MIN_CENTER = 360; // the editor needs at least this much, or it is unusable

export function fitPanels(total: number, wantExplorer: number, wantRight: number, showExplorer: boolean, showRight: boolean): PanelFit {
  let explorer = showExplorer ? wantExplorer : 0;
  let right = showRight ? wantRight : 0;
  const grips = (showExplorer ? 5 : 0) + (showRight ? 5 : 0);
  let over = explorer + right + grips + MIN_CENTER - total;
  if (over > 0 && right > MIN_SIDE) { const cut = Math.min(over, right - MIN_SIDE); right -= cut; over -= cut; }
  if (over > 0 && explorer > MIN_SIDE) { const cut = Math.min(over, explorer - MIN_SIDE); explorer -= cut; over -= cut; }
  let sr = showRight, se = showExplorer;
  if (over > 0 && sr) { over -= right + 5; right = 0; sr = false; } // too narrow for three columns: the right panel steps aside
  if (over > 0 && se) { explorer = 0; se = false; }
  return { explorer, right, showExplorer: se, showRight: sr };
}
