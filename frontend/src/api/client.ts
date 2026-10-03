export const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") return detail[0].msg.replace(/^Value error, /, "");
  return fallback;
}

export async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: options?.body ? { "Content-Type": "application/json", ...options.headers } : options?.headers,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(apiError(payload, "Unable to complete the request."));
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
