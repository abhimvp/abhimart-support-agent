export type SseEvent = { event: string; data: string };

// Reads Server-Sent Events from a fetch body. EventSource cannot be used here:
// it only does GET and cannot send the Authorization header.
// A generator has to be a `function*`, so this file breaks the arrow-function convention.
export async function* readEvents(
  stream: ReadableStream<Uint8Array>,
): AsyncGenerator<SseEvent> {
  const reader = stream.getReader();
  // stream: true keeps a multi-byte character (like "…") that is split across
  // two network chunks from turning into garbage.
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    // A network chunk can hold several events, or half of one: only complete
    // events (ending in a blank line) are handled, the rest waits for more data.
    let end = buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        // lines starting with ":" are keep-alive comments and are skipped
      }
      if (data.length > 0) yield { event, data: data.join("\n") };
      end = buffer.indexOf("\n\n");
    }
  }
}
