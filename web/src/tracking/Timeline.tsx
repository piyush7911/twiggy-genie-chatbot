import { useQuery } from "@tanstack/react-query";
import { api, label } from "../api";

type Tracking = { status: string; timeline: { status: string; at: string }[] };
const stages = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];
export function useTracking(id: string, initial: string) {
  return useQuery({
    queryKey: ["tracking", id, initial],
    queryFn: ({ signal }) =>
      api<Tracking>("/orders/" + id, undefined, "GET", signal),
    refetchInterval: (q) =>
      ["CANCELLED", "DELIVERED"].includes(q.state.data?.status ?? initial)
        ? false
        : 2000,
  });
}
export function Timeline({
  tracking,
}: {
  tracking: ReturnType<typeof useTracking>;
}) {
  const data = tracking.data;
  if (tracking.error)
    return (
      <button className="link" onClick={() => void tracking.refetch()}>
        Tracking unavailable · Retry
      </button>
    );
  if (!data) return <small role="status">Checking order status…</small>;
  const index = stages.indexOf(data.status);
  return (
    <div className="orderProgress">
      <div className="row spread" aria-live="polite">
        <strong>{label(data.status)}</strong>
        <small>Simulated order</small>
      </div>
      {index >= 0 && (
        <div className="stageBar" aria-hidden>
          {stages.map((stage, i) => (
            <i key={stage} className={i <= index ? "reached" : ""} />
          ))}
        </div>
      )}
      <details>
        <summary>Tracking timeline</summary>
        {data.timeline.map((t) => (
          <div className="timeline" key={t.status}>
            {label(t.status)} · {new Date(t.at).toLocaleTimeString()}
          </div>
        ))}
      </details>
    </div>
  );
}
export function ChatTracking({
  id,
  status,
  cancel,
}: {
  id: string;
  status: string;
  cancel: () => void;
}) {
  const tracking = useTracking(id, status);
  return (
    <div className="panel chatOrderCard stack">
      <Timeline tracking={tracking} />
      {tracking.data &&
        ["PLACED", "ACCEPTED"].includes(tracking.data.status) && (
          <button className="secondary" onClick={cancel}>
            Cancel order
          </button>
        )}
    </div>
  );
}
