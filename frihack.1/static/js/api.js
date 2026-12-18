const TOKEN_KEY = "industryx_token";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

export async function apiFetch(path, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const resp = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  if (resp.status === 401 && !path.includes("/auth/login")) {
    setToken("");
  }
  const contentType = resp.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await resp.json() : await resp.text();
  if (!resp.ok) {
    const msg = (data && data.detail) || (typeof data === "string" ? data : "Request failed");
    throw new Error(msg);
  }
  return data;
}

export const api = {
  get: (path) => apiFetch(path, { method: "GET" }),
  post: (path, body) => apiFetch(path, { method: "POST", body: JSON.stringify(body || {}) }),
  put: (path, body) => apiFetch(path, { method: "PUT", body: JSON.stringify(body || {}) }),
};

export function downloadCsv(reportType) {
  const token = getToken();
  const url = `/api/reports/export?report_type=${encodeURIComponent(reportType)}&token=${encodeURIComponent(token)}`;
  window.open(url, "_blank");
}
