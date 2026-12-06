import { useEffect, useState } from "react";
import { api } from "./api/client";
import type { components } from "./api/schema";
import Requests from "./Requests";

type Order = components["schemas"]["OrderRead"];

type Props = {
  refreshKey: number; // changes after every chat turn, so the list reloads
  onUnauthorized: () => void;
};

const Orders = ({ refreshKey, onUnauthorized }: Props) => {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false; // a newer request replaced this one

    const load = async () => {
      const { data, response } = await api.GET("/orders");
      if (ignore) return;
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!data) {
        setError("Could not load your orders.");
        return;
      }
      setError(null);
      setOrders(data);
    };

    load();
    return () => {
      ignore = true;
    };
  }, [refreshKey, onUnauthorized]);

  return (
    <aside className="orders">
      <h2>My orders</h2>
      {error && <p className="error">{error}</p>}
      {orders === null && !error && <p className="hint">Loading…</p>}
      {orders?.length === 0 && <p className="hint">No orders yet.</p>}
      <ul>
        {orders?.map((order) => (
          <li key={order.id}>
            <div className="order-head">
              <strong>#{order.id}</strong>
              <span className={`status ${order.status}`}>{order.status}</span>
            </div>
            <div className="hint">
              {new Date(order.placed_at).toLocaleDateString()} · ${order.total}
            </div>
            <div>
              {order.items
                .map((item) => `${item.quantity} x ${item.product.name}`)
                .join(", ")}
            </div>
          </li>
        ))}
      </ul>
      <Requests refreshKey={refreshKey} onUnauthorized={onUnauthorized} />
    </aside>
  );
};

export default Orders;
