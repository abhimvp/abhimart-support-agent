import { useState, type SubmitEvent } from "react";
import type { components } from "./api/schema";

type ReturnableItem = components["schemas"]["ReturnableItemRead"];
export type ReturnChoice = components["schemas"]["ReturnChoice"];
type Condition = ReturnChoice["condition"];

// What the customer has set for one item. The condition starts empty, so the
// customer always chooses it themselves.
type Row = { picked: boolean; quantity: number; condition: Condition | "" };

const key = (item: ReturnableItem) => `${item.order_id}-${item.product_id}`;

const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });

type Props = {
  items: ReturnableItem[];
  busy: boolean;
  onContinue: (selection: ReturnChoice[]) => void;
  onNotNow: () => void;
};

// The return form: the customer picks the items, how many and the condition of
// each. The agent's guesses start ticked; amounts come later, from the server.
const ReturnForm = ({ items, busy, onContinue, onNotNow }: Props) => {
  const [rows, setRows] = useState<Record<string, Row>>(() =>
    Object.fromEntries(
      items.map((item) => [
        key(item),
        { picked: item.suggested, quantity: item.quantity_left, condition: "" },
      ]),
    ),
  );

  const update = (item: ReturnableItem, change: Partial<Row>) =>
    setRows((old) => ({ ...old, [key(item)]: { ...old[key(item)], ...change } }));

  const picked = items.filter((item) => rows[key(item)].picked);
  const ready =
    picked.length > 0 && picked.every((item) => rows[key(item)].condition !== "");

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || busy) return;
    onContinue(
      picked.map((item) => {
        const row = rows[key(item)];
        return {
          order_id: item.order_id,
          product_id: item.product_id,
          quantity: row.quantity,
          condition: row.condition as Condition,
        };
      }),
    );
  };

  return (
    <form className="return-form" onSubmit={handleSubmit}>
      {items.map((item) => {
        const row = rows[key(item)];
        const electronics = item.category === "electronics";
        return (
          <div key={key(item)} className={`return-item ${row.picked ? "picked" : ""}`}>
            <label className="return-pick">
              <input
                type="checkbox"
                checked={row.picked}
                onChange={(e) => update(item, { picked: e.target.checked })}
                disabled={busy}
              />
              <span>
                {item.name} <span className="hint">order {item.order_id}</span>
              </span>
            </label>
            <p className="hint">
              ${item.unit_price} each · return by {shortDate(item.return_by)}
              {electronics &&
                ` (by ${shortDate(item.opened_return_by)} if opened, with a 12% restocking fee)`}
            </p>
            {row.picked && (
              <div className="return-details">
                <label>
                  How many
                  <select
                    value={row.quantity}
                    onChange={(e) => update(item, { quantity: Number(e.target.value) })}
                    disabled={busy}
                  >
                    {Array.from({ length: item.quantity_left }, (_, i) => i + 1).map(
                      (n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ),
                    )}
                  </select>
                </label>
                <label>
                  Condition
                  <select
                    value={row.condition}
                    onChange={(e) =>
                      update(item, { condition: e.target.value as Condition | "" })
                    }
                    disabled={busy}
                  >
                    <option value="">Choose…</option>
                    <option value="unopened">Unopened</option>
                    <option value="opened">Opened</option>
                    <option value="damaged">Arrived damaged</option>
                  </select>
                </label>
              </div>
            )}
          </div>
        );
      })}
      <div className="actions">
        <button type="submit" disabled={!ready || busy}>
          Continue
        </button>
        <button type="button" onClick={onNotNow} disabled={busy}>
          Not now
        </button>
      </div>
    </form>
  );
};

export default ReturnForm;
