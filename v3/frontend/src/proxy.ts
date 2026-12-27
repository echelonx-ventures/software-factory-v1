import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

/**
 * Sends signed-out visitors to the login page. This only checks that a session
 * cookie exists; the API verifies it on every request.
 */
export function proxy(request: NextRequest) {
  if (request.cookies.has("sf_token")) return NextResponse.next();

  const url = request.nextUrl.clone();
  url.pathname = "/login";
  url.search = "";
  url.searchParams.set("callbackUrl", request.nextUrl.pathname);
  return NextResponse.redirect(url);
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/projects/:path*",
    "/settings/:path*",
    "/billing/:path*",
    "/admin/:path*",
    "/setup",
    "/confirm-email",
    "/invoices/:path*",
  ],
};
