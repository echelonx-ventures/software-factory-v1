import "server-only";
import { cache } from "react";
import { connection } from "next/server";
import { API_URL } from "@/lib/session";
import type { Site } from "@/lib/site";

/** Null when the API can't be reached. Read on every request, so changes show at once. */
export const getSite = cache(async (): Promise<Site | null> => {
  await connection();
  try {
    const res = await fetch(`${API_URL}/api/v1/site`, { cache: "no-store" });
    if (!res.ok) throw new Error(`The API returned ${res.status}`);
    return (await res.json()).data;
  } catch (error) {
    console.error("Could not load the site configuration", error);
    return null;
  }
});
