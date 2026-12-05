export type User = {
  id: string; email: string; display_name: string; status: "active" | "disabled";
  roles: string[]; permissions: string[]; created_at: string;
  permission_overrides: Record<string, boolean>;
};
export type AuthResult = { user: User; csrf_token: string };
export type Permission = { code: string; description: string; owner_only: boolean };
export type Role = { code: string; description: string; permissions: string[] };
export type Audit = { id: string; actor_id: string | null; action: string; target_id: string;
  request_id: string; details: Record<string, unknown>; created_at: string };

let csrfToken = "";
export function setCsrfToken(token: string) { csrfToken = token; }
export function getCsrfToken() { return csrfToken; }
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body) headers.set("Content-Type", "application/json");
  if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch(`/api/v1${path}`, { ...options, headers, credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new ApiError(response.status, typeof data.detail === "string" ? data.detail : "请求失败，请稍后重试");
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "服务暂时不可用，请稍后重试";
}
