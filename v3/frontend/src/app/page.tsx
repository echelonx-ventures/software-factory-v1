import Link from "next/link";
import { ArrowRight, Code, Download, Rocket, Shield } from "lucide-react";
import PlanFeatures from "@/components/PlanFeatures";
import { getSite } from "@/lib/get-site";
import { formatPrice, taxNote } from "@/lib/format";

const STEPS = [
  { icon: Rocket, title: "1. Describe it", text: "Say what the app should store and what people should be able to do." },
  { icon: Code, title: "2. AI writes it", text: "A web page, a Python backend and a database, planned to work together." },
  { icon: Shield, title: "3. It gets tested", text: "The app is checked and started. Problems found are fixed before you get it." },
  { icon: Download, title: "4. Download it", text: "A complete project with Docker files and instructions. The code is yours to change." },
];

const primaryLink =
  "inline-flex items-center gap-2 px-8 py-3.5 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all";
const secondaryLink =
  "px-8 py-3.5 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors font-semibold";

export default async function LandingPage() {
  const site = await getSite();
  if (!site) return null; // the layout explains that the service is unavailable

  return (
    <div className="min-h-screen">
      {site.setup_required && (
        <p className="bg-sky-500/10 border-b border-sky-500/20 text-center text-sm text-sky-300 p-3">
          This website isn&apos;t set up yet.{" "}
          <Link href="/signup" className="underline">
            Create the first account
          </Link>{" "}
          to configure it.
        </p>
      )}

      <section className="relative overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-b from-sky-500/10 via-transparent to-transparent" />
        <div className="relative max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-24 sm:py-32 text-center">
          <p className="text-lg font-bold text-sky-400 mb-6">{site.site_name}</p>
          <h1 className="text-4xl sm:text-6xl font-bold text-white mb-6 leading-tight">{site.headline}</h1>
          <p className="text-lg sm:text-xl text-zinc-400 mb-8 leading-relaxed">{site.tagline}</p>
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            {site.signup_enabled && (
              <Link href="/signup" className={primaryLink}>
                Get started
                <ArrowRight className="w-4 h-4" />
              </Link>
            )}
            <Link href="/login" className={secondaryLink}>
              Sign in
            </Link>
          </div>
        </div>
      </section>

      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-16">
        <h2 className="text-3xl font-bold text-white text-center mb-12">How it works</h2>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {STEPS.map((step) => (
            <div key={step.title} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/30">
              <step.icon className="w-8 h-8 text-sky-400 mb-4" />
              <h3 className="text-lg font-semibold text-white mb-2">{step.title}</h3>
              <p className="text-zinc-400 text-sm leading-relaxed">{step.text}</p>
            </div>
          ))}
        </div>
      </section>

      {site.plans.length > 0 && (
        <section className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-16">
          <h2 className="text-3xl font-bold text-white text-center mb-12">Pricing</h2>
          <div className="grid md:grid-cols-3 gap-6">
            {site.plans.map((plan) => (
              <div key={plan.code} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/30 space-y-6">
                <h3 className="text-lg font-semibold text-white">{plan.name}</h3>
                <p className="text-3xl font-bold text-white">
                  {formatPrice(plan.price_monthly, plan.currency)}
                  <span className="text-base font-normal text-zinc-500">
                    {" "}per month{plan.price_monthly > 0 && site.tax && `, ${taxNote(site.tax)}`}
                  </span>
                </p>
                <PlanFeatures plan={plan} />
              </div>
            ))}
          </div>
        </section>
      )}

      <footer className="border-t border-zinc-800 py-10 text-center text-sm text-zinc-500 space-y-2">
        {site.legal_published && (
          <nav aria-label="Legal" className="flex justify-center gap-6">
            <Link href="/terms" className="hover:text-zinc-300">Terms</Link>
            <Link href="/privacy" className="hover:text-zinc-300">Privacy</Link>
            <Link href="/refunds" className="hover:text-zinc-300">Refunds</Link>
          </nav>
        )}
        {site.support_email && (
          <p>
            <a href={`mailto:${site.support_email}`} className="hover:text-zinc-300">
              {site.support_email}
            </a>
          </p>
        )}
        <p>
          &copy; {new Date().getFullYear()} {site.site_name}
        </p>
      </footer>
    </div>
  );
}
