import { Genie } from "../Art";
import { useState } from "react";
import { Minus, Plus, ArrowRight, Store, Trash2, X } from "lucide-react";
import { api, money, explain, type Basket, type ScopedRule } from "../api";

type Limits = { budget?: number; eta?: number; deadline?: number; rules?: ScopedRule[] };
type Change = { review_id: string; current: Limits; proposed: Limits };
const describe = (l: Limits) => {
  const parts = [
    l.budget != null
      ? `${money(l.budget * 100)} budget`
      : "Account default budget",
  ];
  if (l.eta != null) parts.push(`Max ${l.eta} min`);
  if (l.deadline)
    parts.push(
      `By ${new Date(l.deadline * 1000).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      })}`,
    );
  if (l.eta == null && !l.deadline) parts.push("No time limit");
  return parts.join(" · ");
};
export function LimitsEditor({
  basket,
  busy,
  refresh,
  onConfirmed,
}: {
  basket: Basket;
  busy: boolean;
  refresh: () => void;
  onConfirmed?: () => void;
}) {
  const { cart: c, blocking_reasons: blocks } = basket;
  const rules = c.constraints.rules || [];
  const [change, set] = useState<Change>(),
    [error, fail] = useState(""),
    [feedback, note] = useState(""),
    [saving, wait] = useState(false),
    [scopeType, setScopeType] = useState<ScopedRule["scope_type"]>("cuisine"),
    [targets, setTargets] = useState("Desserts"),
    [ruleBudget, setRuleBudget] = useState(""),
    [ruleEta, setRuleEta] = useState("");
  const lock = busy || saving;

  async function applyDirect(payload: object) {
    wait(true);
    fail("");
    note("");
    try {
      const res = await api<Change>("/cart/limits/review", payload);
      if (res.review_id) {
        await api("/cart/limits/confirm", { review_id: res.review_id });
      }
      set(undefined);
      refresh();
      note("Session rule updated");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }

  async function update(path: string, data: object) {
    wait(true);
    fail("");
    note("");
    try {
      const res = await api<Change>("/cart/" + path, data);
      if (res.review_id) set(res);
      else {
        set(undefined);
        refresh();
        note("Session limits updated");
        onConfirmed?.();
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }

  return (
    <div className="stack">
      <small>
        Active for this chat/cart only:{" "}
        <strong>
          {money(c.constraints.budget * 100)} budget ·{" "}
          {c.constraints.eta ? c.constraints.eta + " min" : "No time limit"}
        </strong>
      </small>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const payload: Record<string, unknown> = {
            expected_version: c.version,
          };
          for (const name of ["max_total", "max_eta_minutes"])
            if (form.get(name)) payload[name] = Number(form.get(name));
          if (Object.keys(payload).length > 1)
            update("limits/review", payload);
          else fail("Enter a budget or a time limit.");
        }}
      >
        <div className="limitFields">
          <label>
            Budget (₹)
            <input name="max_total" type="number" min={1} />
          </label>
          <label>
            Max time (min)
            <input name="max_eta_minutes" type="number" min={1} />
          </label>
        </div>
        <button className="secondary" disabled={lock}>
          Review order limits
        </button>
        {change && (
          <div className="review stack">
            <small>From {describe(change.current)}</small>
            <strong>To {describe(change.proposed)}</strong>
            <button
              className="primary"
              type="button"
              disabled={lock}
              onClick={() =>
                update("limits/confirm", { review_id: change.review_id })
              }
            >
              Confirm these limits
            </button>
          </div>
        )}
      </form>
      <div className="stack scopedSection">
        <strong>Individual rules (dish, cuisine, diet or spice)</strong>
        {rules.length > 0 ? (
          <div className="stack">
            {rules.map((r) => (
              <div key={r.id || r.label} className="row spread ruleRow">
                <span>{r.label}</span>
                <button
                  type="button"
                  className="secondary iconSmall"
                  aria-label={`Remove ${r.label}`}
                  disabled={lock}
                  onClick={() =>
                    void applyDirect({
                      expected_version: c.version,
                      rules: rules.filter((item) => item.id !== r.id),
                    })
                  }
                >
                  <X size={14} />
                </button>
              </div>
            ))}
          </div>
        ) : (
          <small>No individual rules yet — add one below or ask Genie in chat.</small>
        )}
        <div className="stack">
          <div className="limitFields">
            <label>
              Scope
              <select
                value={scopeType}
                onChange={(e) => {
                  const next = e.target.value as ScopedRule["scope_type"];
                  setScopeType(next);
                  setTargets(
                    next === "cuisine"
                      ? "Desserts"
                      : next === "veg_type"
                        ? "veg"
                        : next === "spice"
                          ? "spicy"
                          : "Dosa",
                  );
                }}
              >
                <option value="cuisine">Cuisine</option>
                <option value="dish">Dish</option>
                <option value="veg_type">Diet (Veg / Non-veg / Jain)</option>
                <option value="spice">Spice</option>
              </select>
            </label>
            <label>
              Target(s)
              {scopeType === "veg_type" ? (
                <select
                  value={targets}
                  onChange={(e) => setTargets(e.target.value)}
                >
                  <option value="veg">Veg</option>
                  <option value="nonveg">Non-veg</option>
                  <option value="egg">Egg</option>
                  <option value="jain">Jain</option>
                </select>
              ) : scopeType === "spice" ? (
                <select
                  value={targets}
                  onChange={(e) => setTargets(e.target.value)}
                >
                  <option value="spicy">Spicy</option>
                  <option value="mild">Mild</option>
                </select>
              ) : (
                <input
                  type="text"
                  value={targets}
                  onChange={(e) => setTargets(e.target.value)}
                  placeholder={
                    scopeType === "cuisine"
                      ? "Desserts, Chinese"
                      : "Dosa, Gulab Jamun"
                  }
                />
              )}
            </label>
          </div>
          <div className="limitFields">
            <label>
              Max budget (₹)
              <input
                type="number"
                min={1}
                value={ruleBudget}
                onChange={(e) => setRuleBudget(e.target.value)}
              />
            </label>
            <label>
              Max time (min)
              <input
                type="number"
                min={1}
                value={ruleEta}
                onChange={(e) => setRuleEta(e.target.value)}
              />
            </label>
          </div>
          <button
            type="button"
            className="secondary"
            disabled={lock}
            onClick={() => {
              const parsedTargets = targets
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean);
              if (!parsedTargets.length || (!ruleBudget && !ruleEta)) {
                fail("Enter target(s) and at least a budget or time cap.");
                return;
              }
              const nextRule: ScopedRule = {
                scope_type: scopeType,
                targets: parsedTargets,
                ...(ruleBudget ? { max_total: Number(ruleBudget) } : {}),
                ...(ruleEta ? { max_eta_minutes: Number(ruleEta) } : {}),
              };
              const merged = [
                ...rules.filter(
                  (r) =>
                    !(
                      r.scope_type === nextRule.scope_type &&
                      r.targets.join(",") === nextRule.targets.join(",")
                    ),
                ),
                nextRule,
              ];
              void applyDirect({ expected_version: c.version, rules: merged });
              setRuleBudget("");
              setRuleEta("");
            }}
          >
            Add individual rule
          </button>
        </div>
      </div>
      {blocks.includes("SAFETY_REVIEW_REQUIRED") && (
        <details>
          <summary>Review unverified request</summary>
          <p>
            Only withdraw the request if you no longer need that restriction.
            Listed allergens remain excluded.
          </p>
          <button
            className="secondary"
            disabled={lock}
            onClick={() =>
              update("safety/review", {
                expected_version: c.version,
                withdraw_unverified_request: true,
              })
            }
          >
            Withdraw unverified request
          </button>
        </details>
      )}
      {feedback && <small role="status">{feedback}</small>}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function CartPanel({
  basket,
  busy,
  edit,
  browse,
  review,
}: {
  basket: Basket;
  busy: boolean;
  edit: (payload: object) => void;
  browse: () => void;
  review: () => void;
}) {
  const { cart: c, blocking_reasons: blocks } = basket;
  const lock = busy;
  return (
    <div className="stack">
      {c.lines.length ? (
        <>
          <h3 className="merchant row">
            <Store size={18} />
            {c.restaurant?.name}
          </h3>
          {c.lines.map((l) => (
            <div key={l.id} className="cartLine stack">
              <div className="row spread">
                <strong>{l.name}</strong>
                <b>{money(l.amount_paise!)}</b>
              </div>
              <div className="row spread">
                <small>{money(l.unit_paise)} each</small>
                <div className="stepper row">
                  <button
                    disabled={lock}
                    aria-label={"Decrease " + l.name}
                    onClick={() =>
                      edit(
                        l.quantity === 1
                          ? { dish_id: l.id, operation: "remove" }
                          : {
                              dish_id: l.id,
                              operation: "set",
                              quantity: l.quantity! - 1,
                            },
                      )
                    }
                  >
                    {l.quantity === 1 ? <Trash2 /> : <Minus />}
                  </button>
                  <b key={l.quantity} className="quantity">
                    {l.quantity}
                  </b>
                  <button
                    disabled={lock || l.quantity === 50}
                    aria-label={"Increase " + l.name}
                    onClick={() =>
                      edit({
                        dish_id: l.id,
                        operation: "set",
                        quantity: l.quantity! + 1,
                      })
                    }
                  >
                    <Plus />
                  </button>
                </div>
              </div>
            </div>
          ))}
          <div className="row spread cartTotal" aria-live="polite">
            <strong>Total</strong>
            <h2>{money(c.total_paise)}</h2>
          </div>
          <small>
            {c.destination} · Estimated {c.eta_minutes} min
          </small>
          {blocks.map((b) => (
            <p role="alert" key={b}>
              {explain(b)}
            </p>
          ))}
          <button
            className="primary"
            disabled={lock || !!blocks.length}
            onClick={review}
          >
            Review order
          </button>
          <button className="link" onClick={browse}>
            Browse more dishes
          </button>
        </>
      ) : (
        <div className="emptyCart stack">
          <div className="tote" aria-hidden>
            <Genie />
            <svg viewBox="0 0 150 72" fill="none">
              <ellipse cx="75" cy="64" rx="58" ry="6" fill="#f7dbbc" />
              <path
                d="M25 2H125L131 56Q131 64 122 64H28Q19 64 19 56Z"
                fill="#ffad5c"
              />
              <path
                d="M25 2H115L110 58Q109 64 103 64H27Q19 64 19 56Z"
                fill="#ff742f"
              />
              <path
                d="M48 16C48 44 86 44 86 16"
                stroke="#fff8e7"
                strokeWidth="5"
                strokeLinecap="round"
              />
            </svg>
          </div>
          <h3>Your cart is empty</h3>
          <p>Add a dish to get started.</p>
          <button className="primary" onClick={browse}>
            Chat with Genie <ArrowRight size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
