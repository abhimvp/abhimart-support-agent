import type { components } from "./api/schema";
import { money, when } from "./format";

type OrderCard = components["schemas"]["OrderCard"];

// Orders the agent's tools used this turn, as the database has them now. Written
// by the API, not the model, so they show the real status even if the reply
// gets it wrong.
const OrderCards = ({ cards }: { cards: OrderCard[] }) => (
  <div className="cards">
    {cards.map(({ order }) => (
      <div key={order.id} className="card">
        <div className="order-head">
          <strong>Order #{order.id}</strong>
          <span className={`status ${order.status}`}>{order.status}</span>
        </div>
        <ul>
          {order.items.map((item) => (
            <li key={item.product.name}>
              {item.quantity} x {item.product.name}, {money(item.unit_price)}
            </li>
          ))}
        </ul>
        <div className="hint">
          Placed {when(order.placed_at)} · total {money(order.total)}
        </div>
        {order.delivered_at && (
          <div className="hint">Delivered {when(order.delivered_at)}</div>
        )}
        {!order.delivered_at && order.tracking_number && (
          <div className="hint">
            {order.carrier} tracking {order.tracking_number}
          </div>
        )}
      </div>
    ))}
  </div>
);

export default OrderCards;
