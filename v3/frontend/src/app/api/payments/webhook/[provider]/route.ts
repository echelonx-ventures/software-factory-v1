import { NextRequest, NextResponse } from "next/server";
import { API_URL, forwardedFor } from "@/lib/session";

const SIGNATURE_HEADERS = ["stripe-signature", "x-razorpay-signature"];

/** Passes a payment provider's notification on, byte for byte, so its signature stays valid. */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ provider: string }> }
) {
  const { provider } = await params;
  const headers: Record<string, string> = {
    "Content-Type": request.headers.get("content-type") || "application/json",
    ...forwardedFor(request.headers),
  };
  for (const name of SIGNATURE_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers[name] = value;
  }
  try {
    const upstream = await fetch(`${API_URL}/api/v1/payments/webhook/${encodeURIComponent(provider)}`, {
      method: "POST",
      headers,
      body: await request.arrayBuffer(),
      cache: "no-store",
    });
    return new NextResponse(null, { status: upstream.status });
  } catch (error) {
    console.error("Payment webhook could not reach the API", error);
    return new NextResponse(null, { status: 502 }); // the provider will send it again
  }
}
