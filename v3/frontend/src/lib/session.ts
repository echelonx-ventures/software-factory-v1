import "server-only";
import type { NextResponse } from "next/server";

/** Where this server reaches the API. Read at runtime, never sent to the browser. */
export const API_URL = (process.env.API_URL || "http://localhost:8000").replace(/\/$/, "");

export const ACCESS_COOKIE = "sf_token";
export const REFRESH_COOKIE = "sf_refresh";

export interface Tokens {
  access_token: string;
  refresh_token: string;
}

const cookieOptions = {
  httpOnly: true,
  // Browsers drop Secure cookies on plain http; set COOKIE_SECURE=false only
  // when running a production build without HTTPS (e.g. on another machine's IP).
  secure: process.env.NODE_ENV === "production" && process.env.COOKIE_SECURE !== "false",
  sameSite: "lax" as const,
  path: "/",
  maxAge: 60 * 60 * 24 * 7, // lifetime of the refresh token
};

export function setSession(res: NextResponse, tokens: Tokens) {
  res.cookies.set(ACCESS_COOKIE, tokens.access_token, cookieOptions);
  res.cookies.set(REFRESH_COOKIE, tokens.refresh_token, cookieOptions);
}

export function clearSession(res: NextResponse) {
  res.cookies.delete(ACCESS_COOKIE);
  res.cookies.delete(REFRESH_COOKIE);
}

/** The API's rate limiter needs the visitor's address, not this server's. */
export function forwardedFor(headers: Headers): Record<string, string> {
  const value = headers.get("x-forwarded-for");
  return value ? { "X-Forwarded-For": value } : {};
}

/**
 * Refresh tokens are single-use, and a page can have several requests in flight
 * when the access token expires. Requests holding the same token share one refresh.
 */
const refreshes = new Map<string, Promise<Tokens | null>>();

export function refreshSession(refreshToken: string, visitor: Headers): Promise<Tokens | null> {
  const pending = refreshes.get(refreshToken);
  if (pending) return pending;

  const refresh = fetch(`${API_URL}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...forwardedFor(visitor) },
    body: JSON.stringify({ refresh_token: refreshToken }),
    cache: "no-store",
  }).then(async (res) => (res.ok ? ((await res.json()).data as Tokens) : null));

  refreshes.set(refreshToken, refresh);
  refresh.then(
    // Kept briefly for requests that were sent before the new cookie arrived
    () => setTimeout(() => refreshes.delete(refreshToken), 30_000),
    () => refreshes.delete(refreshToken)
  );
  return refresh;
}
