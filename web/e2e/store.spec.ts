import { test, expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
const by = (p: Page, name: string) =>
  p.getByRole("button", { name, exact: true });
async function signup(p: Page, city?: string, diet?: string) {
  await p.goto("/");
  await by(p, "Sign in").click();
  await by(p, "Create account").click();
  const email = randomUUID() + "@example.org";
  await p.getByLabel("Email").fill(email);
  await p.getByLabel("Password").fill("twiggy-test-pass");
  if (diet)
    await p
      .getByRole("combobox", { name: "Diet" })
      .selectOption({ label: diet });
  if (city) await p.getByLabel("City", { exact: false }).selectOption(city);
  await p.getByLabel("Order budget").fill("5000");
  await by(p, "Create account").last().click();
  await expect(by(p, "My account")).toBeVisible();
  await expect(p.getByRole("dialog")).toHaveCount(0);
  return email;
}
async function say(p: Page, text: string) {
  await p.getByLabel("Message Genie").fill(text);
  await by(p, "Send message").click();
  await expect(by(p, "Send message")).toBeVisible();
}
test("sign up, recommendation, durable review, order and cancellation", async ({
  page: p,
}) => {
  await signup(p);
  await say(p, "Show me dosa options");
  await expect(p.locator(".dish").first()).toBeVisible();
  await p.locator(".dish button").first().click();
  await expect(p.locator("aside")).toContainText("Total");
  await by(p, "Review order").click();
  await expect(
    p.getByRole("button", { name: /Yes, place order/ }),
  ).toBeEnabled();
  await p.reload();
  await p.getByRole("button", { name: /Yes, place order/ }).click();
  await expect(p.getByText(/Order placed/)).toBeVisible();
  await expect(p.locator(".orderProgress").first()).toContainText("Placed");
  await p.getByText("Tracking timeline").first().click();
  await expect(p.locator(".timeline").first()).toContainText("Placed");
  await by(p, "Orders").click();
  await by(p, "Cancel order").click();
  await by(p, "Yes, cancel order").click();
  await expect(p.getByText("Order cancelled")).toBeVisible();
});
test("mobile, chat browse and edit cart, decline", async ({ page: p }) => {
  await p.setViewportSize({ width: 360, height: 740 });
  await signup(p);
  await say(p, "Show me dosa options");
  await p.locator(".dish button").first().click();
  await by(p, "View cart, 1 items").click();
  await p
    .getByRole("button", { name: /Increase/ })
    .first()
    .click();
  await expect(p.locator(".stepper b").first()).toHaveText("2");
  await p.getByRole("dialog").getByText("Review order").click();
  await by(p, "Decline").click();
  await expect(p.getByText("Declined.")).toBeVisible();
  expect(await p.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(
    360,
  );
});
test("two separate confirmations", async ({ page: p }) => {
  await signup(p);
  await say(p, "Show me 14 dosas");
  await p.locator(".dish button").first().click();
  await by(p, "Review order").click();
  await p.getByRole("button", { name: /Review again/ }).click();
  await expect(p.getByText("Confirm your high-value order")).toBeVisible();
  await p.getByRole("button", { name: /Yes, place order/ }).click();
  await expect(p.getByText(/Order placed/)).toBeVisible();
});
async function openSavedPreferences(p: Page) {
  await by(p, "Food preferences").click();
}

test("profile survives logout and sign in", async ({ page: p }) => {
  const email = await signup(p);
  await openSavedPreferences(p);
  await p.getByLabel("Order budget").fill("900");
  await by(p, "Save preferences").click();
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await by(p, "My account").click();
  await by(p, "Sign out").click();
  await by(p, "Sign in").click();
  await p.getByLabel("Email").fill(email);
  await p.getByLabel("Password").fill("twiggy-test-pass");
  await by(p, "Sign in").last().click();
  await by(p, "My account").click();
  await expect(p.getByRole("dialog")).toContainText(email);
  await by(p, "Close").click();
  await by(p, "Food preferences").click();
  await expect(p.getByLabel("Order budget")).toHaveValue("900");
});
test("group invite and guest contribution to host cart", async ({
  page: p,
  browser,
}) => {
  const guest = await browser.newPage();
  try {
    await signup(p);
    await signup(guest);
    await by(p, "Group order").click();
    await by(p, "Create group").click();
    await by(p, "Create single-use invite").click();
    const code = await p.getByLabel("Share this code").inputValue();
    await by(guest, "Group order").click();
    await guest.getByLabel("Invite code").fill(code);
    await by(guest, "Join group").click();
    await guest.getByLabel("Your choice").selectOption({ index: 1 });
    await by(guest, "Save my choice").click();
    await expect(p.getByRole("dialog")).toContainText("1 ×", {
      timeout: 13000,
    });
    await by(p, "Freeze & review").click();
    await by(p, "Apply group to cart").click();
    await expect(by(p, "Review order").last()).toBeVisible();
  } finally {
    await guest.close();
  }
});
test("microphone denial leaves typed draft intact", async ({ page: p }) => {
  await p.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException("Denied", "NotAllowedError");
    };
  });
  await signup(p);
  await p.getByLabel("Message Genie").fill("dosa");
  await by(p, "Voice input").click();
  await expect(p.getByText(/Microphone unavailable/)).toBeVisible();
  await expect(p.getByLabel("Message Genie")).toHaveValue("dosa");
});
test("browser Web Speech API transcribes locally without backend call", async ({
  page: p,
}) => {
  let transcribeCalls = 0;
  await p.route("**/api/voice/transcribe", async (route) => {
    transcribeCalls += 1;
    await route.abort();
  });
  await p.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () =>
      ({ getTracks: () => [{ stop: () => {} }] }) as unknown as MediaStream;
    const win = window as unknown as Record<string, unknown>;
    class MockSpeechRecognition {
      lang = "";
      interimResults = false;
      continuous = false;
      maxAlternatives = 1;
      onresult: ((e: unknown) => void) | null = null;
      onerror: ((e: unknown) => void) | null = null;
      onend: (() => void) | null = null;
      start() {
        window.setTimeout(() => {
          this.onresult?.({
            results: [[{ transcript: "2 paneer dosa" }]],
          });
          this.onend?.();
        }, 30);
      }
      stop() {
        this.onend?.();
      }
      abort() {}
    }
    win.SpeechRecognition = MockSpeechRecognition;
    win.webkitSpeechRecognition = MockSpeechRecognition;
  });
  await signup(p);
  await by(p, "Voice input").click();
  await expect(p.getByLabel("Message Genie")).toHaveValue("2 paneer dosa");
  await expect(p.getByText(/Review the transcript/)).toBeVisible();
  expect(transcribeCalls).toBe(0);
});
test("city selection is explicit and persists, Escape discards edits", async ({
  page: p,
}) => {
  await p.setViewportSize({ width: 360, height: 740 });
  await signup(p);
  await by(p, "Bengaluru").click();
  await by(p, "Mumbai").click();
  await p.keyboard.press("Escape");
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await by(p, "Bengaluru").click();
  await by(p, "Mumbai").click();
  await by(p, "Switch to Mumbai").click();
  await expect(p.getByText("City set to Mumbai")).toBeVisible();
  await p.reload();
  await expect(by(p, "Mumbai")).toBeVisible();
});
test("mobile swipe navigation with reduced motion", async ({ page: p }) => {
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.setViewportSize({ width: 390, height: 810 });
  await signup(p);
  const swipe = async (x: number, end: number) => {
    await p.locator("main").evaluate(
      (main, [x, end]) => {
        for (const [type, clientX] of [
          ["touchstart", x],
          ["touchend", end],
        ] as const) {
          const touch = new Touch({
            identifier: 1,
            target: main,
            clientX,
            clientY: 300,
          });
          main.dispatchEvent(
            new TouchEvent(type, {
              bubbles: true,
              touches: type === "touchstart" ? [touch] : [],
              changedTouches: [touch],
            }),
          );
        }
      },
      [x, end],
    );
  };
  await swipe(300, 80);
  await expect(by(p, "Orders")).toHaveAttribute("aria-current", "page");
  await swipe(80, 300);
  await expect(by(p, "Chat")).toHaveAttribute("aria-current", "page");
});
test("empty cart leads to Chat and delivery label persists", async ({
  page: p,
}) => {
  await p.setViewportSize({ width: 360, height: 740 });
  await signup(p, "Pune");
  await expect(by(p, "Pune")).toBeVisible();
  await by(p, "Orders").click();
  await by(p, "View cart, 0 items").click();
  await by(p, "Chat with Genie").click();
  await expect(by(p, "Chat")).toHaveAttribute("aria-current", "page");
  await by(p, "My account").click();
  await p.getByRole("button", { name: /Add a label/ }).click();
  await p.getByLabel("Delivery label").fill("Office");
  await p.getByText("Delivery coordinates (optional)").click();
  await p.getByLabel("Latitude").fill("18.52");
  await by(p, "Save label").click();
  await expect(p.getByText(/Enter both coordinates/)).toBeVisible();
  await p.getByLabel("Longitude").fill("73.85");
  await by(p, "Save label").click();
  await expect(p.getByText("Delivery label saved")).toBeVisible();
  await p.reload();
  await by(p, "My account").click();
  await expect(p.getByRole("dialog")).toContainText("Office");
  await p.getByRole("button", { name: /Office/ }).click();
  await p.getByText("Delivery coordinates (optional)").click();
  await expect(p.getByLabel("Latitude")).toHaveValue("18.52");
  await by(p, "Order history").click();
  await expect(by(p, "Orders")).toHaveAttribute("aria-current", "page");
});
test("home and expanded empty cart fit without scrolling", async ({
  page: p,
}) => {
  await signup(p);
  await p.evaluate(() => document.fonts.ready.then(() => true));
  const sizes = [
    [1470, 800],
    [1366, 768],
    [1280, 720],
    [1024, 650],
    [390, 844],
    [375, 740],
    [360, 640],
    [320, 568],
    [768, 768],
  ];
  for (const [width, height] of sizes) {
    await p.setViewportSize({ width, height });
    expect(
      await p.evaluate(() => document.documentElement.scrollHeight),
      String(width),
    ).toBeLessThanOrEqual(height);
  }
  await by(p, "View cart, 0 items").click();
  for (const [width, height] of sizes) {
    await p.setViewportSize({ width, height });
    await expect
      .poll(
        () =>
          p
            .getByRole("dialog")
            .evaluate((d) =>
              Math.max(
                d.scrollHeight - d.clientHeight,
                d.scrollWidth - d.clientWidth,
              ),
            ),
        { message: String(width) },
      )
      .toBe(0);
  }
});
test("account modal stays uniform and restores focus", async ({
  page: p,
}) => {
  await signup(p);
  for (const width of [1280, 375]) {
    await p.setViewportSize({ width, height: 760 });
    const trigger = by(p, "My account");
    await trigger.click();
    const modal = p.getByRole("dialog", { name: "My account" });
    await expect(modal).toBeVisible();
    const box = await modal.boundingBox();
    expect(box).toBeTruthy();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    await p.keyboard.press("Escape");
    await expect(modal).toHaveCount(0);
    await expect(trigger).toBeFocused();
  }
});
test("fragmented live events update the animation and Stop releases the composer", async ({
  page: p,
}) => {
  await signup(p);
  await p.evaluate(() => {
    const realFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      if (input !== "/api/chat/turns") return realFetch(input, init);
      const id = JSON.parse(String(init?.body)).client_turn_id;
      const stream = new ReadableStream({
        start(controller) {
          const encoder = new TextEncoder();
          const events = [
            { type: "turn.started", payload: { conversation_id: "test" } },
            { type: "tool.started", payload: { name: "search_restaurants" } },
          ];
          events.forEach((e, i) => {
            const bytes = encoder.encode(
              "data: " +
                JSON.stringify({ ...e, sequence: i + 1, turn_id: id }) +
                "\r\n\r\n",
            );
            controller.enqueue(bytes.slice(0, 13));
            controller.enqueue(bytes.slice(13));
          });
          init?.signal?.addEventListener("abort", () =>
            controller.error(new DOMException("Stopped", "AbortError")),
          );
        },
      });
      return new Response(stream, {
        headers: { "Content-Type": "text/event-stream" },
      });
    };
  });
  await p.route("**/turns/*/stop", (route) => route.fulfill({ json: {} }));
  await p.getByLabel("Message Genie").fill("dosa");
  await by(p, "Send message").click();
  await expect(p.getByText("Finding matching dishes")).toBeVisible();
  await by(p, "Stop response").click();
  await expect(p.getByText(/Response stopped/)).toBeVisible();
  await expect(by(p, "Send message")).toBeVisible();
});
test("broken event stream shows recovery guidance without repeating the turn", async ({
  page: p,
}) => {
  await signup(p);
  let count = 0;
  await p.route("**/chat/turns", (route) => {
    count++;
    return route.fulfill({
      contentType: "text/event-stream",
      body: 'data: {"unexpected":true}\n\n',
    });
  });
  await say(p, "dosa");
  await expect(p.getByRole("alert")).toContainText("Connection interrupted");
  expect(count).toBe(1);
});
test("editing a cart invalidates the old checkout action", async ({
  page: p,
}) => {
  await signup(p);
  await say(p, "Show me dosa options");
  await p.locator(".dish button").first().click();
  await by(p, "Review order").click();
  const confirm = p.getByRole("button", { name: /Yes, place order/ });
  await expect(confirm).toBeEnabled();
  await p
    .getByRole("button", { name: /Increase/ })
    .first()
    .click();
  await by(p, "Close").click();
  await expect(by(p, "Review updated cart")).toBeVisible();
  await expect(confirm).toHaveCount(0);
  await by(p, "Review updated cart").click();
  await expect(confirm).toBeEnabled();
  await expect(p.locator(".review")).toContainText("2 ×");
});
test("spicy starter searches the catalog without editing the cart", async ({
  page: p,
}) => {
  await signup(p);
  await p.getByRole("button", { name: /Something spicy/ }).click();
  await by(p, "Send message").click();
  await expect(p.locator(".dish").first()).toBeVisible();
  await p.locator(".trace summary").first().click();
  await expect(p.locator(".trace")).toContainText("Searched menus");
  await expect(p.locator(".trace")).not.toContainText("Updated your cart");
  await expect(by(p, "View cart, 0 items")).toBeVisible();
});

