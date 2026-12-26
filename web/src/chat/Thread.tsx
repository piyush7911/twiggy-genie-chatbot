import { ChatTracking } from "../tracking/Timeline";
import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  BookmarkCheck,
  Check,
  ChevronDown,
  Plus,
  Square,
  Star,
  ThumbsDown,
  ThumbsUp,
  Volume2,
} from "lucide-react";
import { extractSpokenReply, speakText, stopSpeaking, ttsSupported } from "./tts";
import {
  api,
  explain,
  label,
  money,
  type Entry,
  type Trace,
  type Reply,
  type Prompt,
  type Input,
  type RestaurantChoice,
} from "../api";
import { Genie } from "../Art";
import { DishCard, Summary } from "../ui";

const completed: Record<string, string> = {
  planner: "Analyzed request",
  session_limits: "Session limits",
  guardrail: "Safety check",
  view_cart: "Checked your cart",
  search_restaurants: "Searched menus",
  get_menu: "Checked the menu",
  add_to_cart: "Updated your cart",
  preview_order: "Reviewed your order",
  place_order: "Processed your confirmation",
  track_order: "Checked order status",
  cancel_order: "Processed cancellation",
};
function TraceLog({ events }: { events: Trace[] }) {
  const steps = events.filter((e) => e.type === "tool.finished");
  if (!steps.length) return null;
  return (
    <details className="trace">
      <summary>
        Activity ({steps.length}) <ChevronDown size={14} />
      </summary>
      {steps.map(({ payload }, i) => {
        const title = completed[payload.name ?? ""] ?? payload.name ?? "Step";
        const meta = [
          payload.detail,
          payload.elapsed_ms != null ? `${payload.elapsed_ms} ms` : "",
        ]
          .filter(Boolean)
          .join(" · ");
        return (
          <div key={i} className="row gap">
            {payload.ok ? (
              <>
                <Check size={14} />
                <span>
                  {title}
                  {meta ? ` — ${meta}` : ""}
                </span>
              </>
            ) : (
              <span>
                {title}
                {meta ? ` — ${meta}` : " · Unsuccessful"}
              </span>
            )}
          </div>
        );
      })}
    </details>
  );
}
function DishGrid({
  dishes,
  act,
  interactive = true,
  showBest = true,
}: {
  dishes: Reply & object extends never ? never : NonNullable<Exclude<Reply, string>["choices"]>;
  act?: (v: Input) => void;
  interactive?: boolean;
  showBest?: boolean;
}) {
  return (
    <div className="choices">
      {dishes.map((d, i) => (
        <DishCard item={d} key={d.id} best={showBest && !i}>
          {act && (
            <button
              className="secondary cardAction"
              disabled={!interactive || d.sold_out}
              onClick={() =>
                act({
                  text: `Add ${d.name} (${d.id}) to my cart`,
                })
              }
            >
              <Plus size={14} />
              {d.sold_out ? "Unavailable" : "Add to cart"}
            </button>
          )}
        </DishCard>
      ))}
    </div>
  );
}
function RestaurantGrid({
  restaurants,
  act,
  interactive = true,
}: {
  restaurants: RestaurantChoice[];
  act?: (v: Input) => void;
  interactive?: boolean;
}) {
  return (
    <div className="storesGrid">
      {restaurants.map((s) => (
        <div
          key={s.id}
          className={"storeMini" + (s.memory_tag ? " storeMemory" : "")}
        >
          {s.memory_tag && (
            <div className="cardBadges">
              <span className="cardBadge badgeMemory">
                <BookmarkCheck size={11} />
                {s.memory_tag}
              </span>
            </div>
          )}
          <div className="storeMiniHead">
            <div className="dishTitleRow">
              <strong>{s.name}</strong>
              <span className="idTag">{s.id}</span>
            </div>
            <span className="ratingPill">
              <Star size={11} fill="currentColor" />
              {s.rating.toFixed(1)}
            </span>
          </div>
          <div className="storeMeta">
            {[
              s.cuisine,
              s.min_price_paise != null ? `From ${money(s.min_price_paise)}` : "",
              s.eta_minutes != null ? `${s.eta_minutes}m` : "",
              s.dish_count ? `${s.dish_count} dishes` : "",
            ]
              .filter(Boolean)
              .join(" · ")}
          </div>
          {s.top_dishes && s.top_dishes.length > 0 && (
            <div className="storePopular">
              Popular: {s.top_dishes.map((d) => `${d.name} (${money(d.unit_paise)})`).join(", ")}
            </div>
          )}
          {act && (
            <button
              className="secondary cardAction"
              disabled={!interactive}
              onClick={() => act({ text: `Show menu for ${s.name} (${s.id})` })}
            >
              <BookOpen size={14} />
              Show menu
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
function Answer({
  reply: r,
  act,
  interactive = true,
}: {
  reply: Reply;
  act?: (v: Input) => void;
  interactive?: boolean;
}) {
  if (typeof r === "string") return <p>{r}</p>;
  if (r.code) return <p role="alert">{explain(r.code)}</p>;
  if (r.sections && r.sections.length > 0)
    return (
      <div className="sections stack">
        {r.message && <p>{r.message}</p>}
        {r.restaurants && r.restaurants.length > 0 && (
          <section className="choiceSection">
            <div className="row spread sectionHead">
              <h4>Matching restaurants</h4>
            </div>
            <RestaurantGrid
              restaurants={r.restaurants}
              act={act}
              interactive={interactive}
            />
          </section>
        )}
        {r.sections.map((sec) => (
          <section key={sec.title} className="choiceSection">
            <div className="row spread sectionHead">
              <h4>{sec.title}</h4>
              {sec.has_more && act && (
                <button
                  className="link"
                  disabled={!interactive}
                  onClick={() => act({ text: `Show more options for ${sec.title}` })}
                >
                  Show more
                </button>
              )}
            </div>
            <DishGrid
              dishes={sec.choices}
              act={act}
              interactive={interactive}
              showBest={!sec.is_menu && !sec.is_continuation}
            />
          </section>
        ))}
      </div>
    );
  if (r.choices || r.restaurants) {
    const hasStores = !!(r.restaurants && r.restaurants.length > 0);
    const hasDishes = !!(r.choices && r.choices.length > 0);
    return (
      <div className="stack">
        <p>
          {r.message ||
            (r.meal_period
              ? `Picked for your ${r.meal_period} craving.`
              : "Here’s what I found for you.")}
        </p>
        {hasStores && (
          <>
            {hasDishes && <h5 className="groupLabel">Restaurants</h5>}
            <RestaurantGrid
              restaurants={r.restaurants!}
              act={act}
              interactive={interactive}
            />
          </>
        )}
        {hasDishes && (
          <>
            {hasStores && <h5 className="groupLabel">Dishes</h5>}
            <DishGrid
              dishes={r.choices!}
              act={act}
              interactive={interactive}
              showBest={!r.is_menu && !r.is_continuation}
            />
          </>
        )}
        {r.has_more && act && (
          <button
            className="link"
            disabled={!interactive}
            onClick={() => act({ text: "Show more options" })}
          >
            Show more options
          </button>
        )}
      </div>
    );
  }
  if (r.cart)
    return (
      <>
        <p>
          {r.message ||
            (r.cart.lines.length
              ? "Updated your cart."
              : "Your cart is now empty.")}
        </p>
        {r.cart.lines.length > 0 && <Summary cart={r.cart} />}
        {r.blocking_reasons?.map((s) => (
          <small key={s}>{explain(s)}</small>
        ))}
      </>
    );
  if (r.proposed_swap)
    return (
      <DishCard item={r.proposed_swap}>
        {act && (
          <button
            className="secondary cardAction"
            disabled={!interactive}
            onClick={() => act({ text: "Use the milder one" })}
          >
            Review swap
          </button>
        )}
      </DishCard>
    );
  return (
    <>
      <p>
        {r.message ||
          (r.status
            ? "Order " + label(r.status).toLowerCase()
            : "Check your cart for the latest details.")}
        {r.total_paise != null && " · " + money(r.total_paise)}
      </p>
      {act && r.existing_order && r.can_cancel && (
        <button
          className="secondary"
          onClick={() =>
            act({ button: "cancel", order_id: r.existing_order!.order_id })
          }
        >
          Review cancellation
        </button>
      )}
      {act &&
        r.order_id &&
        r.status &&
        !["CANCELLED", "DELIVERED"].includes(r.status) && (
          <ChatTracking
            id={r.order_id}
            status={r.status}
            cancel={() => act({ button: "cancel", order_id: r.order_id })}
          />
        )}
    </>
  );
}

export function Review({
  prompt: p,
  act,
  busy,
}: {
  prompt: Prompt;
  act: (v: Input) => void;
  busy: boolean;
}) {
  const [now, tick] = useState(Date.now());
  const until = p.expires_at
    ? Math.ceil((Date.parse(p.expires_at) - now) / 1000)
    : null;
  const second = p.stage === 1 && p.quote && p.quote.total_paise > 200000;
  const labelText = p.order_id
    ? "Yes, cancel order"
    : p.action
      ? "Apply cart change"
      : second
        ? "Review again"
        : "Yes, place order";
  const acknowledged = useRef(""),
    [retry, offerRetry] = useState(false);
  useEffect(() => {
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!p.rendered && !busy && acknowledged.current === p.id) {
      offerRetry(true);
      return;
    }
    if (p.rendered || busy || acknowledged.current === p.id) return;
    let frame = 0;
    const acknowledge = () => {
      if (
        document.visibilityState === "visible" &&
        acknowledged.current !== p.id
      ) {
        acknowledged.current = p.id;
        act({ button: "rendered", reply_to_prompt_id: p.id });
      }
    };
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(acknowledge);
    });
    document.addEventListener("visibilitychange", acknowledge);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", acknowledge);
    };
  }, [p.id, busy, p.rendered, act]);
  return (
    <div className="review stack">
      <h3>
        {p.order_id
          ? "Cancel this order?"
          : p.action
            ? "Review cart change"
            : p.stage === 2
              ? "Confirm your high-value order"
              : "Review your order"}
      </h3>
      {p.order_id && <span>Order #{p.order_id.slice(-8)}</span>}
      {p.previous_total_paise != null && (
        <small>Previous total {money(p.previous_total_paise)}</small>
      )}
      {p.quote && <Summary cart={p.quote} />}
      <small>
        Simulated order
        {until !== null &&
          (until > 0
            ? " · Expires in " +
              Math.floor(until / 60) +
              ":" +
              String(until % 60).padStart(2, "0")
            : " · Quote expired")}
        {second && " · Two approvals required"}
      </small>
      {retry && !p.rendered && (
        <button
          disabled={busy}
          onClick={() => act({ button: "rendered", reply_to_prompt_id: p.id })}
        >
          Retry review
        </button>
      )}
      <div className="row wrap">
        <button
          className="secondary"
          disabled={busy || !p.rendered}
          onClick={() => act({ button: "decline", reply_to_prompt_id: p.id })}
        >
          Decline
        </button>
        <button
          className="primary"
          disabled={busy || !p.rendered || (until !== null && until <= 0)}
          onClick={() => act({ button: "confirm", reply_to_prompt_id: p.id })}
        >
          {labelText}
          {p.quote && " · " + money(p.quote.total_paise)}
        </button>
      </div>
    </div>
  );
}
const activity: Record<string, string> = {
  view_cart: "Checking your cart",
  search_restaurants: "Finding matching dishes",
  get_menu: "Checking the menu",
  add_to_cart: "Updating your cart",
  preview_order: "Checking prices and delivery",
  place_order: "Submitting your order",
  track_order: "Checking order status",
  cancel_order: "Requesting cancellation",
};
function Progress({
  events,
  stopping,
  recovering,
}: {
  events: Trace[];
  stopping: boolean;
  recovering: boolean;
}) {
  const latest = events.at(-1);
  const message = stopping
    ? "Stopping response"
    : recovering
      ? "Waiting for your previous request"
      : latest?.type === "tool.started"
        ? activity[latest.payload.name ?? ""] || "Checking details"
        : latest?.type === "cart.updated"
          ? "Refreshing your cart"
          : latest?.type === "quote.ready"
            ? "Preparing your review"
            : latest?.type === "order.placed"
              ? "Getting your receipt"
              : "Working on your request";
  return (
    <div className="generation" role="status">
      <span key={message}>{message}</span>
      <span aria-hidden="true" className="typingDots">
        <i />
        <i />
        <i />
      </span>
    </div>
  );
}
function FeedbackBar({
  cid,
  turnId,
  initial,
  spoken,
}: {
  cid?: string | null;
  turnId: string;
  initial?: "up" | "down" | null;
  spoken: string;
}) {
  const [vote, setVote] = useState<"up" | "down" | null>(initial ?? null);
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => {
    setVote(initial ?? null);
  }, [initial]);
  if (!cid && (!spoken || !ttsSupported())) return null;
  const sendVote = async (next: "up" | "down") => {
    if (!cid) return;
    const val = vote === next ? null : next;
    setVote(val);
    try {
      await api(`/chat/${cid}/turns/${turnId}/feedback`, { feedback: val }, "POST");
    } catch {
      setVote(vote);
    }
  };
  const toggleSpeak = () => {
    if (speaking) {
      stopSpeaking();
      setSpeaking(false);
      return;
    }
    speakText(spoken, {
      onStart: () => setSpeaking(true),
      onEnd: () => setSpeaking(false),
    });
  };
  return (
    <div className="feedbackBar">
      {spoken && ttsSupported() && (
        <button
          type="button"
          className="fbBtn"
          aria-label={speaking ? "Stop reading reply" : "Read reply aloud"}
          aria-pressed={speaking}
          title={speaking ? "Stop speaking" : "Read aloud"}
          onClick={toggleSpeak}
        >
          {speaking ? <Square size={11} fill="currentColor" /> : <Volume2 size={13} />}
        </button>
      )}
      {cid && (
        <>
          <button
            type="button"
            className="fbBtn"
            aria-label="Helpful response"
            aria-pressed={vote === "up"}
            onClick={() => void sendVote("up")}
          >
            <ThumbsUp size={13} />
          </button>
          <button
            type="button"
            className="fbBtn"
            aria-label="Needs improvement"
            aria-pressed={vote === "down"}
            onClick={() => void sendVote("down")}
          >
            <ThumbsDown size={13} />
          </button>
        </>
      )}
    </div>
  );
}

export function Thread({
  cid,
  hasChoices,
  recovering,
  stopping,
  entries,
  pending,
  events,
  act,
  active,
  review,
  voiceOut = false,
}: {
  cid?: string | null;
  recovering: boolean;
  stopping: boolean;
  hasChoices: boolean;
  entries: Entry[];
  pending?: Input;
  events: Trace[];
  act: (v: Input) => void;
  active: boolean;
  review?: Prompt;
  voiceOut?: boolean;
}) {
  const end = useRef<HTMLDivElement>(null);
  const lastSpokenRef = useRef<string | null>(entries.at(-1)?.turn_id ?? null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [
    entries.at(-1)?.revision,
    review?.id,
    pending?.text,
    pending?.button,
    recovering,
  ]);
  useEffect(() => {
    const latest = entries.at(-1);
    if (!latest) {
      lastSpokenRef.current = null;
      return;
    }
    if (!voiceOut || pending || latest.turn_id === lastSpokenRef.current) {
      lastSpokenRef.current = latest.turn_id;
      return;
    }
    lastSpokenRef.current = latest.turn_id;
    const text = extractSpokenReply(latest.reply);
    if (text) speakText(text);
  }, [entries.at(-1)?.turn_id, pending, voiceOut]);
  const visible = entries.filter((e) => e.button !== "rendered");
  const streaming =
    pending && events.find((e) => e.type === "reply.delta")?.payload.reply;
  return (
    <div className="thread">
      {visible.map((e, i) => {
        const last = i === visible.length - 1;
        const staleChoices =
          last &&
          !hasChoices &&
          typeof e.reply !== "string" &&
          !!e.reply.choices?.length;
        return (
          <div className="exchange" key={e.turn_id}>
            {e.text || e.button ? (
              <div className="bubble">{e.text || label(e.button!)}</div>
            ) : null}
            <div className="answer">
              <Genie small />
              <div className="stack">
                <Answer
                  reply={
                    staleChoices
                      ? "These suggestions are out of date. Search again for dishes that match your current preferences."
                      : e.reply
                  }
                  act={act}
                  interactive={active && !pending && !review}
                />
                <div className="row spread answerFoot">
                  <TraceLog
                    events={e.tools ?? (last && !pending ? events : [])}
                  />
                  <FeedbackBar
                    cid={cid}
                    turnId={e.turn_id}
                    initial={e.feedback}
                    spoken={extractSpokenReply(
                      staleChoices
                        ? "These suggestions are out of date. Search again for dishes that match your current preferences."
                        : e.reply,
                    )}
                  />
                </div>
              </div>
            </div>
          </div>
        );
      })}
      {review && <Review prompt={review} act={act} busy={!!pending} />}
      {recovering && (
        <div className="answer">
          <Genie small />
          <Progress events={[]} stopping={stopping} recovering />
        </div>
      )}
      {pending &&
        pending.button !== "rendered" &&
        !entries.some((e) => e.turn_id === events[0]?.turn_id) && (
          <div className="exchange">
            <div className="bubble">
              {pending.text || label(pending.button || "")}
            </div>
            <div className="answer">
              <Genie small />
              <div className="stack" aria-live="polite">
                {streaming ? (
                  <Answer reply={streaming} />
                ) : (
                  <Progress
                    events={events}
                    stopping={stopping}
                    recovering={false}
                  />
                )}
                <TraceLog events={events} />
              </div>
            </div>
          </div>
        )}
      <div ref={end} />
    </div>
  );
}
