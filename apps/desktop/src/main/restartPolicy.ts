/**
 * When the core of a project dies on its own, Desktop restarts it, but not in a loop: at most `max` restarts
 * inside `windowMs`. A core that keeps crashing is reported as failed instead of being restarted forever.
 * A restart only brings the server back; it never re-runs an interrupted task.
 */
export class RestartPolicy {
  private stamps: number[] = [];
  constructor(private readonly max = 3, private readonly windowMs = 60_000) {}

  allow(now: number): boolean {
    this.stamps = this.stamps.filter((t) => now - t < this.windowMs);
    if (this.stamps.length >= this.max) return false;
    this.stamps.push(now);
    return true;
  }

  reset(): void {
    this.stamps = [];
  }
}
