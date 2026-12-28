import { NextRequest, NextResponse } from "next/server";
import {
  ACCESS_COOKIE,
  API_URL,
  REFRESH_COOKIE,
  clearSession,
  forwardedFor,
  refreshSession,
  setSession,
  type Tokens,
} from "@/lib/session";

const PASS_THROUGH_HEADERS = ["content-type", "content-disposition", "retry-after"];

/** Forwards a browser request to the API with the session's access token. */
async function handler(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> }
) {
  const { path } = await params;
  // Only the versioned API is exposed; dot segments would escape it
  if (path.some((segment) => segment === "." || segment === "..")) {
    return NextResponse.json({ error: { message: "Not found" } }, { status: 404 });
  }
  const target = `${API_URL}/api/v1/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`;
  const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();

  const send = (token?: string) =>
    fetch(target, {
      method: request.method,
      headers: {
        "Content-Type": request.headers.get("content-type") || "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...forwardedFor(request.headers),
      },
      body,
      cache: "no-store",
    });

  try {
    let upstream = await send(request.cookies.get(ACCESS_COOKIE)?.value);
    let renewed: Tokens | null = null;

    if (upstream.status === 401) {
      const refreshToken = request.cookies.get(REFRESH_COOKIE)?.value;
      renewed = refreshToken ? await refreshSession(refreshToken, request.headers) : null;
      if (renewed) upstream = await send(renewed.access_token);
    }

    const response = new NextResponse(upstream.body, { status: upstream.status });
    for (const name of PASS_THROUGH_HEADERS) {
      const value = upstream.headers.get(name);
      if (value) response.headers.set(name, value);
    }
    response.headers.set("Cache-Control", "no-store");
    if (renewed) setSession(response, renewed);
    else if (upstream.status === 401) clearSession(response);
    return response;
  } catch (error) {
    console.error("API request failed", request.method, target, error);
    return NextResponse.json(
      { error: { message: "The service is unavailable. Please try again shortly." } },
      { status: 502 }
    );
  }
}

export { handler as GET, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
