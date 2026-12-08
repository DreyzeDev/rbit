import { describe, expect, it } from "vitest";
import { fitPanels, MIN_CENTER } from "../layout";

describe("fitPanels (narrow windows)", () => {
  it("keeps the user's widths when there is room", () => {
    expect(fitPanels(1400, 240, 340, true, true)).toEqual({ explorer: 240, right: 340, showExplorer: true, showRight: true });
  });
  it("shrinks the right panel first, then the explorer, never below the minimum", () => {
    const f = fitPanels(900, 240, 340, true, true);
    expect(f.showExplorer && f.showRight).toBe(true);
    expect(f.right).toBeLessThan(340);
    expect(900 - f.explorer - f.right - 10).toBeGreaterThanOrEqual(MIN_CENTER);
    expect(f.right).toBeGreaterThanOrEqual(160);
  });
  it("in a very narrow window the right panel steps aside instead of crushing the editor", () => {
    const f = fitPanels(600, 240, 340, true, true);
    expect(f.showRight).toBe(false);
    expect(600 - f.explorer - 5).toBeGreaterThanOrEqual(MIN_CENTER);
  });
  it("hides both side panels when even one does not fit", () => {
    expect(fitPanels(400, 240, 340, true, true)).toMatchObject({ showExplorer: false, showRight: false });
  });
  it("does not touch panels that are off", () => {
    expect(fitPanels(800, 240, 340, false, false)).toEqual({ explorer: 0, right: 0, showExplorer: false, showRight: false });
  });
});
