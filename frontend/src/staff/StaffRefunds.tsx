import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { components } from "../api/schema";
import { eventLabel, money, refundStatusLabel, when } from "../format";

type Refund = components["schemas"]["StaffRefundRead"];
type Review = components["schemas"]["RefundReviewRead"];
type Status = "pending_review" | "approved" | "rejected";

type Props = { onUnauthorized: () => void };

// The review queue on the left, the selected refund on the right.
const StaffRefunds = ({ onUnauthorized }: Props) => {
  const [status, setStatus] = useState<Status>("pending_review");
  const [refunds, setRefunds] = useState<Refund[] | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Bumped after a change, so the queue loads again.
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let ignore = false; // a newer request replaced this one

    const load = async () => {
      const { data, response } = await api.GET("/staff/refunds", {
        params: { query: { status } },
      });
      if (ignore) return;
      if (response.status === 401) return onUnauthorized();
      if (!data) return setError("Could not load the refunds.");
      setRefunds(data);
    };

    load();
    return () => {
      ignore = true;
    };
  }, [status, reloadKey, onUnauthorized]);

  // Called from clicks, not an effect: one refund with its history.
  const loadReview = async (id: number) => {
    const { data, response } = await api.GET("/staff/refunds/{refund_id}", {
      params: { path: { refund_id: id } },
    });
    if (response.status === 401) return onUnauthorized();
    if (!data) return setError("Could not load that refund.");
    setReview(data);
  };

  const select = (id: number | null) => {
    setSelected(id);
    setReview(null);
    setReason("");
    setError(null);
    setNotice(null);
    if (id !== null) loadReview(id);
  };

  const decide = async (approve: boolean) => {
    if (selected === null) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    const path = { params: { path: { refund_id: selected } } };
    const { data, response, error: failure } = approve
      ? await api.POST("/staff/refunds/{refund_id}/approve", path)
      : await api.POST("/staff/refunds/{refund_id}/reject", {
          ...path,
          body: { reason },
        });
    setBusy(false);
    if (response.status === 401) return onUnauthorized();
    if (response.status === 409) {
      // Someone else decided it first: show what it is now.
      const detail = (failure as { detail?: string } | undefined)?.detail;
      setError(`Not changed: ${detail ?? "it was already decided"}.`);
    } else if (!data) {
      setError("Could not save the decision. Please try again.");
    } else {
      setNotice(
        `Refund ${data.id} ${data.status === "approved" ? "approved" : "rejected"}.`,
      );
    }
    await loadReview(selected);
    setReloadKey((key) => key + 1);
  };

  const refund = review?.refund;
  const canReject = reason.trim().length >= 3;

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
            <option value="pending_review">Waiting for review</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
        </label>
        {refunds === null && <p className="hint">Loading…</p>}
        {refunds?.length === 0 && <p className="hint">Nothing here.</p>}
        <ul>
          {refunds?.map((r) => (
            <li key={r.id}>
              <button
                className={r.id === selected ? "queue-item active" : "queue-item"}
                onClick={() => select(r.id)}
              >
                <strong>#{r.id}</strong> {r.customer.name} · {money(r.amount)}
                <div className="hint">{when(r.created_at)}</div>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="detail">
        {notice && <p className="notice">{notice}</p>}
        {error && <p className="error">{error}</p>}
        {selected === null && <p className="hint">Choose a refund.</p>}
        {refund && review && (
          <>
            <h2>
              Refund #{refund.id}{" "}
              <span className={`status ${refund.status}`}>
                {refundStatusLabel[refund.status]}
              </span>
            </h2>
            <p>
              {refund.customer.name} ({refund.customer.email}), requested{" "}
              {when(refund.created_at)}
            </p>

            <table>
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Order</th>
                  <th>Qty</th>
                  <th>Condition</th>
                  <th>Fee</th>
                  <th>Refund</th>
                </tr>
              </thead>
              <tbody>
                {refund.items.map((item) => (
                  <tr key={`${item.order_id}-${item.product_id}`}>
                    <td>{item.product_name}</td>
                    <td>{item.order_id}</td>
                    <td>{item.quantity}</td>
                    <td>{item.condition}</td>
                    <td>{money(item.restocking_fee)}</td>
                    <td>{money(item.amount)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={4}>Total</td>
                  <td>{money(refund.restocking_fee)}</td>
                  <td>
                    <strong>{money(refund.amount)}</strong>
                  </td>
                </tr>
              </tfoot>
            </table>

            {refund.status === "pending_review" ? (
              <div className="decision">
                <button onClick={() => decide(true)} disabled={busy}>
                  Approve {money(refund.amount)}
                </button>
                <label>
                  Reason for rejecting (the customer sees it)
                  <textarea
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    maxLength={500}
                    rows={3}
                  />
                </label>
                <button onClick={() => decide(false)} disabled={busy || !canReject}>
                  Reject
                </button>
              </div>
            ) : (
              <p>
                {refundStatusLabel[refund.status]}
                {refund.decider ? ` by ${refund.decider.name}` : " at once by the rules"}
                {refund.decided_at && `, ${when(refund.decided_at)}`}
                {refund.decision_reason && `: “${refund.decision_reason}”`}
              </p>
            )}

            <h3>Order history</h3>
            <ul className="events">
              {review.events.map((e, i) => (
                <li key={i}>
                  {when(e.created_at)}: order {e.order_id},{" "}
                  {eventLabel[e.action] ?? e.action} ({e.actor})
                </li>
              ))}
            </ul>

            <h3>This customer's other refunds</h3>
            {review.other_refunds.length === 0 && <p className="hint">None.</p>}
            <ul className="events">
              {review.other_refunds.map((other) => (
                <li key={other.id}>
                  #{other.id}, {when(other.created_at)}: {money(other.amount)},{" "}
                  {refundStatusLabel[other.status]}
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </div>
  );
};

export default StaffRefunds;
