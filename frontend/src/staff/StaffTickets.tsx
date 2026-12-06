import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { ticketTopicLabel, when } from "../format";

type Ticket = components["schemas"]["StaffTicketRead"];
type Status = "open" | "closed";

type Props = { onUnauthorized: () => void };

// Open tickets on the left, the selected one on the right, with the customer's
// own words next to the agent's summary.
const StaffTickets = ({ onUnauthorized }: Props) => {
  const [status, setStatus] = useState<Status>("open");
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [selected, setSelected] = useState<Ticket | null>(null);
  const [resolution, setResolution] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Bumped after a change, so the queue loads again.
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let ignore = false; // a newer request replaced this one

    const load = async () => {
      const { data, response } = await api.GET("/staff/tickets", {
        params: { query: { status } },
      });
      if (ignore) return;
      if (response.status === 401) return onUnauthorized();
      if (!data) return setError("Could not load the tickets.");
      setTickets(data);
    };

    load();
    return () => {
      ignore = true;
    };
  }, [status, reloadKey, onUnauthorized]);

  const select = (ticket: Ticket | null) => {
    setSelected(ticket);
    setResolution("");
    setError(null);
    setNotice(null);
  };

  const close = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    const { data, response } = await api.POST("/staff/tickets/{ticket_id}/close", {
      params: { path: { ticket_id: selected.id } },
      body: { resolution },
    });
    setBusy(false);
    if (response.status === 401) return onUnauthorized();
    if (response.status === 409) {
      setError("Not changed: someone already closed this ticket.");
    } else if (!data) {
      setError("Could not close the ticket. Please try again.");
    } else {
      setNotice(`Ticket ${data.id} closed.`);
      setSelected(data);
    }
    setReloadKey((key) => key + 1);
  };

  return (
    <div className="staff-body">
      <section className="queue">
        <label>
          Show
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as Status);
              select(null);
            }}
          >
            <option value="open">Open</option>
            <option value="closed">Closed</option>
          </select>
        </label>
        {tickets === null && <p className="hint">Loading…</p>}
        {tickets?.length === 0 && <p className="hint">Nothing here.</p>}
        <ul>
          {tickets?.map((t) => (
            <li key={t.id}>
              <button
                className={t.id === selected?.id ? "queue-item active" : "queue-item"}
                onClick={() => select(t)}
              >
                <strong>#{t.id}</strong> {t.customer.name} ·{" "}
                {ticketTopicLabel[t.topic] ?? t.topic}
                <div className="hint">{when(t.created_at)}</div>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="detail">
        {notice && <p className="notice">{notice}</p>}
        {error && <p className="error">{error}</p>}
        {!selected && <p className="hint">Choose a ticket.</p>}
        {selected && (
          <>
            <h2>
              Ticket #{selected.id}{" "}
              <span className={`status ${selected.status}`}>{selected.status}</span>
            </h2>
            <p>
              {selected.customer.name} ({selected.customer.email}),{" "}
              {ticketTopicLabel[selected.topic] ?? selected.topic}
              {selected.order_id && `, order ${selected.order_id}`}, opened{" "}
              {when(selected.created_at)}
            </p>

            <h3>Agent's summary</h3>
            <p>{selected.summary}</p>

            {/* Copied by code from the conversation, exactly as the customer wrote it. */}
            <h3>The customer's own words</h3>
            <blockquote className="customer-words">
              {selected.customer_messages}
            </blockquote>

            {selected.status === "open" ? (
              <div className="decision">
                <label>
                  Answer for the customer
                  <textarea
                    value={resolution}
                    onChange={(e) => setResolution(e.target.value)}
                    maxLength={1000}
                    rows={4}
                  />
                </label>
                <button
                  onClick={close}
                  disabled={busy || resolution.trim().length < 3}
                >
                  Close ticket
                </button>
              </div>
            ) : (
              <p>
                Closed{selected.closer && ` by ${selected.closer.name}`}
                {selected.closed_at && `, ${when(selected.closed_at)}`}:{" "}
                “{selected.resolution}”
              </p>
            )}
          </>
        )}
      </section>
    </div>
  );
};

export default StaffTickets;