async function chooseDiet(p: Page, name: string) {
  await openSavedPreferences(p);
  await p.getByRole("combobox", { name: "Diet" }).selectOption({ label: name });
  await by(p, "Save preferences").click();
  await expect(p.getByRole("dialog")).toHaveCount(0);
}

test("non-veg only signup, chat and checkout", async ({
  page: p,
}) => {
  await signup(p, "Bengaluru", "Non-vegetarian");
  await p.reload();
  await openSavedPreferences(p);
  await expect(p.getByRole("combobox", { name: "Diet" })).toHaveValue(
    "nonveg_only",
  );
  await by(p, "Close").click();
  await by(p, "Chat").click();
  await say(p, "Find me a spicy meal under ₹350");
  await expect(p.locator(".dish").first()).toBeVisible();
  for (const tag of await p
    .locator(".dish .facts > span:first-child")
    .allTextContents())
    expect(tag).toBe("Non-veg");
  await p.locator(".dish button").first().click();
  await by(p, "Review order").click();
  await p.getByRole("button", { name: /Yes, place order/ }).click();
  await expect(p.getByText(/Order placed/)).toBeVisible();
});

test("switching diet invalidates old choices and blocks incompatible checkout", async ({
  page: p,
}) => {
  await signup(p);
  await say(p, "Show me dosa options");
  await expect(p.locator(".dish").first()).toBeVisible();
  await chooseDiet(p, "Non-vegetarian");
  await expect(p.getByText(/suggestions are out of date/)).toBeVisible();
  await expect(p.locator(".dish button")).toHaveCount(0);
  await chooseDiet(p, "All foods");
  await say(p, "Show me dosa options");
  await p.locator(".dish button").first().click();
  await expect(p.locator("aside")).toContainText("Total");
  await chooseDiet(p, "Non-vegetarian");
  await expect(by(p, "Review order")).toBeDisabled();
  await expect(p.locator("aside")).toContainText("conflicts with your diet");
});

