export const cities = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
];
export const diets = {
  nonveg: "All foods",
  nonveg_only: "Non-vegetarian",
  veg: "Vegetarian",
  eggetarian: "Veg + egg",
  jain: "Jain",
};
export const allergens = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
];
export const cuisines = [
  "Biryani",
  "Chinese",
  "Desserts",
  "Healthy",
  "North Indian",
  "Seafood",
  "South Indian",
  "Street Food",
];
export type Profile = {
  city: string;
  diet: keyof typeof diets;
  allergens: string[];
  budget: number;
  lat?: number | null;
  lng?: number | null;
  address?: string | null;
  liked_cuisines?: string[];
  likes?: string[];
  dislikes?: string[];
};
export type User = {
  email?: string;
  profile: Profile;
  profile_version: number;
  csrf_token: string;
  conversation_id: string | null;
};
export type Store = {
  id: string;
  name: string;
  cuisine: string;
  is_open: boolean;
  rating: number;
  dishes: Dish[];
};
export type Dish = {
  id: string;
  name: string;
  unit_paise: number;
  rating: number;
  restaurant?: string;
  restaurant_id: string;
  eta_minutes: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  requested_quantity?: number;
  amount_paise?: number;
  quantity?: number;
  memory_tag?: string | null;
  sold_out?: boolean;
};
export type ScopedRule = {
  id?: string;
  scope_type: "dish" | "cuisine" | "veg_type" | "spice";
  targets: string[];
  max_total?: number | null;
  max_eta_minutes?: number | null;
  label?: string;
};
export type RestaurantChoice = {
  id: string;
  name: string;
  cuisine: string;
  rating: number;
  eta_minutes?: number | null;
  min_price_paise?: number | null;
  dish_count?: number;
  memory_tag?: string | null;
  top_dishes?: { id: string; name: string; unit_paise: number }[];
};
export type ChoiceSection = {
  title: string;
  choices: Dish[];
  has_more?: boolean;
  next_cursor?: string | null;
  is_menu?: boolean;
  is_continuation?: boolean;
};
export type Cart = {
  cart_id: string;
  version: number;
  lines: Dish[];
  restaurant?: Store;
  total_paise: number;
  eta_minutes: number;
  quantity: number;
  destination: string;
  approximate: boolean;
  constraints: {
    budget: number;
    eta?: number;
    diet: string;
    allergens: string[];
    rules?: ScopedRule[];
  };
};
export type Basket = { cart: Cart; blocking_reasons: string[] };
export type Order = {
  order_id: string;
  status: string;
  created_at: string;
  quote: Cart;
};
export type Prompt = {
  id: string;
  stage?: number;
  quote?: Cart;
  expires_at?: string;
  order_id?: string;
  action?: string;
  rendered: boolean;
  previous_total_paise?: number;
};
export type Reply =
  | string
  | {
      code?: string;
      choices?: Dish[];
      restaurants?: RestaurantChoice[];
      display_mode?: "dishes" | "restaurants" | "both";
      sections?: ChoiceSection[];
      has_more?: boolean;
      is_menu?: boolean;
      is_continuation?: boolean;
      meal_period?: string | null;
      cart?: Cart;
      order_id?: string;
      status?: string;
      total_paise?: number;
      message?: string;
      proposed_swap?: Dish;
      existing_order?: Order;
      can_cancel?: boolean;
      blocking_reasons?: string[];
    };
export type Entry = {
  tools?: Trace[];
  revision: number;
  text?: string;
  button?: string;
  reply: Reply;
  turn_id: string;
  feedback?: "up" | "down" | null;
};
export type Trace = {
  turn_id?: string;
  type: string;
  payload: {
    name?: string;
    ok?: boolean;
    elapsed_ms?: number;
    detail?: string;
    conversation_id?: string;
    reply?: Reply;
  };
};
export type Thread = {
  running_turn?: string;
  revision: number;
  id: string;
  prompt?: Prompt;
  events: Trace[];
  choices: Dish[];
};
export type Input = {
  order_id?: string;
  text?: string;
  button?: string;
  reply_to_prompt_id?: string;
};
export const money = (v: number) =>
  "₹" + (v / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 });
