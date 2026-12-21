/**
 * Small client for the backend API.
 *
 * - The session lives in an HttpOnly cookie that JavaScript cannot read.
 * - The CSRF token comes from the session response and is kept in memory only.
 *   It is sent as X-CSRF-Token on every POST/PUT/PATCH/DELETE.
 */

import { markAsleep, noteServerAnswered, whenAwake } from "./serverWake";

export type OrganizationSummary = {
  id: string;
  name: string;
  slug: string;
  kind: "business" | "agency";
  role: string;
  /** approved, or pending / declined / removed while the organisation may not be used. */
  approval_status?: "pending" | "approved" | "declined" | "removed";
};

export type Session = {
  user: { id: string; email: string; full_name: string; email_verified: boolean };
  organizations: OrganizationSummary[];
  current_organization_id: string | null;
  csrf_token: string;
  mfa_enabled: boolean;
  mfa_required: boolean;
  /** False while billing is switched off: no plans, trials or Pay buttons. */
  billing_enabled?: boolean;
  /** Set while the current organisation is waiting for approval, or was declined or removed. */
  approval?: { status: "pending" | "declined" | "removed"; message: string; organization_name: string } | null;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public retryAfter?: number,
  ) {
    super(message);
  }
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    // FastAPI validation errors: a list of { loc, msg }.
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { loc?: unknown[]; msg?: string };
      const field = first.loc?.[first.loc.length - 1];
      const msg = (first.msg ?? "Invalid value").replace(/^Value error, /, "");
      return field && typeof field === "string" ? `${labelFor(field)}: ${msg}` : msg;
    }
  }
  if (status >= 500) return "Something went wrong on our side. Please try again.";
  return "The request could not be completed.";
}

function labelFor(field: string): string {
  const labels: Record<string, string> = {
    email: "Email",
    password: "Password",
    full_name: "Full name",
    organization_name: "Organisation name",
    name: "Name",
    code: "Code",
    business_name: "Business name",
    website: "Website",
    description: "Description",
    hex: "Colour code",
    monthly_budget: "Budget",
    tagline: "Tagline",
    title: "Title",
    content: "Text",
  };
  return labels[field] ?? field;
}

/** The host's own "waking up" page (not JSON from our API) means the server is asleep. */
function hostWakingPage(r: Response): boolean {
  if (![502, 503, 504].includes(r.status)) return false;
  return !(r.headers.get("content-type") ?? "").includes("application/json");
}

/** Upload a file (multipart form). The browser sets the content type and boundary. */
export async function upload<T>(path: string, form: FormData): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  await whenAwake();
  let response: Response;
  try {
    response = await fetch(path, { method: "POST", headers, credentials: "same-origin", body: form });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (hostWakingPage(response)) {
    markAsleep();
    throw new ApiError(503, "The server was waking up. Please try again in a moment.");
  }
  noteServerAnswered();
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 413) throw new ApiError(413, "This file is too big.");
    throw new ApiError(response.status, messageFrom(body, response.status));
  }
  return body as T;
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const send = async (): Promise<Response> => {
    await whenAwake();
    try {
      return await fetch(path, {
        method,
        headers,
        credentials: "same-origin",
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
      });
    } catch {
      throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
    }
  };
  let response = await send();
  if (hostWakingPage(response)) {
    // The server fell asleep since it last answered. Wait for it, then (for reads only,
    // which are safe to repeat) try once more.
    markAsleep();
    if (method !== "GET") {
      throw new ApiError(503, "The server was waking up. Please try again in a moment.");
    }
    response = await send();
  }
  if (!hostWakingPage(response)) noteServerAnswered();

  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const retry = Number(response.headers.get("Retry-After")) || undefined;
    let message = messageFrom(body, response.status);
    if (response.status === 429 && retry) {
      message = `Too many attempts. Please wait ${Math.ceil(retry / 60)} minute(s) and try again.`;
    }
    throw new ApiError(response.status, message, retry);
  }
  if (body && typeof body === "object" && "csrf_token" in body) {
    setCsrfToken((body as Session).csrf_token);
  }
  return body as T;
}