test("forget order memory resets opt-in preferences", async ({ page: p }) => {
  await signup(p);
  await openSavedPreferences(p);
  await p.getByLabel(/Learn from my past orders/).check();
  await p.getByLabel("Likes (dishes or flavors)").fill("paneer");
  await by(p, "Save preferences").click();
  await expect(p.getByText("Food preferences saved")).toBeVisible();
  await openSavedPreferences(p);
  await expect(p.getByLabel("Likes (dishes or flavors)")).toHaveValue("paneer");
  await expect(p.getByLabel(/Learn from my past orders/)).toBeChecked();
  await by(p, "Clear preferences").click();
  await expect(p.getByText("Preferences & memory cleared")).toBeVisible();
  await expect(p.getByLabel(/Learn from my past orders/)).not.toBeChecked();
  await expect(p.getByLabel("Likes (dishes or flavors)")).toHaveValue("");
});

test("group invite fragment link joins and clears URL hash", async ({
  page: p,
  browser,
}) => {
  const guest = await browser.newPage();
  try {
    await signup(p);
    await signup(guest);
    await by(p, "Group order").click();
    await by(p, "Create group").click();
    await by(p, "Create single-use invite").click();
    const link = await p.getByLabel("Share this invite link").inputValue();
    await guest.goto(link);
    await expect(guest).not.toHaveURL(/#invite=/);
    await expect(guest.getByRole("dialog", { name: "Group order" })).toBeVisible();
    await by(guest, "Join group").click();
    await expect(guest.getByText("Group updated")).toBeVisible();
  } finally {
    await guest.close();
  }
});

test("account exposes saved preferences and taste profile without chat limit pill", async ({
  page: p,
}) => {
  await signup(p);
  await openSavedPreferences(p);
  await p.getByLabel("Order budget (₹)").fill("800");
  await p.getByRole("button", { name: "Desserts" }).click();
  await p.getByLabel("Likes (dishes or flavors)").fill("paneer, rasmalai");
  await p.getByLabel("Dislikes (to avoid)").fill("mushrooms");
  await by(p, "Save preferences").click();
  await expect(p.getByText("Food preferences saved")).toBeVisible();

  await expect(p.getByRole("button", { name: /Chat limits/ })).toHaveCount(0);
  await openSavedPreferences(p);
  await expect(p.getByLabel("Order budget (₹)")).toHaveValue("800");
  await expect(p.getByLabel("Likes (dishes or flavors)")).toHaveValue(
    "paneer, rasmalai",
  );
  await expect(p.getByLabel("Dislikes (to avoid)")).toHaveValue("mushrooms");
  await by(p, "Close").click();
});

test("chat cards display IDs and previous suggestions stay interactive", async ({
  page: p,
}) => {
  await signup(p);
  await say(p, "Show me dosa options");
  const firstCard = p.locator(".dish").first();
  await expect(firstCard).toBeVisible();
  await expect(firstCard.locator(".idTag")).toContainText(/^D\d+/);
  await expect(firstCard.getByRole("button", { name: /Add to cart/ })).toBeEnabled();
  await say(p, "Clear cart");
  await expect(firstCard.getByRole("button", { name: /Add to cart/ })).toBeEnabled();
});
