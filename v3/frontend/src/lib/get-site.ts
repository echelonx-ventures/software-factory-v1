import "server-only";
import { cache } from "react";
import { headers } from "next/headers";
import { API_URL, forwardedFor } from "@/lib/session";
import type { Site } from "@/lib/site";

/** Null when the API can't be reached. Read on every request, so changes show at once. */
export const getSite = cache(async (): Promise<Site | null> => {
  const visitor = forwardedFor(await headers());
  try {
    const res = await fetch(`${API_URL}/api/v1/site`, { cache: "no-store", headers: visitor });
    if (!res.ok) throw new Error(`The API returned ${res.status}`);
    return (await res.json()).data;
  } catch (error) {
    console.error("Could not load the site configuration", error);
    return null;
  }
});
