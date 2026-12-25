import Link from "next/link";
import {
  Rocket,
  Code,
  Database,
  Shield,
  CheckCircle,
  Download,
  ArrowRight,
  Zap,
  Github,
  Twitter,
} from "lucide-react";

const FEATURES = [
  {
    icon: Rocket,
    title: "1. AI Planning",
    description:
      "Describe your project in natural language. Our AI breaks it into modules and creates a detailed build plan.",
  },
  {
    icon: Code,
    title: "2. Frontend Generation",
    description:
      "Production-quality React components with Tailwind CSS, responsive layouts, and dark theme support.",
  },
  {
    icon: Code,
    title: "3. Backend Generation",
    description:
      "RESTful APIs with authentication, validation, and error handling. FastAPI or Express.js scaffolding.",
  },
  {
    icon: Database,
    title: "4. Database Schema",
    description:
      "SQL or NoSQL schemas generated from your data models with migrations and seeding scripts.",
  },
  {
    icon: Shield,
    title: "5. QA & Security",
    description:
      "Automated testing, linting, security scanning, and performance analysis on every build.",
  },
  {
    icon: Download,
    title: "6. Release & Deploy",
    description:
      "Package artifacts, Docker configs, and deployment scripts ready for production.",
  },
];

const PRICING = [
  {
    name: "Starter",
    price: "$0",
    period: "/month",
    features: ["3 builds/month", "Basic modules", "Community support", "1 team member"],
    cta: "Get Started Free",
    highlighted: false,
  },
  {
    name: "Pro",
    price: "$49",
    period: "/month",
    features: [
      "Unlimited builds",
      "All modules",
      "Priority support",
      "Up to 5 team members",
      "Custom templates",
    ],
    cta: "Start Pro Trial",
    highlighted: true,
  },
  {
    name: "Enterprise",
    price: "$199",
    period: "/month",
    features: [
      "Unlimited everything",
      "Dedicated infrastructure",
      "24/7 support",
      "Unlimited team members",
      "Custom integrations",
      "SLA guarantee",
    ],
    cta: "Contact Sales",
    highlighted: false,
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen">
      {/* Hero */}
      <section className="relative overflow-hidden">
        {/* Gradient background */}
        <div className="absolute inset-0 bg-gradient-to-b from-sky-500/10 via-transparent to-transparent" />

        <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-24 sm:py-32">
          <div className="text-center max-w-3xl mx-auto">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-sky-500/10 border border-sky-500/20 text-sky-400 text-sm mb-6">
              <Zap className="w-4 h-4" />
              Powered by AI
            </div>
            <h1 className="text-4xl sm:text-6xl font-bold text-white mb-6 leading-tight">
              AI-Powered{" "}
              <span className="bg-gradient-to-r from-sky-400 to-blue-500 bg-clip-text text-transparent">
                Software Factory
              </span>
            </h1>
            <p className="text-lg sm:text-xl text-zinc-400 mb-8 leading-relaxed">
              Describe your app. Our AI plans, codes, tests, and deploys production-ready software in minutes -- not months.
            </p>
            <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
              <Link
                href="/signup"
                className="flex items-center gap-2 px-8 py-3.5 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all shadow-lg shadow-sky-500/20"
              >
                Start Building Free
                <ArrowRight className="w-4 h-4" />
              </Link>
              <Link
                href="/login"
                className="px-8 py-3.5 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors font-semibold"
              >
                Sign In
              </Link>
            </div>
          </div>

          {/* Demo visualization */}
          <div className="mt-16 max-w-4xl mx-auto">
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/80 overflow-hidden shadow-2xl">
              <div className="flex items-center gap-2 px-4 py-3 border-b border-zinc-800">
                <div className="w-3 h-3 rounded-full bg-red-500" />
                <div className="w-3 h-3 rounded-full bg-yellow-500" />
                <div className="w-3 h-3 rounded-full bg-green-500" />
                <span className="ml-4 text-xs text-zinc-600">software-factory</span>
              </div>
              <div className="p-6 space-y-4 font-mono text-sm">
                <div className="text-zinc-500">$ Describe your project:</div>
                <div className="text-green-400">
                  &gt; Build a SaaS dashboard with auth, analytics, and team management
                </div>
                <div className="text-zinc-500 pt-2">[1/7] Planning modules...</div>
                <div className="text-green-400 flex items-center gap-2">
                  <CheckCircle className="w-4 h-4" />
                  Plan complete: 7 modules identified
                </div>
                <div className="text-zinc-500">[2/7] Generating frontend...</div>
                <div className="text-green-400 flex items-center gap-2">
                  <CheckCircle className="w-4 h-4" />
                  24 components created
                </div>
                <div className="text-zinc-500">[3/7] Generating backend...</div>
                <div className="text-blue-400 flex items-center gap-2">
                  <div className="w-4 h-4 rounded-full border-2 border-blue-400 border-t-transparent animate-spin" />
                  Building API endpoints...
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Features */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-24">
        <div className="text-center mb-16">
          <h2 className="text-3xl sm:text-4xl font-bold text-white mb-4">
            How It Works
          </h2>
          <p className="text-zinc-400 text-lg max-w-2xl mx-auto">
            A fully automated pipeline that turns ideas into production-ready code
          </p>
        </div>
        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
          {FEATURES.map((feature, i) => (
            <div
              key={i}
              className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/30 hover:bg-zinc-900/60 hover:border-zinc-700 transition-all group"
            >
              <feature.icon className="w-8 h-8 text-sky-400 mb-4 group-hover:text-sky-300" />
              <h3 className="text-lg font-semibold text-white mb-2">
                {feature.title}
              </h3>
              <p className="text-zinc-400 text-sm leading-relaxed">
                {feature.description}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* Pricing */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-24">
        <div className="text-center mb-16">
          <h2 className="text-3xl sm:text-4xl font-bold text-white mb-4">
            Simple Pricing
          </h2>
          <p className="text-zinc-400 text-lg">
            Start free, scale as you grow
          </p>
        </div>
        <div className="grid md:grid-cols-3 gap-6 max-w-5xl mx-auto">
          {PRICING.map((plan, i) => (
            <div
              key={i}
              className={`p-6 rounded-xl border ${
                plan.highlighted
                  ? "border-sky-500/50 bg-sky-500/5 ring-1 ring-sky-500/20"
                  : "border-zinc-800 bg-zinc-900/30"
              } flex flex-col`}
            >
              <div className="mb-6">
                <h3 className="text-lg font-semibold text-white mb-2">
                  {plan.name}
                </h3>
                <div className="flex items-baseline gap-1">
                  <span className="text-3xl font-bold text-white">{plan.price}</span>
                  <span className="text-zinc-500">{plan.period}</span>
                </div>
              </div>
              <ul className="space-y-3 mb-8 flex-1">
                {plan.features.map((f, j) => (
                  <li key={j} className="flex items-center gap-2 text-sm text-zinc-400">
                    <CheckCircle className="w-4 h-4 text-green-400 shrink-0" />
                    {f}
                  </li>
                ))}
              </ul>
              <Link
                href="/signup"
                className={`block text-center py-3 rounded-xl font-semibold transition-colors ${
                  plan.highlighted
                    ? "bg-sky-500 text-white hover:bg-sky-400"
                    : "border border-zinc-700 text-zinc-300 hover:bg-zinc-800"
                }`}
              >
                {plan.cta}
              </Link>
            </div>
          ))}
        </div>
      </section>

      {/* CTA */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-24">
        <div className="text-center p-12 rounded-2xl border border-zinc-800 bg-zinc-900/50">
          <h2 className="text-3xl font-bold text-white mb-4">
            Ready to build something amazing?
          </h2>
          <p className="text-zinc-400 mb-8 max-w-xl mx-auto">
            Join thousands of developers shipping faster with AI-powered software generation.
          </p>
          <Link
            href="/signup"
            className="inline-flex items-center gap-2 px-8 py-3.5 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all"
          >
            Start Building Now
            <ArrowRight className="w-4 h-4" />
          </Link>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-zinc-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
          <div className="flex flex-col md:flex-row items-center justify-between gap-6">
            <div className="flex items-center gap-2 text-lg font-bold">
              <span className="text-sky-400">SF</span>
              <span>Software Factory</span>
            </div>
            <div className="flex items-center gap-6 text-sm text-zinc-500">
              <a href="#" className="hover:text-zinc-300 transition-colors">
                Documentation
              </a>
              <a href="#" className="hover:text-zinc-300 transition-colors">
                API
              </a>
              <a href="#" className="hover:text-zinc-300 transition-colors">
                Status
              </a>
              <a href="#" className="hover:text-zinc-300 transition-colors">
                Contact
              </a>
            </div>
            <div className="flex items-center gap-4">
              <a href="#" className="text-zinc-500 hover:text-zinc-300 transition-colors">
                <Github className="w-5 h-5" />
              </a>
              <a href="#" className="text-zinc-500 hover:text-zinc-300 transition-colors">
                <Twitter className="w-5 h-5" />
              </a>
            </div>
          </div>
          <div className="mt-8 pt-8 border-t border-zinc-800/50 text-center text-xs text-zinc-600">
            &copy; {new Date().getFullYear()} Software Factory. All rights reserved.
          </div>
        </div>
      </footer>
    </div>
  );
}
