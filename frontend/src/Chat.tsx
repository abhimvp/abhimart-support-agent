import Markdown from "react-markdown";
import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { api } from "./api/client";
import type { components } from "./api/schema";
import Orders from "./Orders";
import { readEvents } from "./api/sse";
import ReturnForm, { type ReturnChoice } from "./ReturnForm";

type ChatResponse = components["schemas"]["ChatResponse"];
type PendingAction = components["schemas"]["PendingAction"];

type Message = {
  from: "customer" | "agent";
  text: string;
};

// Returns a new list with the last message's text changed (state is never mutated).
const updateLast = (old: Message[], change: (text: string) => string) => {
  const last = old[old.length - 1];
  return [...old.slice(0, -1), { ...last, text: change(last.text) }];
};

type Props = {
  customerName: string;
  onLogout: () => void;
};

const Chat = ({ customerName, onLogout }: Props) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [turns, setTurns] = useState(0); // next to the other useState lines
  const endRef = useRef<HTMLDivElement>(null);

  // Keep the newest message in view.
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  // One request to /chat: a typed message, a Confirm/Keep answer, or the items
  // picked in the return form.
  const send = async (
    body:
      | { message: string }
      | { confirm: boolean }
      | { selection: ReturnChoice[] },
    shown: string,
  ) => {
    setMessages((old) => [...old, { from: "customer", text: shown }]);
    setPending(null); // typing or answering always clears the buttons
    setBusy(true);
    setError(null);

    const { data: stream, response } = await api.POST("/chat/stream", {
      body: { ...body, conversation_id: conversationId },
      parseAs: "stream",
    });

    if (response.status === 401) {
      setBusy(false);
      onLogout(); // token expired: back to login
      return;
    }
    if (!stream) {
      setBusy(false);
      setError("Something went wrong. Please try again.");
      return;
    }

    // An empty agent bubble that the tokens fill in.
    setMessages((old) => [...old, { from: "agent", text: "" }]);
    let finished = false;
    try {
      for await (const { event, data } of readEvents(stream)) {
        if (event === "token") {
          const text = JSON.parse(data) as string;
          setMessages((old) => updateLast(old, (current) => current + text));
        } else if (event === "done") {
          // The full reply replaces what was streamed: for a cancel it is the
          // question written by code, which was never streamed.
          const result = JSON.parse(data) as ChatResponse;
          setConversationId(result.conversation_id);
          setPending(result.pending_action ?? null);
          setMessages((old) => updateLast(old, () => result.reply));
          finished = true;
        } else if (event === "error") {
          setError("That is no longer waiting for an answer.");
        }
      }
    } catch {
      // the connection dropped mid-reply; handled below
    }

    setBusy(false);
    if (!finished) {
      setMessages((old) =>
        old.filter((m) => m.text !== "" || m.from !== "agent"),
      );
      setError((old) => old ?? "Something went wrong. Please try again.");
      return;
    }
    setTurns((count) => count + 1); // the agent may have changed an order
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    send({ message: text }, text);
  };

  const startNewConversation = () => {
    setMessages([]);
    setConversationId(null);
    setPending(null);
    setError(null);
  };

  // "Keep" fits a cancel; a refund the customer does not want is "Not now".
  const declineLabel = pending?.action === "cancel_order" ? "Keep" : "Not now";

  // The customer's bubble says what they picked, in words.
  const sendSelection = (selection: ReturnChoice[]) => {
    const names = new Map(
      (pending?.items ?? []).map((i) => [`${i.order_id}-${i.product_id}`, i.name]),
    );
    const picked = selection
      .map(
        (c) =>
          `${c.quantity} x ${names.get(`${c.order_id}-${c.product_id}`)} (${c.condition})`,
      )
      .join(", ");
    send({ selection }, `Return ${picked}`);
  };

  return (
    <div className="layout">
      <main className="chat">
        <header>
          <h1>abhimart support</h1>
          <div>
            <button onClick={startNewConversation} disabled={busy}>
              New conversation
            </button>
            <button onClick={onLogout}>Log out</button>
            <span className="hint">{customerName}</span>
          </div>
        </header>

        <section className="messages">
          {messages.length === 0 && (
            <p className="hint">
              Ask about an order or a store policy, cancel an order, or return
              items.
            </p>
          )}
          {messages.map((message, index) =>
            message.text === "" ? null : (
              <div key={index} className={`message ${message.from}`}>
                {message.from === "agent" ? (
                  <Markdown>{message.text}</Markdown>
                ) : (
                  message.text
                )}
              </div>
            ),
          )}
          {pending?.action === "select_refund_items" && pending.items && (
            <ReturnForm
              items={pending.items}
              busy={busy}
              onContinue={sendSelection}
              onNotNow={() => send({ confirm: false }, "Not now")}
            />
          )}
          {pending && pending.action !== "select_refund_items" && (
            <div className="actions">
              <button
                onClick={() => send({ confirm: true }, "Confirm")}
                disabled={busy}
              >
                Confirm
              </button>
              <button
                onClick={() => send({ confirm: false }, declineLabel)}
                disabled={busy}
              >
                {declineLabel}
              </button>
            </div>
          )}
          {busy && messages.at(-1)?.text === "" && (
            <p className="hint">Agent is replying…</p>
          )}
          {error && <p className="error">{error}</p>}
          <div ref={endRef} />
        </section>

        <form className="composer" onSubmit={handleSubmit}>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type a message"
            maxLength={2000}
          />
          <button type="submit" disabled={busy || !input.trim()}>
            Send
          </button>
        </form>
      </main>
      <Orders refreshKey={turns} onUnauthorized={onLogout} />
    </div>
  );
};

export default Chat;
