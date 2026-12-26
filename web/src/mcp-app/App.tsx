import { useApp, useHostStyles } from "@modelcontextprotocol/ext-apps/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

interface RestaurantInfo {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
}

interface DishInfo {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_paise: number;
  prep_minutes: number;
  rating: number;
  eta_minutes: number;
}

interface RestaurantMatch extends RestaurantInfo {
  dishes: DishInfo[];
}

interface CartLine extends DishInfo {
  quantity: number;
  amount_paise: number;
}

interface Cart {
  cart_id: string;
  version: number;
  restaurant: RestaurantInfo | null;
  lines: CartLine[];
  quantity: number;
  total_paise: number;
  currency: string;
  eta_minutes: number | null;
  destination: string;
  approximate: boolean;
  constraints?: Record<string, unknown>;
}

interface MealProposal {
  proposal_id: string;
  expires_at: string;
  previous_total_paise: number;
  cart: Cart;
  requires_switch: boolean;
}

interface UsualItem extends DishInfo {
  restaurant?: string;
  evidence?: string;
  orders?: number;
}

interface MatchesPayload {
  proposals?: MealProposal[];
  meal_period?: string | null;
  restaurants: RestaurantMatch[];
  next_cursor?: string | null;
  empty_reason?: string | null;
}

interface MenuPayload {
  restaurant: RestaurantInfo;
  dishes: DishInfo[];
  next_cursor?: string | null;
}

interface BasketPayload {
  cart: Cart;
  blocking_reasons: string[];
  changed?: boolean;
  usual?: UsualItem[];
}

interface ReviewedPayload {
  confirmation_id: string;
  expires_at: string;
  quote: Cart;
  requires_second_confirmation: boolean;
}

interface OrderPayload {
  status: string;
  challenge_id?: string | null;
  quote?: Cart | null;
  order_id?: string | null;
  total_paise?: number | null;
  eta_minutes?: number | null;
  timeline?: Array<{ status: string; at: string }>;
  updated_at?: string;
  changed?: boolean;
}

type ToolPayload =
  | MatchesPayload
  | MenuPayload
  | BasketPayload
  | ReviewedPayload
  | OrderPayload
  | Record<string, unknown>;

const ORDER_STAGES = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
] as const;

const TERMINAL_STATUSES = new Set(["DELIVERED", "CANCELLED"]);

function formatRupees(paise: number | null | undefined): string {
  if (typeof paise !== "number") return "₹0";
  return `₹${Math.round(paise / 100)}`;
}

function dietBadgeClass(vegType: string): string {
  if (vegType === "veg") return "tg-pill tg-pill-veg";
  if (vegType === "egg") return "tg-pill tg-pill-egg";
  return "tg-pill tg-pill-nonveg";
}

function dietLabel(dish: Pick<DishInfo, "veg_type" | "jain_friendly">): string {
  const base =
    dish.veg_type === "veg" ? "Veg" : dish.veg_type === "egg" ? "Egg" : "Non-veg";
  return dish.jain_friendly ? `${base} · Jain` : base;
}

function parseErrorText(result: { content?: Array<{ type: string; text?: string }> }): string {
  const block = result.content?.find((item) => item.type === "text" && item.text);
  if (!block?.text) return "Request failed";
  try {
    const parsed = JSON.parse(block.text) as { code?: string; message?: string; detail?: string };
    return parsed.message || parsed.code || parsed.detail || block.text;
  } catch {
    return block.text;
  }
}

function isMatches(data: ToolPayload | null): data is MatchesPayload {
  return Boolean(data && "restaurants" in data && Array.isArray(data.restaurants));
}

function isMenu(data: ToolPayload | null): data is MenuPayload {
  return Boolean(data && "restaurant" in data && "dishes" in data && !("cart" in data));
}

function isBasket(data: ToolPayload | null): data is BasketPayload {
  return Boolean(data && "cart" in data && data.cart);
}

function isReviewed(data: ToolPayload | null): data is ReviewedPayload {
  return Boolean(data && "confirmation_id" in data && "quote" in data);
}

