import { Timeline, useTracking } from "./Timeline";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, ReceiptText } from "lucide-react";
import { api, label, money, type Order } from "../api";
import { Summary, LoadingRows } from "../ui";

function statusTone(status: string) {
  if (status === "DELIVERED") return "tag";
  if (status === "CANCELLED") return "tag tagDanger";
  return "tag tagActive";
}

function OrderSummaryItem({
  order: o,
  selected,
  onSelect,
}: {
  order: Order;
  selected: boolean;
  onSelect: () => void;
}) {
  const status = o.status;
  const count =
    o.quote.quantity ||
    o.quote.lines.reduce((s, l) => s + (l.quantity ?? 1), 0);
  return (
    <button
      type="button"
      className={"orderSummaryCard" + (selected ? " selected" : "")}
      aria-pressed={selected}
      onClick={onSelect}
    >
      <div className="row spread">
        <strong>{o.quote.restaurant?.name || "Order"}</strong>
        <span className={statusTone(status)}>{label(status)}</span>
      </div>
      <div className="row spread orderSummaryMeta">
        <small>
          #{o.order_id.slice(-8)} · {count} {count === 1 ? "item" : "items"} ·{" "}
          {new Date(o.created_at).toLocaleString("en-IN", {
            dateStyle: "short",
            timeStyle: "short",
          })}
        </small>
        <span className="orderPrice">
          <b>{money(o.quote.total_paise)}</b>
          <ChevronRight size={14} />
        </span>
      </div>
    </button>
  );
}

function OrderDetail({
  order: o,
  cancel,
}: {
  order: Order;
  cancel: (id: string) => void;
}) {
  const tracking = useTracking(o.order_id, o.status);
  const status = tracking.data?.status || o.status;
  return (
    <article className="panel orderDetail stack">
      <div className="row spread orderHead">
        <small>
          #{o.order_id.slice(-8)} ·{" "}
          {new Date(o.created_at).toLocaleString("en-IN", {
            dateStyle: "medium",
            timeStyle: "short",
          })}
        </small>
        <span className={statusTone(status)}>{label(status)}</span>
      </div>
      <Summary cart={o.quote} />
      <Timeline tracking={tracking} />
      {["PLACED", "ACCEPTED"].includes(status) && (
        <button className="secondary" onClick={() => cancel(o.order_id)}>
          Cancel order
        </button>
      )}
    </article>
  );
}
export function Orders({ cancel }: { cancel: (id: string) => void }) {
  const [offset, page] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const orders = useQuery({
    queryKey: ["orders", offset],
    queryFn: () => api<Order[]>("/orders?limit=10&offset=" + offset),
    refetchInterval: (q) =>
      q.state.data?.some(
        (o) => !["DELIVERED", "CANCELLED"].includes(o.status),
      )
        ? 3000
        : false,
  });
  useEffect(() => {
    const list = orders.data;
    if (!list?.length) {
      setSelectedId(null);
      return;
    }
    if (!selectedId || !list.some((o) => o.order_id === selectedId)) {
      setSelectedId(list[0].order_id);
    }
  }, [orders.data, selectedId]);
  const selected = orders.data?.find((o) => o.order_id === selectedId) ?? orders.data?.[0];
  return (
    <div className="content wide ordersPage stack">
      <div className="row spread ordersHeader">
        <div>
          <h2>Orders</h2>
          <small>
            Simulated orders · Stages update every 10s · Cancellation open for
            first 20s.
          </small>
        </div>
      </div>
      {orders.isPending ? (
        <LoadingRows label="Loading orders…" />
      ) : orders.error ? (
        <div className="stack">
          <p role="alert">{orders.error.message}</p>
          <button className="secondary" onClick={() => void orders.refetch()}>
            Try again
          </button>
        </div>
      ) : orders.data.length ? (
        <div className="ordersSplit">
          <div className="ordersList stack">
            {orders.data.map((o) => (
              <OrderSummaryItem
                key={o.order_id}
                order={o}
                selected={o.order_id === selected?.order_id}
                onSelect={() => setSelectedId(o.order_id)}
              />
            ))}
          </div>
          {selected && (
            <div className="orderDetailWrap">
              <OrderDetail order={selected} cancel={cancel} />
            </div>
          )}
        </div>
      ) : (
        <div className="empty stack">
          <ReceiptText size={44} />
          No orders here yet.
        </div>
      )}
      <div className="row">
        {!!offset && (
          <button className="secondary" onClick={() => page(offset - 10)}>
            Newer
          </button>
        )}
        {orders.data?.length === 10 && (
          <button className="secondary" onClick={() => page(offset + 10)}>
            Older
          </button>
        )}
      </div>
    </div>
  );
}
