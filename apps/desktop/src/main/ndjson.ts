/** Incremental NDJSON line splitter; tolerant of chunk boundaries and CRLF. */
export class NdjsonParser {
  private buf = "";

  push(chunk: string): Record<string, unknown>[] {
    this.buf += chunk;
    const out: Record<string, unknown>[] = [];
    let nl: number;
    while ((nl = this.buf.indexOf("\n")) >= 0) {
      const line = this.buf.slice(0, nl).trim();
      this.buf = this.buf.slice(nl + 1);
      if (!line) continue;
      try {
        const v = JSON.parse(line);
        if (v && typeof v === "object") out.push(v as Record<string, unknown>);
      } catch {
        // a malformed line must not kill the stream
      }
    }
    return out;
  }

  flush(): Record<string, unknown>[] {
    const rest = this.buf.trim();
    this.buf = "";
    return rest ? this.push(rest + "\n") : [];
  }
}