export const label = (s: string) =>
  s
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/^./, (x) => x.toUpperCase());
const messages: Record<string, string> = {
  INVALID_LOGIN: "Check your email and password.",
  ACCOUNT_UNAVAILABLE: "This email is unavailable. Try signing in.",
  INVALID_REQUEST: "Check your entries and try again.",
  RATE_LIMITED: "Too many requests. Please wait a minute.",
  DIET_CONFLICT:
    "A dish conflicts with your diet. Remove it or review your preferences.",
  BUDGET_EXCEEDED: "This exceeds your budget. Try a smaller quantity.",
  SCOPED_BUDGET_EXCEEDED:
    "Items in your cart exceed one of your category or dish budget rules.",
  SCOPED_ETA_EXCEEDED:
    "An item exceeds one of your category or dish delivery time rules.",
  STALE_CART: "Your cart changed. Check it again.",
  STALE_TURN:
    "This conversation changed in another tab. Please check the latest reply.",
  TRANSCRIPTION_UNAVAILABLE:
    "Voice input is unavailable. Please type your request.",
  TURN_UNAVAILABLE:
    "I couldn’t complete that request. Check your cart or try asking again.",
  RESTAURANT_SWITCH_REQUIRED:
    "Your cart has items from another restaurant. Remove those first.",
  TURN_IN_PROGRESS:
    "A previous turn is still running. Wait a moment and refresh.",
};
export function explain(code: string) {
  return messages[code] || label(code);
}
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
  ) {
    super(explain(code));
  }
}
let csrf = "";
export function setToken(value: string) {
  csrf = value;
}
export async function request(
  path: string,
  body?: unknown,
  method = body === undefined ? "GET" : "POST",
  signal?: AbortSignal,
) {
  const audio = body instanceof Blob;
  const response = await fetch("/api" + path, {
    method,
    signal,
    headers: {
      ...(body === undefined
        ? {}
        : { "Content-Type": audio ? "audio/wav" : "application/json" }),
      ...(method === "GET" ? {} : { "X-CSRF-Token": csrf }),
    },
    body: audio ? body : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new ApiError(response.status, data.code || "Request failed");
  }
  return response;
}
export async function api<T>(
  path: string,
  body?: unknown,
  method?: string,
  signal?: AbortSignal,
): Promise<T> {
  return (await request(path, body, method, signal)).json();
}
export async function streamTurn(
  input: Input,
  thread: Thread | undefined,
  id: string,
  update: (t: Trace) => void,
  signal: AbortSignal,
) {
  const response = await request(
    "/chat/turns",
    {
      ...input,
      conversation_id: thread?.id,
      expected_revision: thread?.revision ?? 0,
      client_turn_id: id,
    },
    "POST",
    signal,
  );
  const interrupted =
    "Connection interrupted. Check your latest messages, cart and orders before retrying.";
  if (
    !response.body ||
    !response.headers.get("content-type")?.includes("text/event-stream")
  )
    throw Error(interrupted);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "",
    sequence = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) throw Error(interrupted);
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop()!;
      for (const frame of frames) {
        const data = frame
          .split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5))
          .join("\n");
        if (!data) continue;
        const event = JSON.parse(data);
        if (
          event?.turn_id !== id ||
          event.sequence !== ++sequence ||
          typeof event.type !== "string" ||
          !event.payload
        )
          throw Error(interrupted);
        if (event.type === "turn.failed")
          throw Error(
            "This request could not finish. Check the latest cart and orders.",
          );
        update(event);
        if (event.type === "turn.finished") return;
      }
    }
  } catch (error) {
    if (error instanceof SyntaxError || error instanceof TypeError)
      throw Error(interrupted);
    throw error;
  } finally {
    await reader.cancel().catch(() => {});
  }
}
