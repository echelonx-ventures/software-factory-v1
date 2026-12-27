import { NextRequest, NextResponse } from "next/server";
import {
  ACCESS_COOKIE,
  API_URL,
  clearSession,
  forwardedFor,
  setSession,
} from "@/lib/session";

const ENDPOINTS: Record<string, string> = {
  login: "/auth/login",
  mfa: "/auth/login/mfa",
  signup: "/auth/register",
  forgot: "/auth/password/forgot",
  reset: "/auth/password/reset",
};

/** Signs in or up. Tokens stay in httpOnly cookies; the page only gets the user. */
export async function POST(request: NextRequest) {
  const { action, ...data } = await request.json().catch(() => ({}));

  if (action === "logout") {
    const token = request.cookies.get(ACCESS_COOKIE)?.value;
    if (token) {
      await fetch(`${API_URL}/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }).catch((error) => console.error("Logout could not reach the API", error));
    }
    const response = NextResponse.json({ ok: true });
    clearSession(response);
    return response;
  }

  const endpoint = ENDPOINTS[action];
  if (!endpoint) {
    return NextResponse.json({ error: { message: "Invalid action" } }, { status: 400 });
  }

  try {
    const upstream = await fetch(`${API_URL}${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...forwardedFor(request.headers) },
      body: JSON.stringify(data),
      cache: "no-store",
    });
    const result = await upstream.json();
    if (!upstream.ok) {
      return NextResponse.json({ error: result.error }, { status: upstream.status });
    }
    if (result.data.mfa_required) {
      return NextResponse.json({
        data: { mfa_required: true, pending_token: result.data.pending_token },
      });
    }
    if (!result.data.access_token) {
      return NextResponse.json({ data: { message: result.data.message } });
    }
    const response = NextResponse.json({ data: { user: result.data.user } });
    setSession(response, result.data);
    return response;
  } catch (error) {
    console.error("Authentication request failed", error);
    return NextResponse.json(
      { error: { message: "The service is unavailable. Please try again shortly." } },
      { status: 502 }
    );
  }
}
