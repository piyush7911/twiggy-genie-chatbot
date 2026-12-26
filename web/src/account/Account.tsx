import {
  MapPin,
  Pencil,
  KeyRound,
  ReceiptText,
  ChevronRight,
  LogOut,
  House,
  UserRound,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  cities,
  cuisines,
  diets,
  allergens,
  label,
  type Profile,
  type User,
} from "../api";
import { Genie } from "../Art";

export function ProfileFields({
  signup = false,
  profile: p,
  update,
}: {
  signup?: boolean;
  profile: Profile;
  update: (p: Profile) => void;
}) {
  return (
    <>
      {signup && (
        <label>
          City
          <select
            value={p.city}
            onChange={(e) =>
              update({ ...p, city: e.target.value, address: null })
            }
          >
            {cities.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
      )}
      <div className="fields">
        <label>
          Diet
          <select
            value={p.diet}
            onChange={(e) =>
              update({ ...p, diet: e.target.value as Profile["diet"] })
            }
          >
            {Object.entries(diets).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Order budget (₹)
          <input
            required
            min={1}
            max={10000000}
            type="number"
            value={p.budget || ""}
            onChange={(e) => update({ ...p, budget: Number(e.target.value) })}
          />
        </label>
      </div>
      {p.diet === "nonveg_only" && (
        <small>
          Shows non-vegetarian dishes only. Vegetarian and egg-only dishes are
          excluded.
        </small>
      )}
      <fieldset>
        <legend>Allergens to exclude</legend>
        <div className="row wrap gap">
          {allergens.map((a) => (
            <button
              type="button"
              key={a}
              className="chip"
              aria-pressed={p.allergens.includes(a)}
              onClick={() =>
                update({
                  ...p,
                  allergens: p.allergens.includes(a)
                    ? p.allergens.filter((k) => k !== a)
                    : [...p.allergens, a],
                })
              }
            >
              {label(a)}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Favorite cuisines (optional)</legend>
        <div className="row wrap gap">
          {cuisines.map((c) => {
            const active = (p.liked_cuisines || []).includes(c);
            return (
              <button
                type="button"
                key={c}
                className="chip"
                aria-pressed={active}
                onClick={() => {
                  const list = p.liked_cuisines || [];
                  update({
                    ...p,
                    liked_cuisines: active
                      ? list.filter((k) => k !== c)
                      : [...list, c],
                  });
                }}
              >
                {c}
              </button>
            );
          })}
        </div>
      </fieldset>
      <div className="fields">
        <label>
          Likes (dishes or flavors)
          <input
            type="text"
            placeholder="e.g. paneer, dosa, gulab jamun"
            value={(p.likes || []).join(", ")}
            onChange={(e) =>
              update({
                ...p,
                likes: e.target.value
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean),
              })
            }
          />
        </label>
        <label>
          Dislikes (to avoid)
          <input
            type="text"
            placeholder="e.g. mushrooms, bitter gourd"
            value={(p.dislikes || []).join(", ")}
            onChange={(e) =>
              update({
                ...p,
                dislikes: e.target.value
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean),
              })
            }
          />
        </label>
      </div>
      <small>
        Filters use declared ingredients. Cross-contact isn’t verified.
      </small>
    </>
  );
}

export function Auth({
  city,
  done,
}: {
  city: string;
  done: (created: boolean) => Promise<void>;
}) {
  const [signup, mode] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [p, update] = useState<Profile>({
    city,
    budget: 500,
    diet: "nonveg",
    allergens: [],
  });
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const data = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await api(
        signup ? "/auth/signup" : "/auth/login",
        signup ? { ...data, profile: p } : data,
      );
      await done(signup);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={submit}>
      <div className="row">
        <Genie small />
        <strong>
          {signup ? "Set up your food profile" : "Welcome to Twiggy Genie"}
        </strong>
      </div>
      <div className="segment">
        {["Sign in", "Create account"].map((s, i) => (
          <button
            key={s}
            type="button"
            disabled={busy}
            aria-pressed={signup === !!i}
            onClick={() => {
              mode(!!i);
              setError("");
            }}
          >
            {signup === !!i && (
              <motion.span
                className="indicator"
                layoutId="authMode"
                transition={{ type: "spring", stiffness: 440, damping: 38 }}
              />
            )}
            {s}
          </button>
        ))}
      </div>
      <label>
        Email
        <input
          type="email"
          autoComplete="email"
          name="email"
          required
          placeholder="you@example.com"
        />
      </label>
      <label>
        Password
        <input
          type="password"
          required
          autoComplete={signup ? "new-password" : "current-password"}
          name="password"
          minLength={10}
          maxLength={128}
          placeholder="At least 10 characters"
        />
      </label>
      <AnimatePresence>
        {signup && (
          <motion.div
            className="profileReveal"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
          >
            <div className="stack">
              <ProfileFields signup profile={p} update={update} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      {error && <p role="alert">{error}</p>}
      <button disabled={busy} className="primary">
        {busy
          ? signup
            ? "Creating account…"
            : "Signing in…"
          : signup
            ? "Create account"
            : "Sign in"}
      </button>
      <small>Orders are simulated. No payments or real deliveries.</small>
    </form>
  );
}

export type Prefs = {
  version: number;
  opt_in: boolean;
  rank_by: string;
  time_aware: boolean;
  preferred_spice_max: number | null;
};
function RecommendationFields({
  value: p,
  onChange: set,
}: {
  value: Prefs;
  onChange: (next: Prefs) => void;
}) {
  return (
    <div className="prefCard stack">
      <div className="prefHead">
        <div>
          <strong>Recommendation settings</strong>
          <small>
            Applies whenever you search or order. Toggle order learning below to
            control automatic updates.
          </small>
        </div>
      </div>
      <div className="prefOptions stack">
        <div className="fields">
          <label>
            Show first
            <select
              value={p.rank_by}
              onChange={(e) => set({ ...p, rank_by: e.target.value })}
            >
              <option value="rating">Highest rated</option>
              <option value="price">Lowest price</option>
              <option value="eta">Quickest delivery</option>
            </select>
          </label>
          <label>
            Preferred spice level
            <select
              value={p.preferred_spice_max ?? ""}
              onChange={(e) =>
                set({
                  ...p,
                  preferred_spice_max:
                    e.target.value === "" ? null : +e.target.value,
                })
              }
            >
              <option value="">Any</option>
              {[0, 1, 2, 3, 4, 5].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        </div>
        <label className="row toggleRow">
          <input
            type="checkbox"
            checked={p.time_aware}
            onChange={(e) => set({ ...p, time_aware: e.target.checked })}
          />
          <span>Suggest meals by time of day</span>
        </label>
        <label className="row toggleRow">
          <input
            type="checkbox"
            checked={p.opt_in}
            onChange={(e) => set({ ...p, opt_in: e.target.checked })}
          />
          <span>Learn from my past orders (for "usual" picks)</span>
        </label>
        <small>
          When off, Genie only saves preferences you edit here or explicitly ask
          to remember in chat.
        </small>
      </div>
    </div>
  );
}
function Keys() {
  const tokens = useQuery({
    queryKey: ["tokens"],
    queryFn: () => api<{ id: string; expires_at: string }[]>("/me/tokens"),
  });
  const [pending, wait] = useState(false),
    [status, note] = useState("");
  const [token, set] = useState(""),
    [error, fail] = useState("");
  async function change(id?: string) {
    wait(true);
    fail("");
    note("");
    try {
      set("");
      if (id) await api("/me/tokens/" + id, undefined, "DELETE");
      else set((await api<{ token: string }>("/me/tokens", {})).token);
      await tokens.refetch();
      note(id ? "Token revoked" : "Token created");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <details>
      <summary>
        <span className="row">
          <KeyRound size={16} />
          Personal API tokens
        </span>
      </summary>
      <div className="stack">
        <small>Tokens grant access to this account. Keep them private.</small>
        <button
          className="secondary"
          disabled={pending}
          onClick={() => change()}
        >
          Create token
        </button>
        {token && (
          <label>
            Copy now. Shown once.
            <input readOnly value={token} onFocus={(e) => e.target.select()} />
          </label>
        )}
        {tokens.data?.map((t) => (
          <div key={t.id} className="row spread">
            <small>
              {t.id.slice(0, 7)} · Expires{" "}
              {new Date(t.expires_at).toLocaleDateString()}
            </small>
            <button disabled={pending} onClick={() => change(t.id)}>
              Revoke
            </button>
          </div>
        ))}
        {error && <p role="alert">{error}</p>}
        {status && <small role="status">{status}</small>}
      </div>
    </details>
  );
}
export function Account({
  preferences,
  orders,
  location,
  me,
  save,
  logout,
  clear,
}: {
  orders: () => void;
  location: () => void;
  preferences: boolean;
  me: User;
  save: (p: Profile, rec?: Prefs) => void;
  logout: () => void;
  clear: () => void;
}) {
  const cache = useQueryClient();
  const [pinError, setPinError] = useState("");
  const [editing, toggle] = useState(false);
  const [p, update] = useState(me.profile);
  const [rec, setRec] = useState<Prefs | null>(null);
  const [status, notify] = useState("");
  const [clearing, setClearing] = useState(false);
  const pref = useQuery({
    enabled: preferences,
    queryKey: ["preferences"],
    queryFn: () => api<Prefs>("/me/preferences"),
  });
  useEffect(() => {
    if (pref.data) setRec(pref.data);
  }, [pref.data]);
  if (!preferences)
    return (
      <div className="stack accountMenu">
        <div className="identity row">
          <span className="avatar">
            <UserRound size={20} />
          </span>
          <div>
            <small>Signed in as</small>
            <strong>{me.email || "Local account"}</strong>
          </div>
        </div>
        <div className="accountRows">
          <button onClick={location}>
            <MapPin />
            <span>
              <small>Delivery city</small>
              {me.profile.city}
            </span>
            <ChevronRight />
          </button>
          {editing ? (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                const form = new FormData(e.currentTarget);
                const lat = String(form.get("lat") ?? ""),
                  lng = String(form.get("lng") ?? "");
                if (Boolean(lat) !== Boolean(lng)) {
                  setPinError("Enter both coordinates or clear both fields.");
                  return;
                }
                setPinError("");
                save({
                  ...p,
                  lat: lat ? Number(lat) : null,
                  lng: lng ? Number(lng) : null,
                });
              }}
            >
              <label>
                Delivery label (optional)
                <input
                  maxLength={200}
                  placeholder="Home or office"
                  value={p.address ?? ""}
                  onChange={(e) =>
                    update({ ...p, address: e.target.value || null })
                  }
                />
              </label>
              <details open={!!pinError || undefined}>
                <summary>Delivery coordinates (optional)</summary>
                <div className="fields">
                  <label>
                    Latitude
                    <input
                      type="number"
                      name="lat"
                      min="-90"
                      max="90"
                      step="any"
                      defaultValue={p.lat ?? ""}
                    />
                  </label>
                  <label>
                    Longitude
                    <input
                      type="number"
                      name="lng"
                      min="-180"
                      max="180"
                      step="any"
                      defaultValue={p.lng ?? ""}
                    />
                  </label>
                </div>
                <small>
                  Leave both blank for estimates from the city centre.
                </small>
              </details>
              {pinError && <small role="alert">{pinError}</small>}
              <div className="row">
                <button
                  className="secondary"
                  type="button"
                  onClick={() => {
                    update(me.profile);
                    toggle(false);
                  }}
                >
                  Cancel
                </button>
                <button className="primary">Save label</button>
              </div>
            </form>
          ) : (
            <button onClick={() => toggle(true)}>
              <House />
              <span>
                <small>Delivery label</small>
                {me.profile.address || "Add a label"}
              </span>
              <Pencil />
            </button>
          )}
          <button onClick={orders}>
            <ReceiptText />
            <span>Order history</span>
            <ChevronRight />
          </button>
        </div>
        <Keys />
        {me.conversation_id && (
          <button className="secondary" onClick={clear}>
            Clear conversation
          </button>
        )}
        <button className="link signOut" onClick={logout}>
          <LogOut size={16} />
          Sign out
        </button>
      </div>
    );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        save(p, rec ?? undefined);
      }}
    >
      <ProfileFields profile={p} update={update} />
      {rec ? (
        <RecommendationFields value={rec} onChange={setRec} />
      ) : (
        <small>{pref.error?.message || "Loading recommendation settings…"}</small>
      )}
      {status && <small role="status">{status}</small>}
      <div className="row wrap gap">
        <button className="primary" type="submit" disabled={clearing}>
          Save preferences
        </button>
        <button
          className="secondary"
          type="button"
          disabled={clearing}
          onClick={async () => {
            setClearing(true);
            notify("");
            try {
              const reset = await api<Prefs>(
                "/me/preferences",
                undefined,
                "DELETE",
              );
              setRec(reset);
              update((prev) => ({
                ...prev,
                liked_cuisines: [],
                likes: [],
                dislikes: [],
                favorite_restaurants: [],
              }));
              cache.setQueryData(["preferences"], reset);
              await Promise.all([
                cache.refetchQueries({ queryKey: ["session"] }),
                cache.invalidateQueries({ queryKey: ["basket"] }),
                cache.invalidateQueries({ queryKey: ["chat"] }),
              ]);
              notify("Preferences & memory cleared");
            } catch (e) {
              notify((e as Error).message);
            } finally {
              setClearing(false);
            }
          }}
        >
          Clear preferences
        </button>
      </div>
    </form>
  );
}
