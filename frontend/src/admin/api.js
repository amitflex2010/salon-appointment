const TOKEN = "salon.admin";

export const savedToken = () => sessionStorage.getItem(TOKEN);
export const saveToken = (token) =>
  token ? sessionStorage.setItem(TOKEN, token) : sessionStorage.removeItem(TOKEN);

export async function api(path, { method = "GET", body } = {}) {
  const token = savedToken();
  const response = await fetch(`/admin${path}`, {
    method,
    headers: {
      ...(body && { "Content-Type": "application/json" }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  if (response.status === 401 && token) {
    saveToken(null);
    window.location.reload();
  }
  const detail = data?.detail;
  throw new Error(typeof detail === "string" ? detail : detail?.[0]?.msg || "Something went wrong.");
}
