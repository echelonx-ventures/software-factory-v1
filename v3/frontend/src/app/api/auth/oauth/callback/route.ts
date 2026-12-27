import { timingSafeEqual } from "node:crypto";
import { NextRequest } from "next/server";
import { OAUTH_COOKIE, backToLogin, callbackUrl, publicUrl, redirectTo } from "@/lib/oauth";
import { API_URL, forwardedFor, setSession } from "@/lib/session";

function sameState(a: string, b: string) {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && timingSafeEqual(left, right);
}

/** Where the provider sends the visitor back to. */
export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const code = params.get("code");
  const base = await publicUrl();
  let pending: { provider: string; state: string; verifier: string } | null = null;
  try {
    pending = JSON.parse(request.cookies.get(OAUTH_COOKIE)?.value ?? "null");
  } catch {
    // treated like a missing cookie
  }

  if (!base || !pending || !sameState(params.get("state") ?? "", pending.state)) {
    return backToLogin("This sign-in link is invalid or has expired. Please try again.");
  }
  if (!code) return backToLogin("The sign-in was cancelled.");

  try {
    const upstream = await fetch(`${API_URL}/auth/oauth/${pending.provider}/finish`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": request.headers.get("user-agent") ?? "",
        ...forwardedFor(request.headers),
      },
      body: JSON.stringify({ code, redirect_uri: callbackUrl(base), verifier: pending.verifier }),
      cache: "no-store",
    });
    const result = await upstream.json();
    if (!upstream.ok) return backToLogin(result.error.message);

    // After '#', the token stays out of server logs
    const response = redirectTo(
      result.data.mfa_required ? `/login#mfa=${result.data.pending_token}` : "/dashboard"
    );
    response.cookies.set(OAUTH_COOKIE, "", { path: "/api/auth/oauth", maxAge: 0 });
    if (!result.data.mfa_required) setSession(response, result.data);
    return response;
  } catch (error) {
    console.error("Could not finish the sign-in", error);
    return backToLogin("The service is unavailable. Please try again shortly.");
  }
}
