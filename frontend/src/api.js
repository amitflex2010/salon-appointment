// The browser holds only a signed session for its own conversation, never an API key.
const SESSION = "salon.session";

async function session() {
  const saved = sessionStorage.getItem(SESSION);
  if (saved) return saved;
  const response = await fetch("/web/session", { method: "POST" });
  if (!response.ok) throw new Error("session");
  const { session: token } = await response.json();
  sessionStorage.setItem(SESSION, token);
  return token;
}

export function forgetSession() {
  sessionStorage.removeItem(SESSION);
}

const CHECK_FIRST = "Please ask me to check your appointment before trying again.";

/** Returns {reply} on success, otherwise {notice, expired?, clearPending?}. */
export async function sendMessage(message, { confirmAction = false, declineAction = false } = {}) {
  try {
    const response = await fetch("/web/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session: await session(), message, confirm_action: confirmAction, decline_action: declineAction }),
    });
    const body = await response.json().catch(() => null);
    if (response.ok && body) return { reply: body };
    if (response.status === 401) {
      return { expired: true, notice: "Your session expired, so this is a new conversation. Please start again." };
    }
    // A confirmation that failed without a clear answer may still have gone through.
    if (body?.outcome_unknown || (confirmAction && !body)) {
      return { clearPending: true, notice: `We couldn't confirm whether that went through. ${CHECK_FIRST}` };
    }
    if (response.status === 429) return { notice: "Too many messages. Please wait a minute and try again." };
    return { notice: typeof body?.detail === "string" ? body.detail : "Something went wrong. Please try again." };
  } catch {
    return {
      notice: confirmAction
        ? `The connection dropped. ${CHECK_FIRST}`
        : "I couldn't reach the salon. Please check your connection and try again.",
    };
  }
}
