import { randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { OAUTH_COOKIE, backToLogin, callbackUrl, publicUrl } from "@/lib/oauth";
import { API_URL, forwardedFor } from "@/lib/session";

/** Sends the visitor to an external provider to sign in. */
export async function GET(request: NextRequest) {
  const provider = request.nextUrl.searchParams.get("provider") ?? "";
  const base = await publicUrl();
  if (!base || !/^[0-9a-f-]{36}$/.test(provider)) {
    return backToLogin("This sign-in option is not available.");
  }

  const state = randomBytes(32).toString("base64url");
  const verifier = randomBytes(48).toString("base64url");
  try {
    const upstream = await fetch(`${API_URL}/auth/oauth/${provider}/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...forwardedFor(request.headers) },
      body: JSON.stringify({ redirect_uri: callbackUrl(base), state, verifier }),
      cache: "no-store",
    });
    const result = await upstream.json();
    if (!upstream.ok) return backToLogin(result.error.message);

    const response = NextResponse.redirect(result.data.url, 303);
    // Ties the answer to this browser, so nobody can be signed in by a prepared link
    response.cookies.set(OAUTH_COOKIE, JSON.stringify({ provider, state, verifier }), {
      httpOnly: true,
      secure: base.startsWith("https:"),
      sameSite: "lax",
      path: "/api/auth/oauth",
      maxAge: 600,
    });
    return response;
  } catch (error) {
    console.error("Could not start the sign-in", error);
    return backToLogin("The service is unavailable. Please try again shortly.");
  }
}
