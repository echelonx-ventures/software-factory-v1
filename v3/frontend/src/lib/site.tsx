"use client";

import { createContext, useContext, type ReactNode } from "react";

export interface PublicPlan {
  code: string;
  name: string;
  price_monthly: number;
  currency: string;
  builds: number | null;
  features: string[];
  is_default: boolean;
}

/** Public configuration, all of it set in the admin panel. */
export interface Site {
  site_name: string;
  headline: string;
  tagline: string;
  public_url: string | null;
  support_email: string | null;
  signup_enabled: boolean;
  password_min_length: number;
  setup_required: boolean;
  legal_published: boolean;
  /** Whether prices include tax; null while tax is turned off. */
  tax: "included" | "added" | null;
  sign_in_providers: { id: string; name: string }[];
  plans: PublicPlan[];
}

const SiteContext = createContext<Site | null>(null);

export function SiteProvider({ site, children }: { site: Site; children: ReactNode }) {
  return <SiteContext.Provider value={site}>{children}</SiteContext.Provider>;
}

export function useSite(): Site {
  const site = useContext(SiteContext);
  if (!site) throw new Error("useSite must be used inside SiteProvider");
  return site;
}
