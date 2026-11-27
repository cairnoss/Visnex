import { useAuthStore } from "../stores/authStore";

export class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = useAuthStore.getState().token;
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && path !== "/api/v1/auth/login") {
    useAuthStore.getState().logout();
  }
  const text = await res.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  if (!res.ok) {
    const detail =
      typeof parsed === "object" && parsed !== null && "detail" in parsed
        ? JSON.stringify((parsed as { detail: unknown }).detail)
        : text || `HTTP ${res.status}`;
    throw new ApiError(res.status, detail, parsed);
  }
  return parsed as T;
}

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const token = useAuthStore.getState().token ?? "";
  const sep = path.includes("?") ? "&" : "?";
  return `${proto}//${window.location.host}${path}${sep}token=${encodeURIComponent(token)}`;
}
