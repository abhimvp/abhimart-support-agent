import { useEffect, useState } from "react";
import { api } from "./api/client";
import type { components } from "./api/schema";
import { money, refundStatusLabel, ticketTopicLabel, when } from "./format";

type Refund = components["schemas"]["RefundRead"];
type Ticket = components["schemas"]["TicketRead"];

type Props = {
  refreshKey: number; // changes after every chat turn, so the lists reload
  onUnauthorized: () => void;
};

// The customer's refunds and support tickets, with each decision or answer, so
// they see what staff decided without asking the agent.
const Requests = ({ refreshKey, onUnauthorized }: Props) => {
  const [refunds, setRefunds] = useState<Refund[] | null>(null);
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false; // a newer request replaced this one

    const load = async () => {
      const [refundsResult, ticketsResult] = await Promise.all([
        api.GET("/refunds"),
        api.GET("/tickets"),
      ]);
      if (ignore) return;
      if (
        refundsResult.response.status === 401 ||
        ticketsResult.response.status === 401
      ) {
        onUnauthorized();
        return;
      }
      if (!refundsResult.data || !ticketsResult.data) {
        setError("Could not load your refunds and tickets.");
        return;
      }
      setError(null);
      setRefunds(refundsResult.data);
      setTickets(ticketsResult.data);
    };

    load();
    return () => {
      ignore = true;
    };
  }, [refreshKey, onUnauthorized]);

  return (
    <>
      {error && <p className="error">{error}</p>}

      <h2>My refunds</h2>
      {refunds?.length === 0 && <p className="hint">No refunds yet.</p>}
      <ul>
        {refunds?.map((refund) => (
          <li key={refund.id}>
            <div className="order-head">
              <strong>{money(refund.amount)}</strong>
              <span className={`status ${refund.status}`}>
                {refundStatusLabel[refund.status]}
              </span>
            </div>
            <div>
              {refund.items
                .map(
                  (item) =>
                    `${item.quantity} x ${item.product_name} (order ${item.order_id})`,
                )
                .join(", ")}
            </div>
            <div className="hint">Requested {when(refund.created_at)}</div>
            {refund.status === "pending_review" && (
              <div className="hint">Our support team will review it.</div>
            )}
            {refund.decision_reason && (
              <div className="reason">“{refund.decision_reason}”</div>
            )}
          </li>
        ))}
      </ul>

      <h2>Support tickets</h2>
      {tickets?.length === 0 && <p className="hint">No tickets.</p>}
      <ul>
        {tickets?.map((ticket) => (
          <li key={ticket.id}>
            <div className="order-head">
              <strong>
                #{ticket.id} {ticketTopicLabel[ticket.topic] ?? ticket.topic}
              </strong>
              <span className={`status ${ticket.status}`}>{ticket.status}</span>
            </div>
            <div>{ticket.summary}</div>
            <div className="hint">Opened {when(ticket.created_at)}</div>
            {ticket.resolution && (
              <div className="reason">Our answer: “{ticket.resolution}”</div>
            )}
          </li>
        ))}
      </ul>
    </>
  );
};

export default Requests;
