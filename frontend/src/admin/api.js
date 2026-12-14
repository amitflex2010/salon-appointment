// Who is signed in: {kind: "staff" | "platform", token, username, salonId, mustChange}.
const SESSION = "salon.admin";

export function savedSession() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION));
  } catch {
    return null;
  }
}

export const saveSession = (session) =>
  session ? sessionStorage.setItem(SESSION, JSON.stringify(session)) : sessionStorage.removeItem(SESSION);

export async function request(url, { method = "GET", body } = {}) {
  const session = savedSession();
  const response = await fetch(url, {
    method,
    headers: {
      ...(body && { "Content-Type": "application/json" }),
      ...(session && { Authorization: `Bearer ${session.token}` }),
    },
    body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  // A wrong password at sign-in is also a 401, and must show its message.
  if (response.status === 401 && session) {
    saveSession(null);
    window.location.reload();
  }
  const detail = data?.detail;
  throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg || "Something went wrong.");
}

export const api = (path, options) => request(`/admin${path}`, options);
export const platformApi = (path, options) => request(`/platform${path}`, options);
