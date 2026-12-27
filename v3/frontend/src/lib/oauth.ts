import "server-only";
import { NextResponse } from "next/server";
import { FLASH_COOKIE } from "@/lib/flash";
import { getSite } from "@/lib/get-site";

export const OAUTH_COOKIE = "sf_oauth";

/** The website's public address; behind a proxy the request itself doesn't reveal it. */
export async function publicUrl(): Promise<string | null> {
  return (await getSite())?.public_url ?? null;
}

export const callbackUrl = (base: string) => `${base}/api/auth/oauth/callback`;

/** A relative redirect stays on whatever address the visitor is using. */
export function redirectTo(path: string) {
  return new NextResponse(null, { status: 303, headers: { Location: path } });
}

export function backToLogin(message: string) {
  const response = redirectTo("/login");
  response.cookies.set(FLASH_COOKIE, message, { path: "/", maxAge: 60, sameSite: "lax" });
  response.cookies.delete(OAUTH_COOKIE);
  return response;
}
