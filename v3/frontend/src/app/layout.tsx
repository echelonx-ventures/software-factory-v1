import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { AuthProvider } from "@/lib/auth";
import { getSite } from "@/lib/get-site";
import { SiteProvider } from "@/lib/site";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export async function generateMetadata(): Promise<Metadata> {
  const site = await getSite();
  return site ? { title: `${site.site_name} - ${site.headline}`, description: site.tagline } : {};
}

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const site = await getSite();
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full bg-[var(--background)] text-[var(--foreground)]">
        {site ? (
          <SiteProvider site={site}>
            <AuthProvider>{children}</AuthProvider>
          </SiteProvider>
        ) : (
          <main className="min-h-screen flex items-center justify-center p-6 text-center text-zinc-300">
            We&apos;re temporarily unavailable. Please try again in a few minutes.
          </main>
        )}
      </body>
    </html>
  );
}
