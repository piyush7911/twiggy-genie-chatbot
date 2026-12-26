import { CityPicker } from "./CityPicker";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleCheck,
  ArrowUpRight,
  ChevronDown,
  MapPin,
  ReceiptText,
  ShoppingBag,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  Users,
  X,
  LoaderCircle,
  RotateCcw,
} from "lucide-react";
import {
  api,
  ApiError,
  money,
  setToken,
  streamTurn,
  type User,
  type Input,
  type Thread as Conversation,
  type Entry,
  type Basket,
  type Trace,
} from "./api";
import { Genie, Food } from "./Art";
import { Modal } from "./ui";
import { Auth, Account } from "./account/Account";
import { Thread } from "./chat/Thread";
import { Composer } from "./chat/Composer";
import { stopSpeaking } from "./chat/tts";
import { CartPanel } from "./cart/CartPanel";
import { Groups } from "./cart/Groups";
import { Orders } from "./tracking/Orders";

const prompts = [
  ["spice", "Something spicy", "Find me a spicy meal under ₹350"],
  ["quick", "In a hurry", "Show me the fastest dosa"],
  ["fresh", "Light & fresh", "Show me salad options"],
  ["sweet", "Sweet tooth", "Show me desserts under ₹250"],
] as const;
const pages = [
  ["Chat", Sparkles],
  ["Orders", ReceiptText],
] as const;
type Page = (typeof pages)[number][0];
type Dialog =
  | "auth"
  | "preferences"
  | "profile"
  | "location"
  | "cart"
  | "group"
  | "clear"
  | null;
