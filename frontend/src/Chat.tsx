import Markdown from "react-markdown";
import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { api } from "./api/client";
import type { components } from "./api/schema";
import Orders from "./Orders";

type PendingAction = components["schemas"]["PendingAction"];

type Message = {
  from: "customer" | "agent";
  text: string;
};

type Props = {
  onLogout: () => void;
};

const Chat = ({ onLogout }: Props) => {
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

  // One request to /chat: either a typed message or a Confirm/Keep answer.
  const send = async (
    body: { message: string } | { confirm: boolean },
    shown: string,
  ) => {
    setMessages((old) => [...old, { from: "customer", text: shown }]);
    setPending(null); // typing or answering always clears the buttons
    setBusy(true);
    setError(null);

    const { data, response } = await api.POST("/chat", {
      body: { ...body, conversation_id: conversationId },
    });

    setBusy(false);
    if (response.status === 401) {
      onLogout(); // token expired: back to login
      return;
    }
    if (response.status === 409) {
      setError("That order is no longer waiting for an answer.");
      return;
    }
    if (!data) {
      setError("Something went wrong. Please try again.");
      return;
    }

    setConversationId(data.conversation_id);
    setPending(data.pending_action ?? null);
    setMessages((old) => [...old, { from: "agent", text: data.reply }]);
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
          </div>
        </header>

        <section className="messages">
          {messages.length === 0 && (
            <p className="hint">
              Ask about an order, a store policy, or cancelling an order.
            </p>
          )}
          {messages.map((message, index) => (
            <div key={index} className={`message ${message.from}`}>
              {message.from === "agent" ? (
                <Markdown>{message.text}</Markdown>
              ) : (
                message.text
              )}
            </div>
          ))}
          {pending && (
            <div className="actions">
              <button
                onClick={() => send({ confirm: true }, "Confirm")}
                disabled={busy}
              >
                Confirm
              </button>
              <button
                onClick={() => send({ confirm: false }, "Keep")}
                disabled={busy}
              >
                Keep
              </button>
            </div>
          )}
          {busy && <p className="hint">Agent is replying…</p>}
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
