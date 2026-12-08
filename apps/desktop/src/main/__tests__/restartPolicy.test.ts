import { describe, expect, it } from "vitest";
import { RestartPolicy } from "../restartPolicy";

describe("RestartPolicy", () => {
  it("allows a few restarts, then gives up", () => {
    const p = new RestartPolicy(3, 60_000);
    expect([p.allow(0), p.allow(1000), p.allow(2000), p.allow(3000)]).toEqual([true, true, true, false]);
  });
  it("forgives crashes older than the window", () => {
    const p = new RestartPolicy(2, 10_000);
    expect(p.allow(0) && p.allow(1)).toBe(true);
    expect(p.allow(5000)).toBe(false);
    expect(p.allow(20_000)).toBe(true);
  });
  it("reset starts over", () => {
    const p = new RestartPolicy(1, 60_000);
    p.allow(0);
    p.reset();
    expect(p.allow(1)).toBe(true);
  });
});
