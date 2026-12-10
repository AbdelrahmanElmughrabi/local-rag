// Incremental parser for a text/event-stream body (the subset the backend sends:
// `event:` and `data:` lines, blank line ends an event). Chunks may split anywhere.

export interface RawEvent {
  event: string;
  data: string;
}

export class SseParser {
  private buffer = "";

  /** Feed a decoded text chunk; returns the events it completed. */
  push(chunk: string): RawEvent[] {
    this.buffer += chunk;
    const events: RawEvent[] = [];
    // Normalise line endings, keeping a trailing lone \r for the next chunk.
    let text = this.buffer.replace(/\r\n/g, "\n");
    let keepCr = false;
    if (text.endsWith("\r")) {
      text = text.slice(0, -1);
      keepCr = true;
    }
    text = text.replace(/\r/g, "\n");
    let end: number;
    while ((end = text.indexOf("\n\n")) !== -1) {
      const block = text.slice(0, end);
      text = text.slice(end + 2);
      const ev = parseBlock(block);
      if (ev) events.push(ev);
    }
    this.buffer = keepCr ? text + "\r" : text;
    return events;
  }
}

function parseBlock(block: string): RawEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  return { event, data: data.join("\n") };
}