function isOrder(data: ToolPayload | null): data is OrderPayload {
  return Boolean(
    data &&
      ("order_id" in data ||
        ("status" in data && data.status === "SECOND_CONFIRMATION_REQUIRED")),
  );
}

export function McpApp() {
  const [payload, setPayload] = useState<ToolPayload | null>(null);
  const [history, setHistory] = useState<ToolPayload[]>([]);
  const [lastInput, setLastInput] = useState<Record<string, unknown>>({});
  const [lastConfirmationId, setLastConfirmationId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "error" | "warn" | "info"; text: string } | null>(
    null,
  );
  const appRef = useRef<ReturnType<typeof useApp>["app"]>(null);

  const applyToolResult = useCallback(
    (result: { isError?: boolean; structuredContent?: unknown; content?: Array<{ type: string; text?: string }> }, pushHistory = false) => {
      if (result.isError) {
        setNotice({ kind: "error", text: parseErrorText(result) });
        return;
      }
      const next = (result.structuredContent ?? null) as ToolPayload | null;
      if (!next) {
        setNotice({ kind: "info", text: parseErrorText(result) });
        return;
      }
      setNotice(null);
      if ("confirmation_id" in next && typeof next.confirmation_id === "string") {
        setLastConfirmationId(next.confirmation_id);
      }
      setPayload((prev) => {
        if (pushHistory && prev) {
          setHistory((stack) => [...stack.slice(-4), prev]);
        }
        return next;
      });
    },
    [],
  );

  const { app, isConnected, error } = useApp({
    appInfo: { name: "Twiggy Genie", version: "1.0.0" },
    capabilities: {},
    onAppCreated: (created) => {
      created.ontoolinput = ({ arguments: args }) => {
        setLastInput((args ?? {}) as Record<string, unknown>);
        setNotice(null);
      };
      created.ontoolresult = (result) => {
        setHistory([]);
        applyToolResult(
          result as {
            isError?: boolean;
            structuredContent?: unknown;
            content?: Array<{ type: string; text?: string }>;
          },
          false,
        );
      };
      created.onerror = (err) => {
        setNotice({ kind: "error", text: err.message });
      };
    },
  });

  appRef.current = app;
  useHostStyles(app, app?.getHostContext());

  const syncContext = useCallback(async (summary: string) => {
    const client = appRef.current;
    if (!client || !client.getHostCapabilities()?.updateModelContext) return;
    try {
      await client.updateModelContext({ content: [{ type: "text", text: summary }] });
    } catch {
      // Context updates are best-effort hints for the host conversation.
    }
  }, []);

  const runTool = useCallback(
    async (
      name: string,
      args: Record<string, unknown>,
      options: { pushHistory?: boolean; mergeKey?: "dishes" | "restaurants"; contextNote?: string } = {},
    ) => {
      const client = appRef.current;
      if (!client) return;
      setBusy(true);
      setNotice(null);
      try {
        const result = await client.callServerTool({ name, arguments: args });
        if (result.isError) {
          setNotice({ kind: "error", text: parseErrorText(result as { content?: Array<{ type: string; text?: string }> }) });
          return;
        }
        const next = (result.structuredContent ?? null) as ToolPayload | null;
        if (!next) return;

        if ("confirmation_id" in next && typeof next.confirmation_id === "string") {
          setLastConfirmationId(next.confirmation_id);
        }

        if (options.mergeKey === "restaurants" && isMatches(next) && isMatches(payload)) {
          setPayload({
            ...next,
            restaurants: [...payload.restaurants, ...next.restaurants],
          });
        } else if (options.mergeKey === "dishes" && isMenu(next) && isMenu(payload)) {
          setPayload({
            ...next,
            dishes: [...payload.dishes, ...next.dishes],
          });
        } else {
          applyToolResult(
            result as {
              isError?: boolean;
              structuredContent?: unknown;
              content?: Array<{ type: string; text?: string }>;
            },
            Boolean(options.pushHistory),
          );
        }

        if (options.contextNote) {
          await syncContext(options.contextNote);
        }
      } catch (err) {
        setNotice({
          kind: "error",
          text: err instanceof Error ? err.message : "Action failed",
        });
      } finally {
        setBusy(false);
      }
    },
    [applyToolResult, payload, syncContext],
  );

  // Auto-refresh live simulated order status every 5 seconds until terminal.
  const activeOrderId = isOrder(payload) ? payload.order_id ?? null : null;
  const activeOrderStatus = isOrder(payload) ? payload.status : null;
  useEffect(() => {
    if (!activeOrderId || !activeOrderStatus || TERMINAL_STATUSES.has(activeOrderStatus)) {
      return;
    }
    const timer = window.setInterval(() => {
      void runTool("track_order", { order_id: activeOrderId });
    }, 5000);
    return () => window.clearInterval(timer);
  }, [activeOrderId, activeOrderStatus, runTool]);

  const dishRestaurantMap = useMemo(() => {
    const map = new Map<string, string>();
    if (isMatches(payload)) {
      for (const rest of payload.restaurants) {
        map.set(rest.id, rest.name);
      }
    }
    return map;
  }, [payload]);

  const flatMatches = useMemo(() => {
    if (!isMatches(payload)) return [];
    const seen = new Set<string>();
    const list: DishInfo[] = [];
    for (const rest of payload.restaurants) {
      for (const dish of rest.dishes) {
        if (!seen.has(dish.id)) {
          seen.add(dish.id);
          list.push(dish);
        }
      }
    }
    return list;
  }, [payload]);

  if (error) {
    return (
      <div className="tg-shell">
        <div className="tg-banner tg-banner-error">Connection error: {error.message}</div>
      </div>
    );
  }

  if (!isConnected) {
    return (
      <div className="tg-shell">
        <div className="tg-banner tg-banner-info">Connecting to Twiggy Genie...</div>
      </div>
    );
  }

  return (
    <div className="tg-shell">
      <div className="tg-topbar">
        <div className="tg-brand">
          <span className="tg-dot" aria-hidden="true" />
          <span>Twiggy Genie</span>
        </div>
        <div className="tg-actions-row">
          {history.length > 0 && (
            <button
              type="button"
              className="tg-btn tg-btn-sm"
              disabled={busy}
              onClick={() => {
                const prev = history[history.length - 1];
                setHistory((stack) => stack.slice(0, -1));
                setPayload(prev);
                setNotice(null);
              }}
            >
              ← Back
            </button>
          )}
          <button
            type="button"
            className="tg-btn tg-btn-sm"
            disabled={busy}
            onClick={() => void runTool("view_cart", { include_usual: true }, { pushHistory: true })}
          >
            View Cart
          </button>
        </div>
      </div>

      {notice && (
        <div className={`tg-banner tg-banner-${notice.kind}`}>
          <span>{notice.text}</span>
          {notice.text.includes("RESTAURANT_SWITCH") && (
            <button
              type="button"
              className="tg-btn tg-btn-sm"
              style={{ marginLeft: 8 }}
              disabled={busy}
              onClick={() => void runTool("view_cart", {}, { pushHistory: true })}
            >
              Open Cart
            </button>
          )}
        </div>
      )}

      {!payload && (
        <div className="tg-banner tg-banner-info">Waiting for restaurant or order data...</div>
      )}

      {isMatches(payload) && (
        <>
          {payload.proposals && payload.proposals.length > 0 && (
            <>
              <div className="tg-section-title">
                Meal Plans {payload.meal_period ? `· ${payload.meal_period}` : ""}
              </div>
              <div className="tg-grid">
                {payload.proposals.map((prop) => (
                  <div className="tg-card" key={prop.proposal_id}>
                    <div className="tg-card-head">
                      <div className="tg-title">{prop.cart.restaurant?.name ?? "Meal Plan"}</div>
                      <div className="tg-price">{formatRupees(prop.cart.total_paise)}</div>
                    </div>
                    <div className="tg-meta">
                      {prop.cart.lines.map((l) => `${l.quantity}× ${l.name}`).join(", ")}
                    </div>
                    <button
                      type="button"
                      className="tg-btn tg-btn-primary tg-btn-sm"
                      disabled={busy}
                      onClick={() =>
                        void runTool(
                          "add_to_cart",
                          {
                            operation: prop.requires_switch ? "replace_cart" : "patch",
                            proposal_id: prop.proposal_id,
                            expected_version: prop.cart.version,
                            acknowledge_switch: prop.requires_switch,
                          },
                          {
                            pushHistory: true,
                            contextNote: `User applied meal proposal ${prop.proposal_id} to cart`,
                          },
                        )
                      }
                    >
                      {prop.requires_switch ? "Switch Cart & Apply" : "Apply Meal Plan"}
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}

          {payload.restaurants.length > 0 ? (
            <>
              <div className="tg-section-title">Restaurants ({payload.restaurants.length})</div>
              <div className="tg-grid">
                {payload.restaurants.map((rest) => (
                  <div className="tg-card" key={rest.id}>
                    <div className="tg-card-head">
                      <div className="tg-title">{rest.name}</div>
                      <span className="tg-pill">{rest.id}</span>
                    </div>
                    <div className="tg-meta">
                      <span>★ {rest.rating.toFixed(1)}</span>
                      <span>· {rest.cuisine}</span>
                      <span>· {rest.is_open ? "Open" : "Closed"}</span>
                    </div>
                    <button
                      type="button"
                      className="tg-btn tg-btn-sm"
                      disabled={busy}
                      onClick={() =>
                        void runTool(
                          "get_menu",
                          { restaurant_id: rest.id },
                          { pushHistory: true },
                        )
                      }
                    >
                      Show menu
                    </button>
                  </div>
                ))}
              </div>

              {flatMatches.length > 0 && (
                <>
                  <div className="tg-section-title">Dishes ({flatMatches.length})</div>
                  <div className="tg-grid">
                    {flatMatches.map((dish, idx) => (
                      <div className="tg-card" key={dish.id}>
                        <div className="tg-card-head">
                          <div className="tg-title">{dish.name}</div>
                          <div className="tg-price">{formatRupees(dish.unit_paise)}</div>
                        </div>
                        <div className="tg-badges">
                          {idx === 0 && <span className="tg-pill tg-pill-best">Best match</span>}
                          <span className="tg-pill">{dish.id}</span>
                          <span className={dietBadgeClass(dish.veg_type)}>{dietLabel(dish)}</span>
                        </div>
                        <div className="tg-meta">
                          <span>{dishRestaurantMap.get(dish.restaurant_id) ?? dish.restaurant_id}</span>
                          <span>★ {dish.rating.toFixed(1)}</span>
                          <span>{dish.eta_minutes}m</span>
                          <span>Spice {dish.spice_level}/5</span>
                        </div>
                        <div className="tg-meta">
                          Allergens: {dish.allergens.length ? dish.allergens.join(", ") : "None"}
                        </div>
                        <button
                          type="button"
                          className="tg-btn tg-btn-primary tg-btn-sm"
                          disabled={busy}
                          onClick={() =>
                            void runTool(
                              "add_to_cart",
                              { operation: "add", dish_id: dish.id, quantity: 1 },
                              {
                                pushHistory: true,
                                contextNote: `User added ${dish.name} (${dish.id}) to cart`,
                              },
                            )
                          }
                        >
                          + Add to cart
                        </button>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {payload.next_cursor && (
                <button
                  type="button"
                  className="tg-btn"
                  disabled={busy}
                  onClick={() =>
                    void runTool(
                      "search_restaurants",
                      { ...lastInput, cursor: payload.next_cursor },
                      { mergeKey: "restaurants" },
                    )
                  }
                >
                  Load more restaurants
                </button>
              )}
            </>
          ) : (
            <div className="tg-banner tg-banner-info">
              No matching restaurants found{payload.empty_reason ? ` (${payload.empty_reason})` : ""}.
            </div>
          )}
        </>
      )}

      {isMenu(payload) && (
        <>
          <div className="tg-card">
            <div className="tg-card-head">
              <div>
                <div className="tg-title">
                  {payload.restaurant.name} · {payload.restaurant.id}
                </div>
                <div className="tg-meta">
                  <span>{payload.restaurant.cuisine}</span>
                  <span>★ {payload.restaurant.rating.toFixed(1)}</span>
                  <span>{payload.restaurant.open_hours}</span>
                </div>
              </div>
              <span className={payload.restaurant.is_open ? "tg-pill tg-pill-veg" : "tg-pill tg-pill-nonveg"}>
                {payload.restaurant.is_open ? "Open" : "Closed"}
              </span>
            </div>
          </div>

          <div className="tg-grid">
            {payload.dishes.map((dish) => (
              <div className="tg-card" key={dish.id}>
                <div className="tg-card-head">
                  <div className="tg-title">{dish.name}</div>
                  <div className="tg-price">{formatRupees(dish.unit_paise)}</div>
                </div>
                <div className="tg-badges">
                  <span className="tg-pill">{dish.id}</span>
                  <span className={dietBadgeClass(dish.veg_type)}>{dietLabel(dish)}</span>
                </div>
                <div className="tg-meta">
                  <span>★ {dish.rating.toFixed(1)}</span>
                  <span>{dish.eta_minutes}m</span>
                  <span>Spice {dish.spice_level}/5</span>
                </div>
                <div className="tg-meta">
                  Allergens: {dish.allergens.length ? dish.allergens.join(", ") : "None"}
                </div>
                <button
                  type="button"
                  className="tg-btn tg-btn-primary tg-btn-sm"
                  disabled={busy || !payload.restaurant.is_open}
                  onClick={() =>
                    void runTool(
                      "add_to_cart",
                      { operation: "add", dish_id: dish.id, quantity: 1 },
                      {
                        pushHistory: true,
                        contextNote: `User added ${dish.name} (${dish.id}) from ${payload.restaurant.name}`,
                      },
                    )
                  }
                >
                  {payload.restaurant.is_open ? "+ Add to cart" : "Restaurant closed"}
                </button>
              </div>
            ))}
          </div>

          {payload.next_cursor && (
            <button
              type="button"
              className="tg-btn"
              disabled={busy}
              onClick={() =>
                void runTool(
                  "get_menu",
                  { restaurant_id: payload.restaurant.id, cursor: payload.next_cursor },
                  { mergeKey: "dishes" },
                )
              }
            >
              Show more menu items
            </button>
          )}
        </>
      )}

      {isBasket(payload) && (
        <>
          <div className="tg-card">
            <div className="tg-card-head">
              <div>
                <div className="tg-title">
                  {payload.cart.restaurant ? payload.cart.restaurant.name : "Your Cart"}
                </div>
                <div className="tg-meta">
                  <span>{payload.cart.destination}</span>
                  {payload.cart.eta_minutes != null && <span>· {payload.cart.eta_minutes}m ETA</span>}
                  <span>· v{payload.cart.version}</span>
                </div>
              </div>
              <div className="tg-price">{formatRupees(payload.cart.total_paise)}</div>
            </div>

            {payload.blocking_reasons.length > 0 && (
              <div className="tg-banner tg-banner-warn">
                Checkout blocked: {payload.blocking_reasons.join(", ")}
              </div>
            )}

            {payload.cart.lines.length === 0 ? (
              <div className="tg-meta">Your cart is empty. Pick dishes from search or menu.</div>
            ) : (
              <div>
                {payload.cart.lines.map((line) => (
                  <div className="tg-line" key={line.id}>
                    <div>
                      <div className="tg-title">
                        {line.name} <span className="tg-pill">{line.id}</span>
                      </div>
                      <div className="tg-meta">
                        {formatRupees(line.unit_paise)} each · Subtotal {formatRupees(line.amount_paise)}
                      </div>
                    </div>
                    <div className="tg-qty">
                      <button
                        type="button"
                        className="tg-btn tg-btn-sm"
                        disabled={busy}
                        aria-label={`Decrease ${line.name}`}
                        onClick={() =>
                          void runTool(
                            "add_to_cart",
                            line.quantity <= 1
                              ? {
                                  operation: "remove",
                                  dish_id: line.id,
                                  expected_version: payload.cart.version,
                                }
                              : {
                                  operation: "set",
                                  dish_id: line.id,
                                  quantity: line.quantity - 1,
                                  expected_version: payload.cart.version,
                                },
                            {
                              contextNote: `User updated ${line.name} quantity in cart`,
                            },
                          )
                        }
                      >
                        −
                      </button>
                      <span className="tg-qty-num">{line.quantity}</span>
                      <button
                        type="button"
                        className="tg-btn tg-btn-sm"
                        disabled={busy || line.quantity >= 50}
                        aria-label={`Increase ${line.name}`}
                        onClick={() =>
                          void runTool(
                            "add_to_cart",
                            {
                              operation: "set",
                              dish_id: line.id,
                              quantity: line.quantity + 1,
                              expected_version: payload.cart.version,
                            },
                            {
                              contextNote: `User updated ${line.name} quantity in cart`,
                            },
                          )
                        }
                      >
                        +
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {payload.cart.lines.length > 0 && (
              <div className="tg-footer-bar">
                <div className="tg-title">Total: {formatRupees(payload.cart.total_paise)}</div>
                <button
                  type="button"
                  className="tg-btn tg-btn-primary"
                  disabled={busy || payload.blocking_reasons.length > 0}
                  onClick={() =>
                    void runTool(
                      "preview_order",
                      { expected_version: payload.cart.version },
                      { pushHistory: true },
                    )
                  }
                >
                  Preview Order
                </button>
              </div>
            )}
          </div>

          {payload.usual && payload.usual.length > 0 && (
            <>
              <div className="tg-section-title">Your usuals</div>
              <div className="tg-grid">
                {payload.usual.map((item) => (
                  <div className="tg-card" key={item.id}>
                    <div className="tg-card-head">
                      <div className="tg-title">{item.name}</div>
                      <div className="tg-price">{formatRupees(item.unit_paise)}</div>
                    </div>
                    <div className="tg-meta">
                      {item.restaurant ?? item.restaurant_id} · {item.evidence ?? "past order"}
                    </div>
                    <button
                      type="button"
                      className="tg-btn tg-btn-sm"
                      disabled={busy}
                      onClick={() =>
                        void runTool("add_to_cart", {
                          operation: "add",
                          dish_id: item.id,
                          quantity: 1,
                          expected_version: payload.cart.version,
                        })
                      }
                    >
                      + Add usual
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}
        </>
      )}

      {isReviewed(payload) && (
        <div className="tg-card">
          <div className="tg-card-head">
            <div>
              <div className="tg-title">Order Preview</div>
              <div className="tg-meta">
                {payload.quote.restaurant?.name} · {payload.quote.eta_minutes ?? "—"}m ETA
              </div>
            </div>
            <div className="tg-price">{formatRupees(payload.quote.total_paise)}</div>
          </div>

          {payload.requires_second_confirmation && (
            <div className="tg-banner tg-banner-warn">
              This order exceeds ₹2,000. Clicking Place Order will prompt one extra confirmation.
            </div>
          )}

          <div>
            {payload.quote.lines.map((line) => (
              <div className="tg-line" key={line.id}>
                <span>
                  {line.quantity}× {line.name}
                </span>
                <span className="tg-price">{formatRupees(line.amount_paise)}</span>
              </div>
            ))}
          </div>

          <div className="tg-footer-bar">
            <button
              type="button"
              className="tg-btn"
              disabled={busy}
              onClick={() => void runTool("view_cart", {}, { pushHistory: true })}
            >
              Edit Cart
            </button>
            <button
              type="button"
              className="tg-btn tg-btn-primary"
              disabled={busy}
              onClick={() =>
                void runTool(
                  "place_order",
                  { confirmation_id: payload.confirmation_id },
                  {
                    pushHistory: true,
                    contextNote: `User submitted preview ${payload.confirmation_id}`,
                  },
                )
              }
            >
              Confirm & Place Order ({formatRupees(payload.quote.total_paise)})
            </button>
          </div>
        </div>
      )}

      {isOrder(payload) && payload.status === "SECOND_CONFIRMATION_REQUIRED" && payload.challenge_id && (
        <div className="tg-card">
          <div className="tg-title">High-Value Order Confirmation</div>
          <div className="tg-banner tg-banner-warn">
            Order total is {formatRupees(payload.quote?.total_paise)} (above ₹2,000). Confirm again
            to place this order.
          </div>
          <div className="tg-footer-bar">
            <button
              type="button"
              className="tg-btn"
              disabled={busy}
              onClick={() => void runTool("view_cart", {})}
            >
              Cancel & Edit Cart
            </button>
            <button
              type="button"
              className="tg-btn tg-btn-primary"
              disabled={
                busy ||
                !(
                  lastConfirmationId ??
                  (typeof lastInput.confirmation_id === "string"
                    ? lastInput.confirmation_id
                    : null)
                )
              }
              onClick={() => {
                const confId =
                  lastConfirmationId ??
                  (typeof lastInput.confirmation_id === "string"
                    ? lastInput.confirmation_id
                    : null);
                if (!confId) return;
                void runTool(
                  "place_order",
                  {
                    confirmation_id: confId,
                    challenge_id: payload.challenge_id,
                  },
                  {
                    contextNote: `User completed >₹2,000 confirmation for ${confId}`,
                  },
                );
              }}
            >
              Yes, Place {formatRupees(payload.quote?.total_paise)} Order
            </button>
          </div>
        </div>
      )}

      {isOrder(payload) && payload.status !== "SECOND_CONFIRMATION_REQUIRED" && (
        <div className="tg-card">
          <div className="tg-card-head">
            <div>
              <div className="tg-title">Order {payload.order_id}</div>
              <div className="tg-meta">
                Status: <strong>{payload.status}</strong>
                {payload.eta_minutes != null ? ` · ${payload.eta_minutes}m ETA` : ""}
              </div>
            </div>
            {payload.total_paise != null && (
              <div className="tg-price">{formatRupees(payload.total_paise)}</div>
            )}
          </div>

          {payload.status !== "CANCELLED" && (
            <div className="tg-steps">
              {ORDER_STAGES.map((stage, index) => {
                const currentIdx = ORDER_STAGES.indexOf(
                  payload.status as (typeof ORDER_STAGES)[number],
                );
                const active = currentIdx >= index;
                return (
                  <div className="tg-step" key={stage}>
                    <div className={`tg-step-bar ${active ? "active" : ""}`} />
                    <div className="tg-step-label">{stage.replaceAll("_", " ")}</div>
                  </div>
                );
              })}
            </div>
          )}

          {payload.timeline && payload.timeline.length > 0 && (
            <div className="tg-meta">
              {payload.timeline.map((evt) => (
                <span key={`${evt.status}-${evt.at}`} className="tg-pill">
                  {evt.status} · {new Date(evt.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
                </span>
              ))}
            </div>
          )}

          {payload.order_id && (
            <div className="tg-footer-bar">
              <button
                type="button"
                className="tg-btn tg-btn-sm"
                disabled={busy}
                onClick={() => void runTool("track_order", { order_id: payload.order_id })}
              >
                Refresh Status
              </button>
              {(payload.status === "PLACED" || payload.status === "ACCEPTED") && (
                <button
                  type="button"
                  className="tg-btn tg-btn-danger tg-btn-sm"
                  disabled={busy}
                  onClick={() =>
                    void runTool(
                      "cancel_order",
                      { order_id: payload.order_id },
                      { contextNote: `User cancelled order ${payload.order_id}` },
                    )
                  }
                >
                  Cancel Order
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