const screens = {
  auth: "Your account",
  profile: "My account",
  preferences: "Saved food preferences",
  location: "Choose your city",
  cart: "Your cart",
  group: "Group order",
  clear: "Clear conversation?",
};
async function session() {
  try {
    const user = await api<User>("/me");
    setToken(user.csrf_token);
    return user;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      setToken("");
      return null;
    }
    throw e;
  }
}
export default function App() {
  const reduced = useReducedMotion();
  const [notice, notify] = useState("");
  const [direction, setDirection] = useState(1);
  const start = useRef<{ x: number; y: number } | null>(null);
  useEffect(() => {
    if (!notice) return;
    const id = setTimeout(() => notify(""), 2300);
    return () => clearTimeout(id);
  }, [notice]);
  const cache = useQueryClient();
  const [page, go] = useState<Page>("Chat"),
    [dialog, open] = useState<Dialog>(null),
    [draft, setDraft] = useState(""),
    [voiceOut, setVoiceOut] = useState(false),
    [error, alert] = useState(""),
    [offline, connection] = useState(false),
    [city, locate] = useState("Bengaluru");
  const [busy, wait] = useState(false),
    [pending, show] = useState<Input>(),
    [events, trace] = useState<Trace[]>([]),
    [older, prepend] = useState<Entry[]>([]),
    [stopping, setStopping] = useState(false),
    [inviteToken, setInviteToken] = useState(""),
    [live, watch] = useState<{
      cid: string;
      id: string;
      controller: AbortController;
    }>();
  const locked = useRef(false),
    next = useRef<Page | Dialog>(null);
  const user = useQuery({ queryKey: ["session"], queryFn: session });
  const me = user.data,
    cid = me?.conversation_id;
  const basket = useQuery({
    queryKey: ["basket"],
    queryFn: () => api<Basket>("/cart"),
    enabled: !!me,
    refetchInterval: offline ? 10000 : false,
  });
  const cart = basket.data?.cart;
  const chat = useQuery({
    queryKey: ["chat", cid],
    enabled: !!cid,
    refetchInterval: (q) =>
      q.state.data?.thread.running_turn && !pending ? 1500 : false,
    queryFn: async () => {
      const thread = await api<Conversation>("/chat/" + cid);
      const history = await api<Entry[]>("/chat/" + cid + "/history");
      return { thread, history: history.reverse() };
    },
  });
  const thread = chat.data?.thread;
  const recovering = !pending && thread?.running_turn;
  const prompt = thread?.prompt;
  const outdated = !!(
    prompt?.stage &&
    prompt.quote &&
    cart &&
    (prompt.quote.cart_id !== cart.cart_id ||
      prompt.quote.version !== cart.version)
  );
  const review =
    recovering || outdated || dialog || (prompt?.stage && !cart)
      ? undefined
      : prompt;
  const entries = [
    ...older.filter((e) => e.revision < (chat.data?.history[0]?.revision ?? 0)),
    ...(chat.data?.history ?? []),
  ];
  const home =
    !pending &&
    (!cid || (!!thread && !recovering && !entries.length && !prompt));
  const panel = !!me && !!cart?.quantity && page !== "Orders";
  const current = me?.profile.city ?? city;
  const refresh = () =>
    Promise.all(
      ["basket", "restaurants", "orders", "tracking", "chat", "groupMenu"].map(
        (k) => cache.invalidateQueries({ queryKey: [k] }),
      ),
    );
  useEffect(() => {
    prepend([]);
  }, [cid]);
  useEffect(() => {
    const readInvite = () => {
      const match = window.location.hash.match(/^#invite=([^&]+)$/);
      if (!match) return;
      const token = decodeURIComponent(match[1]);
      window.history.replaceState(
        null,
        "",
        window.location.pathname + window.location.search,
      );
      setInviteToken(token);
    };
    readInvite();
    window.addEventListener("hashchange", readInvite);
    return () => window.removeEventListener("hashchange", readInvite);
  }, []);
  useEffect(() => {
    if (!inviteToken || user.isPending) return;
    if (me) open("group");
    else {
      next.current = "group";
      open("auth");
    }
  }, [inviteToken, me, user.isPending]);
  useEffect(() => {
    if (!me) return;
    const stream = new EventSource("/api/events");
    let timeout = 0;
    const invalidate = () => {
      clearTimeout(timeout);
      timeout = window.setTimeout(() => {
        if (!locked.current) void refresh();
      }, 160);
    };
    for (const kind of ["cart.updated", "order.updated", "snapshot.required"])
      stream.addEventListener(kind, invalidate);
    stream.onopen = () => connection(false);
    stream.onerror = () => {
      connection(true);
      if (stream.readyState === 2) void user.refetch();
    };
    return () => {
      clearTimeout(timeout);
      stream.close();
    };
  }, [me?.csrf_token]);
  useEffect(() => {
    if (!error) return;
    const t = setTimeout(() => alert(""), 6500);
    return () => clearTimeout(t);
  }, [error]);
  function requireUser(intent: Page | Dialog = null) {
    if (me) return true;
    next.current = intent;
    open("auth");
    return false;
  }
  async function handleError(e: unknown) {
    alert((e as Error).message);
    if (e instanceof ApiError && e.status === 401) {
      cache.clear();
      await user.refetch();
      open("auth");
    }
  }
  async function work(action: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    wait(true);
    alert("");
    try {
      await action();
    } catch (e) {
      await handleError(e);
    } finally {
      locked.current = false;
      wait(false);
    }
  }
  function visit(p: Page) {
    if (p === "Chat" || requireUser(p)) {
      open(null);
      setDirection(
        pages.findIndex(([name]) => name === p) >
          pages.findIndex(([name]) => name === page)
          ? 1
          : -1,
      );
      go(p);
      window.scrollTo(0, 0);
    }
  }
  async function signedIn(created: boolean) {
    cache.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
    const fresh = await user.refetch();
    if (!fresh.data)
      throw Error(
        "Session unavailable. Open the app on localhost and allow cookies.",
      );
    notify(created ? "Account created" : "Signed in successfully");
    const dest = next.current;
    next.current = null;
    if (dest === "Chat" || dest === "Orders") {
      open(null);
      go(dest);
    } else open(dest);
  }
  function send(input: Input) {
    if (
      !requireUser() ||
      busy ||
      recovering ||
      locked.current ||
      (cid && !thread)
    )
      return;
    if (input.text && review?.rendered)
      input = { ...input, reply_to_prompt_id: review.id };
    void work(async () => {
      go("Chat");
      open(null);
      show(input);
      trace([]);
      if (input.text === draft.trim()) setDraft("");
      const id = crypto.randomUUID();
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort("timeout"), 90000);
      try {
        await streamTurn(
          input,
          thread,
          id,
          (event) => {
            if (event.type === "turn.started")
              watch({ id, cid: event.payload.conversation_id!, controller });
            if (event.type === "reply.delta") watch(undefined);
            if (event.type === "cart.updated") void basket.refetch();
            trace((prev) => [...prev, event]);
          },
          controller.signal,
        );
      } catch (error) {
        if (controller.signal.reason === "stopped") return;
        if (controller.signal.aborted)
          throw Error(
            "The response timed out. Check your cart and orders before retrying.",
          );
        if (input.text && error instanceof ApiError)
          setDraft((current) => current || input.text!);
        throw error;
      } finally {
        clearTimeout(timeout);
        watch(undefined);
        await user.refetch();
        await refresh();
        show(undefined);
      }
    });
  }
  async function stopTurn() {
    const target =
      live ?? (recovering && cid ? { cid, id: recovering } : undefined);
    if (!target || stopping) return;
    setStopping(true);
    try {
      await api("/chat/" + target.cid + "/turns/" + target.id + "/stop", {});
      if (live) live.controller.abort("stopped");
      else await refresh();
      notify("Response stopped. Check your cart for any completed changes.");
    } catch (e) {
      await handleError(e);
    } finally {
      setStopping(false);
    }
  }
  function edit(payload: object) {
    if (!cart) return;
    void work(async () => {
      try {
        await api("/cart/items", {
          ...payload,
          expected_version: cart.version,
          cart_id: cart.cart_id,
          request_id: crypto.randomUUID(),
        });
        if (dialog === "group") sessionStorage.removeItem("draft");
        notify("Cart updated");
        open("cart");
      } finally {
        await refresh();
      }
    });
  }
  const cartView = basket.data && (
    <CartPanel
      basket={basket.data}
      busy={busy}
      edit={edit}
      browse={() => {
        visit("Chat");
        window.setTimeout(
          () =>
            document
              .querySelector<HTMLTextAreaElement>(
                'textarea[aria-label="Message Genie"]',
              )
              ?.focus(),
          80,
        );
      }}
      review={() => send({ button: "preview" })}
    />
  );
  const composer = (
    <Composer
      value={draft}
      set={setDraft}
      send={() => send({ text: draft.trim() })}
      voiceAllowed={() => requireUser()}
      busy={busy || !!recovering}
      voiceOut={voiceOut}
      toggleVoiceOut={() => {
        setVoiceOut((prev) => {
          if (prev) stopSpeaking();
          return !prev;
        });
      }}
      stop={
        !stopping && (live || recovering) && pending?.button !== "rendered"
          ? () => void stopTurn()
          : undefined
      }
    />
  );
  const message =
    error ||
    user.error?.message ||
    basket.error?.message ||
    chat.error?.message;
  return (
    <>
      <header>
        <div className="bar">
          <button className="brand" onClick={() => visit("Chat")}>
            <Genie small />
            <span>
              Twiggy <em>Genie</em>
            </span>
          </button>
          <nav>
            {pages.map(([name, Icon]) => (
              <button
                key={name}
                className={page === name ? "active" : ""}
                onClick={() => visit(name)}
                aria-current={page === name ? "page" : undefined}
              >
                {page === name && (
                  <motion.span
                    aria-hidden
                    className="indicator"
                    layoutId="navigation"
                    transition={{ type: "spring", stiffness: 440, damping: 38 }}
                  />
                )}
                <Icon size={17} />
                {name}
              </button>
            ))}
          </nav>
          <div className="actions row">
            <button className="location" onClick={() => open("location")}>
              <MapPin size={17} />
              {current}
              <ChevronDown size={14} />
            </button>
            <button
              className="icon"
              aria-label="Group order"
              title="Group order"
              onClick={() => {
                if (requireUser("group")) open("group");
              }}
            >
              <Users size={19} />
            </button>
            <button
              className="icon"
              aria-label="Food preferences"
              title="Saved food preferences"
              onClick={() => {
                if (requireUser("preferences")) open("preferences");
              }}
            >
              <SlidersHorizontal size={19} />
            </button>
            <button
              className="icon bag"
              aria-label={"View cart, " + (cart?.quantity || 0) + " items"}
              title="View cart"
              onClick={() => {
                if (requireUser("cart")) open("cart");
              }}
            >
              <ShoppingBag size={19} />
              {!!cart?.quantity && <sup>{cart.quantity}</sup>}
            </button>
            {me ? (
              <button
                aria-label="My account"
                title="My account"
                className="icon"
                onClick={() => open("profile")}
              >
                <UserRound size={19} />
              </button>
            ) : (
              <button
                className="signin"
                disabled={user.isPending}
                onClick={() => requireUser()}
              >
                Sign in
              </button>
            )}
          </div>
        </div>
      </header>
      {offline && me && (
        <div role="status" className="offline">
          Reconnecting to live updates…
        </div>
      )}
      {message && (
        <div className="toast" role="alert">
          {message}
          <button
            className="icon"
            aria-label="Dismiss"
            onClick={() => {
              alert("");
              if (!error) {
                user.refetch();
                void refresh();
              }
            }}
          >
            <X size={17} />
          </button>
        </div>
      )}
      <AnimatePresence>
        {notice && notice !== "Cart updated" && !message && !dialog && (
          <motion.div
            role="status"
            className="toast success"
            key={notice}
            initial={{ opacity: 0, y: -6, x: "-50%" }}
            animate={{ opacity: 1, y: 0, x: "-50%" }}
            exit={{ opacity: 0, y: -4, x: "-50%" }}
            transition={{ duration: 0.18 }}
          >
            <CircleCheck size={18} />
            {notice}
          </motion.div>
        )}
      </AnimatePresence>
      <main
        onTouchStart={(e) => {
          const t = e.touches[0];
          start.current =
            e.touches.length === 1 &&
            t.clientX > 24 &&
            t.clientX < innerWidth - 24 &&
            !(e.target as Element).closest(
              "input,textarea,select,button,summary,.choices,.suggestions",
            )
              ? { x: t.clientX, y: t.clientY }
              : null;
        }}
        onTouchCancel={() => {
          start.current = null;
        }}
        onTouchEnd={(e) => {
          const origin = start.current;
          start.current = null;
          if (!origin || busy || dialog) return;
          const dx = e.changedTouches[0].clientX - origin.x;
          if (
            Math.abs(dx) < 70 ||
            Math.abs(dx) < 2 * Math.abs(e.changedTouches[0].clientY - origin.y)
          )
            return;
          const target =
            pages[pages.findIndex(([name]) => name === page) - Math.sign(dx)];
          if (target) visit(target[0]);
        }}
        className={panel ? "withCart" : ""}
      >
        <motion.div
          key={page}
          className="workspace"
          initial={reduced ? false : { opacity: 0.45, x: direction * 14 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
        >
          {page === "Chat" ? (
            home ? (
              <section className="hero">
                <Genie />
                <h1>
                  What are you <i>craving?</i>
                </h1>
                <p className="sub">
                  Tell me what you’re in the mood for. I’ll find it nearby.
                </p>
                {composer}
                <div className="suggestions">
                  {prompts.map(([kind, title, prompt]) => (
                    <button
                      key={kind}
                      className={"idea " + kind}
                      onClick={() => {
                        setDraft(prompt);
                        document.querySelector("textarea")?.focus();
                      }}
                    >
                      <Food kind={kind} />
                      <span>{title}</span>
                      <ArrowUpRight size={17} />
                    </button>
                  ))}
                </div>
                <p className="note">
                  Try English or Hinglish · Simulated orders only
                </p>
              </section>
            ) : (
              <div className="conversation">
                <div className="row spread threadHead">
                  <strong>Chat with Genie</strong>
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => open("clear")}
                  >
                    <RotateCcw size={15} />
                    New chat
                  </button>
                </div>
                {entries[0]?.revision > 1 && (
                  <button
                    className="link"
                    onClick={() =>
                      work(async () => {
                        const list = await api<Entry[]>(
                          "/chat/" +
                            cid +
                            "/history?before=" +
                            entries[0].revision,
                        );
                        prepend([...list.reverse(), ...older]);
                      })
                    }
                  >
                    Earlier messages
                  </button>
                )}
                {chat.isFetching && !entries.length && !pending && (
                  <LoaderCircle className="spin" />
                )}
                <Thread
                  cid={cid}
                  recovering={!!recovering}
                  stopping={stopping}
                  entries={entries}
                  pending={pending}
                  events={pending ? events : thread?.events || []}
                  act={send}
                  hasChoices={!!thread?.choices.length}
                  active={!recovering && !busy && !!entries.length}
                  voiceOut={voiceOut}
                  review={
                    thread && review && page === "Chat" ? review : undefined
                  }
                />
                {outdated && !pending && (
                  <div className="review stack" role="status">
                    Your cart changed. The previous review is out of date.
                    {!!cart?.quantity && (
                      <button
                        className="primary"
                        disabled={busy}
                        onClick={() => send({ button: "preview" })}
                      >
                        Review updated cart
                      </button>
                    )}
                  </div>
                )}
                <div className="dock">{composer}</div>
              </div>
            )
          ) : (
            <Orders
              cancel={(order_id) => send({ button: "cancel", order_id })}
            />
          )}
        </motion.div>
        {panel && (
          <aside>
            <h3>Your cart</h3>
            {cartView}
          </aside>
        )}
      </main>
      {panel && (
        <button className="mobileCart primary" onClick={() => open("cart")}>
          <ShoppingBag size={16} />
          View cart · {cart.quantity} · {money(cart.total_paise)}
        </button>
      )}
      <AnimatePresence mode="wait">
        {dialog && (
          <Modal
            key={dialog}
            busy={busy}
            title={screens[dialog]}
            close={() => {
              open(null);
              next.current = null;
            }}
          >
            {dialog === "auth" && <Auth city={city} done={signedIn} />}
            {dialog === "cart" && (
              <>
                {notice === "Cart updated" && (
                  <span className="saved" role="status">
                    <CircleCheck size={16} />
                    Cart updated
                  </span>
                )}
                {cartView || "Loading cart…"}
              </>
            )}
            {dialog === "location" && (
              <CityPicker
                current={current}
                busy={busy}
                hasAddress={!!me?.profile.address || me?.profile.lat != null}
                save={(c) => {
                  if (c === current) {
                    open(null);
                    return;
                  }
                  work(async () => {
                    if (me && c !== current) {
                      const updated = await api<User & Basket>(
                        "/me",
                        { city: c, expected_version: me.profile_version },
                        "PATCH",
                      );
                      cache.setQueryData(
                        ["session"],
                        (prev: User | null | undefined) =>
                          prev
                            ? {
                                ...prev,
                                profile: updated.profile,
                                profile_version: updated.profile_version,
                              }
                            : updated,
                      );
                      cache.setQueryData<Basket>(["basket"], {
                        cart: updated.cart,
                        blocking_reasons: updated.blocking_reasons,
                      });
                      void cache.invalidateQueries({
                        queryKey: ["restaurants"],
                      });
                      void cache.invalidateQueries({ queryKey: ["chat"] });
                    }
                    locate(c);
                    notify("City set to " + c);
                    open(null);
                  });
                }}
              />
            )}
            {dialog === "group" && me && (
              <Groups
                city={current}
                budget={me.profile.budget}
                apply={edit}
                inviteToken={inviteToken}
                onInviteUsed={() => setInviteToken("")}
              />
            )}
            {(dialog === "profile" || dialog === "preferences") && me && (
              <Account
                preferences={dialog === "preferences"}
                orders={() => visit("Orders")}
                location={() => open("location")}
                me={me}
                clear={() => open("clear")}
                save={(p, rec) =>
                  work(async () => {
                    const updated = await api<User & Basket>(
                      "/me",
                      {
                        ...(dialog === "profile"
                          ? { address: p.address, lat: p.lat, lng: p.lng }
                          : {
                              diet: p.diet,
                              budget: p.budget,
                              allergens: p.allergens,
                              liked_cuisines: p.liked_cuisines || [],
                              likes: p.likes || [],
                              dislikes: p.dislikes || [],
                            }),
                        expected_version: me.profile_version,
                      },
                      "PATCH",
                    );
                    cache.setQueryData(
                      ["session"],
                      (prev: User | null | undefined) =>
                        prev
                          ? {
                              ...prev,
                              profile: updated.profile,
                              profile_version: updated.profile_version,
                            }
                          : updated,
                    );
                    cache.setQueryData<Basket>(["basket"], {
                      cart: updated.cart,
                      blocking_reasons: updated.blocking_reasons,
                    });
                    if (dialog === "preferences" && rec) {
                      const savedRec = await api(
                        "/me/preferences",
                        rec,
                        "PATCH",
                      );
                      cache.setQueryData(["preferences"], savedRec);
                    }
                    void cache.invalidateQueries({ queryKey: ["restaurants"] });
                    void cache.invalidateQueries({ queryKey: ["chat"] });
                    notify(
                      dialog === "profile"
                        ? "Delivery label saved"
                        : "Food preferences saved",
                    );
                    open(null);
                  })
                }
                logout={() =>
                  work(async () => {
                    await api("/auth/logout", {});
                    sessionStorage.removeItem("draft");
                    setToken("");
                    notify("Signed out");
                    cache.clear();
                    cache.setQueryData(["session"], null);
                    setDraft("");
                    prepend([]);
                    go("Chat");
                    open(null);
                  })
                }
              />
            )}
            {dialog === "clear" && (
              <div className="stack">
                <p>
                  This permanently deletes this chat. Any saved food preferences
                  stay intact, and empty-cart session limits reset to your
                  account defaults.
                </p>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    work(async () => {
                      await api("/chat/" + cid, undefined, "DELETE");
                      await user.refetch();
                      await refresh();
                      cache.removeQueries({ queryKey: ["chat"] });
                      prepend([]);
                      go("Chat");
                      notify("Chat deleted");
                      open(null);
                    })
                  }
                >
                  Delete chat
                </button>
              </div>
            )}
            {message && <p role="alert">{message}</p>}
          </Modal>
        )}
      </AnimatePresence>
    </>
  );
}
