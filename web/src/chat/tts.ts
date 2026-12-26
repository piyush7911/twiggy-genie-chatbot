import { explain, label, money, type Reply } from "../api";

/** Return true when the browser exposes the Web Speech synthesis API. */
export function ttsSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof SpeechSynthesisUtterance !== "undefined"
  );
}

/** Extract concise natural spoken text from a Genie reply payload. */
export function extractSpokenReply(reply: Reply): string {
  if (typeof reply === "string") {
    return cleanSpeechText(reply);
  }
  if (reply.code) {
    return cleanSpeechText(explain(reply.code));
  }
  if (reply.message) {
    return cleanSpeechText(reply.message);
  }
  if (reply.status) {
    const base = `Order ${label(reply.status).toLowerCase()}`;
    return reply.total_paise != null
      ? `${base}, ${money(reply.total_paise).replace("₹", "rupees ")}`
      : base;
  }
  if (reply.choices?.length) {
    const top = reply.choices
      .slice(0, 3)
      .map((d) => `${d.name} at ${Math.round(d.unit_paise / 100)} rupees`)
      .join(", ");
    return `Here are top options: ${top}.`;
  }
  if (reply.restaurants?.length) {
    return `Found ${reply.restaurants.length} matching restaurants.`;
  }
  return "";
}

function cleanSpeechText(raw: string): string {
  return raw
    .replace(/\s*\([RD]\d{3,5}\)/g, "")
    .replace(/₹\s*(\d+)/g, "$1 rupees")
    .replace(/[*_`#]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function stopSpeaking(): void {
  if (!ttsSupported()) return;
  try {
    window.speechSynthesis.cancel();
  } catch {
    // Ignore restricted browser environments.
  }
}

export function speakText(
  text: string,
  callbacks?: { onStart?: () => void; onEnd?: () => void },
): boolean {
  const cleaned = text.trim();
  if (!cleaned || !ttsSupported()) return false;
  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(cleaned);
    const voices = window.speechSynthesis.getVoices?.() ?? [];
    const preferred =
      voices.find((v) => /en[-_]IN/i.test(v.lang)) ||
      voices.find((v) => /^en/i.test(v.lang));
    if (preferred) utterance.voice = preferred;
    utterance.rate = 1.03;
    utterance.onstart = () => callbacks?.onStart?.();
    utterance.onend = () => callbacks?.onEnd?.();
    utterance.onerror = () => callbacks?.onEnd?.();
    window.speechSynthesis.speak(utterance);
    return true;
  } catch {
    callbacks?.onEnd?.();
    return false;
  }
}
