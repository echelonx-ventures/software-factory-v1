"use client";

import { useEffect, useState } from "react";
import { FormError, inputClass } from "@/components/AuthCard";
import { dangerButton, primaryButton, secondaryButton } from "@/components/ui";
import { errorMessage, getPlans, savePlans, type Plan } from "@/lib/api";

type Limit = "builds" | "tokens_k";

const NEW_PLAN: Plan = {
  code: "",
  name: "",
  price_monthly: 0,
  currency: "USD",
  builds: 10,
  tokens_k: null,
  api_requests: null,
  features: [],
  is_public: true,
  is_default: false,
};

function Labelled({ label, help, children }: { label: string; help?: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm text-zinc-300 space-y-1.5">
      <span>{label}</span>
      {children}
      {help && <span className="block text-xs text-zinc-500">{help}</span>}
    </label>
  );
}

export default function AdminPlansPage() {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [savedCodes, setSavedCodes] = useState<string[]>([]);
  const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState("");

  const show = (loaded: Plan[]) => {
    setPlans(loaded);
    setSavedCodes(loaded.map((p) => p.code));
  };

  useEffect(() => {
    getPlans().then(show).catch((err) => setError(errorMessage(err)));
  }, []);

  if (!plans) return error ? <FormError>{error}</FormError> : <p className="text-zinc-500">Loading...</p>;

  const change = (next: Plan[]) => {
    setStatus("idle");
    setPlans(next);
  };
  const update = (index: number, values: Partial<Plan>) =>
    change(plans.map((plan, i) => (i === index ? { ...plan, ...values } : plan)));
  const limit = (index: number, key: Limit, text: string) =>
    update(index, { [key]: text === "" ? null : Number(text) });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStatus("saving");
    setError("");
    try {
      show(await savePlans(plans));
      setStatus("saved");
    } catch (err) {
      setError(errorMessage(err));
      setStatus("idle");
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <p className="text-sm text-zinc-400">
        Shown on the home page in this order. Customers pay with the payment providers you add under
        Providers. A new price applies to new subscriptions; existing ones keep the price they started with.
      </p>
      {plans.map((plan, i) => (
        <fieldset key={i} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <legend className="px-2 text-white font-medium">{plan.name || "New plan"}</legend>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <Labelled label="Name">
              <input required className={inputClass} value={plan.name} onChange={(e) => update(i, { name: e.target.value })} />
            </Labelled>
            <Labelled label="Code" help="Lowercase letters, numbers, - and _. Fixed once saved.">
              <input
                required
                pattern="[a-z0-9][a-z0-9_\-]*"
                disabled={savedCodes.includes(plan.code) && savedCodes[i] === plan.code}
                className={`${inputClass} disabled:opacity-50`}
                value={plan.code}
                onChange={(e) => update(i, { code: e.target.value })}
              />
            </Labelled>
            <Labelled label="Price per month">
              <input type="number" required min={0} step="0.01" className={inputClass} value={plan.price_monthly}
                onChange={(e) => update(i, { price_monthly: Number(e.target.value) })} />
            </Labelled>
            <Labelled label="Currency" help="Three-letter code, such as USD or INR.">
              <input required pattern="[A-Z]{3}" className={inputClass} value={plan.currency}
                onChange={(e) => update(i, { currency: e.target.value.toUpperCase() })} />
            </Labelled>
            <Labelled label="Builds per month" help="Empty means unlimited.">
              <input type="number" min={0} className={inputClass} value={plan.builds ?? ""}
                onChange={(e) => limit(i, "builds", e.target.value)} />
            </Labelled>
            <Labelled label="AI tokens per month (thousands)" help="Empty means unlimited.">
              <input type="number" min={0} className={inputClass} value={plan.tokens_k ?? ""}
                onChange={(e) => limit(i, "tokens_k", e.target.value)} />
            </Labelled>
          </div>
          <Labelled label="Other features, one per line">
            <textarea rows={3} className={inputClass} value={plan.features.join("\n")}
              onChange={(e) => update(i, { features: e.target.value.split("\n") })} />
          </Labelled>
          <div className="flex flex-wrap items-center gap-6 text-sm text-zinc-300">
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-sky-500" checked={plan.is_public}
                onChange={(e) => update(i, { is_public: e.target.checked })} />
              Show on the home page
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" name="default-plan" className="accent-sky-500" checked={plan.is_default}
                onChange={() => change(plans.map((p, k) => ({ ...p, is_default: k === i })))} />
              New customers start here
            </label>
            <button type="button" className={`${dangerButton} ml-auto`} onClick={() => change(plans.filter((_, k) => k !== i))}>
              Remove
            </button>
          </div>
        </fieldset>
      ))}
      {error && <FormError>{error}</FormError>}
      <div className="flex items-center gap-4">
        <button type="submit" disabled={status === "saving"} className={primaryButton}>
          {status === "saving" ? "Saving..." : "Save plans"}
        </button>
        <button type="button" className={secondaryButton} onClick={() => change([...plans, NEW_PLAN])}>
          Add plan
        </button>
        {status === "saved" && <p role="status" className="text-sm text-green-400">Saved.</p>}
      </div>
    </form>
  );
}
