"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { FormError } from "@/components/AuthCard";
import Navbar from "@/components/Navbar";
import PlanFeatures from "@/components/PlanFeatures";
import BillingDetailsForm from "@/components/BillingDetailsForm";
import PaymentPanel from "@/components/PaymentPanel";
import { primaryButton, secondaryButton } from "@/components/ui";
import {
  ApiError,
  cancelSubscription,
  errorMessage,
  getBilling,
  getCurrentPlan,
  getUsage,
  refreshSubscription,
  saveBillingDetails,
  startCheckout,
  type Billing,
  type CurrentPlan,
  type Usage,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate, formatPrice, taxNote } from "@/lib/format";
import { useSite } from "@/lib/site";

function Meter({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  return (
    <div className="space-y-2">
      <p className="flex justify-between text-sm">
        <span className="text-zinc-400">{label}</span>
        <span className="text-white">
          {used.toLocaleString("en")} {limit === null ? "(unlimited)" : `of ${limit.toLocaleString("en")}`}
        </span>
      </p>
      {limit !== null && (
        <div className="h-2 bg-zinc-800 rounded-full overflow-hidden">
          <div
            className={`h-full ${used >= limit ? "bg-red-500" : "bg-sky-500"}`}
            style={{ width: `${limit ? Math.min(100, (used / limit) * 100) : 100}%` }}
          />
        </div>
      )}
    </div>
  );
}

const POLL_MS = 5000;

export default function BillingPage() {
  const { user } = useAuth();
  const { plans, support_email, legal_published, tax: taxPrices } = useSite();
  const [plan, setPlan] = useState<CurrentPlan | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  /** Stays null for members who may not manage billing. */
  const [billing, setBilling] = useState<Billing | null>(null);
  const [choosing, setChoosing] = useState<string | null>(null);
  const [ordered, setOrdered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const orgId = user?.org_id;

  const loadPlan = useCallback(async () => {
    if (!orgId) return;
    const [loadedPlan, loadedUsage] = await Promise.all([getCurrentPlan(orgId), getUsage(orgId)]);
    setPlan(loadedPlan);
    setUsage(loadedUsage);
  }, [orgId]);

  useEffect(() => {
    if (!orgId) return;
    Promise.all([getCurrentPlan(orgId), getUsage(orgId)])
      .then(([loadedPlan, loadedUsage]) => {
        setPlan(loadedPlan);
        setUsage(loadedUsage);
        return getBilling(orgId);
      })
      .then(setBilling)
      .catch((err) => {
        if (!(err instanceof ApiError && err.status === 403)) setError(errorMessage(err));
      });
  }, [orgId]);

  const pendingId = billing?.pending?.id;
  useEffect(() => {
    if (!pendingId) return;
    const timer = setInterval(() => {
      refreshSubscription(pendingId)
        .then((latest) => {
          setBilling(latest);
          if (latest.pending?.id !== pendingId) return loadPlan();
        })
        .catch(console.error); // tried again by the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [pendingId, loadPlan]);

  /** Returns whether it worked. */
  const run = async (action: () => Promise<Billing>) => {
    setBusy(true);
    setError("");
    try {
      setBilling(await action());
      setChoosing(null);
      await loadPlan();
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const buy = (planCode: string, providerId: string) => {
    if (!orgId) return;
    setOrdered(true);
    run(() => startCheckout(orgId, planCode, providerId));
  };

  const nameOf = (code: string) => plans.find((p) => p.code === code)?.name ?? code;
  const { current, pending, providers = [], payments = [], tax } = billing ?? {};
  const detailsMissing = tax != null && tax.details === null;

  return (
    <div className="min-h-screen">
      <Navbar />
      <main className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        <h1 className="text-2xl font-bold text-white">Billing</h1>
        {error && <FormError>{error}</FormError>}

        {plan && usage && (
          <section className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
            <h2 className="text-lg font-semibold text-white">Your plan: {nameOf(plan.plan)}</h2>
            <Meter label="Builds this month" used={usage.builds} limit={plan.quota.builds} />
            {plan.quota.tokens_k !== null && (
              <Meter label="AI tokens this month" used={usage.tokens} limit={plan.quota.tokens_k * 1000} />
            )}
            {current && (
              <div className="pt-2 flex flex-wrap items-center gap-4 text-sm text-zinc-400">
                <p className={`mr-auto ${current.status === "past_due" ? "text-red-400" : ""}`}>
                  {current.status === "past_due"
                    ? `Your last payment did not arrive. Please check it at ${current.provider}.`
                    : current.cancel_at_period_end
                      ? `Cancelled. Your plan ends on ${current.period_end ? formatDate(current.period_end) : "the last paid day"}.`
                      : `${formatPrice(current.amount, current.currency)} per month with ${current.provider}. ` +
                        `Next payment ${current.period_end ? formatDate(current.period_end) : "in a month"}.`}
                </p>
                {!current.cancel_at_period_end && (
                  <button
                    className={secondaryButton}
                    disabled={busy}
                    onClick={() => {
                      if (confirm("Cancel your subscription? You keep the plan until the end of the month you paid for.")) {
                        run(() => cancelSubscription(current.id));
                      }
                    }}
                  >
                    Cancel subscription
                  </button>
                )}
                {current.instructions && (
                  <p className="w-full whitespace-pre-wrap">
                    {current.instructions}
                    {"\n"}Reference: {current.reference}
                  </p>
                )}
              </div>
            )}
          </section>
        )}

        {pending && (
          <PaymentPanel
            pending={pending}
            planName={nameOf(pending.plan)}
            busy={busy}
            justOrdered={ordered}
            onCancel={() => run(() => cancelSubscription(pending.id))}
          />
        )}

        {tax && orgId && providers.length > 0 && (
          <BillingDetailsForm
            details={tax.details}
            busy={busy}
            onSave={(details) => run(() => saveBillingDetails(orgId, details))}
          />
        )}

        <section className="space-y-4">
          <h2 className="text-lg font-semibold text-white">Plans</h2>
          <div className="grid md:grid-cols-3 gap-6">
            {plans.map((option) => {
              const isCurrent = plan?.plan === option.code && !current?.cancel_at_period_end;
              const canBuy = option.price_monthly > 0 && providers.length > 0 && plan && !isCurrent && !pending && !detailsMissing;
              const quote = tax?.quotes[option.code];
              return (
                <div key={option.code} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/30 space-y-4">
                  <h3 className="font-semibold text-white">{option.name}</h3>
                  <p className="text-2xl font-bold text-white">
                    {formatPrice(option.price_monthly, option.currency)}
                    <span className="text-sm font-normal text-zinc-500">
                      {" "}per month{option.price_monthly > 0 && taxPrices && `, ${taxNote(taxPrices)}`}
                    </span>
                  </p>
                  {quote && quote.taxes.length > 0 && (
                    <p className="text-sm text-zinc-400">
                      {formatPrice(Number(quote.net), option.currency)}
                      {quote.taxes.map((t) => ` + ${formatPrice(Number(t.amount), option.currency)} ${t.name}`)} ={" "}
                      <span className="text-white">{formatPrice(Number(quote.total), option.currency)}</span>
                    </p>
                  )}
                  {quote?.reverse_charge && (
                    <p className="text-sm text-zinc-400">No tax is charged: your business accounts for it.</p>
                  )}
                  <PlanFeatures plan={option} />
                  {isCurrent && <p className="text-sm text-green-400">Your plan</p>}
                  {canBuy && choosing !== option.code && (
                    <button
                      className={primaryButton}
                      disabled={busy}
                      onClick={() => {
                        if (providers.length === 1 && !current) {
                          buy(option.code, providers[0].id);
                        } else {
                          setChoosing(option.code);
                        }
                      }}
                    >
                      Choose {option.name}
                    </button>
                  )}
                  {canBuy && choosing === option.code && (
                    <div className="space-y-2">
                      {current && (
                        <p className="text-xs text-zinc-400">
                          Your current subscription ends as soon as this one is paid. Its unused days
                          are not refunded.
                        </p>
                      )}
                      {providers.map((provider) => (
                        <button
                          key={provider.id}
                          disabled={busy}
                          onClick={() => buy(option.code, provider.id)}
                          className={`${secondaryButton} w-full`}
                        >
                          Pay with {provider.name}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          {(providers.length === 0 || support_email) && (
            <p className="text-sm text-zinc-400">
              {support_email ? (
                <>
                  Questions about your plan? Write to{" "}
                  <a href={`mailto:${support_email}`} className="text-sky-400 hover:text-sky-300">
                    {support_email}
                  </a>
                  .
                </>
              ) : (
                billing && "Plans can't be bought online yet."
              )}
            </p>
          )}
        </section>

        {legal_published && providers.length > 0 && (
          <p className="text-sm text-zinc-400">
            Subscriptions renew every month until cancelled. See the{" "}
            <Link href="/refunds" target="_blank" className="text-sky-400 hover:text-sky-300">refund policy</Link>.
          </p>
        )}

        {payments.length > 0 && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold text-white">Payments</h2>
            <ul className="divide-y divide-zinc-800 text-sm text-zinc-300">
              {payments.map((payment, i) => (
                <li key={i} className="py-3 flex flex-wrap gap-x-6 gap-y-1">
                  <span className="w-32">{formatDate(payment.paid_at)}</span>
                  <span className="mr-auto">{nameOf(payment.plan)}</span>
                  <span className="text-white">{formatPrice(payment.amount, payment.currency)}</span>
                  {payment.invoice && (
                    <Link href={`/invoices/${payment.invoice.id}`} className="text-sky-400 hover:text-sky-300">
                      Invoice {payment.invoice.number}
                    </Link>
                  )}
                  {payment.receipt_url && (
                    <a href={payment.receipt_url} target="_blank" rel="noopener noreferrer" className="text-sky-400 hover:text-sky-300">
                      Receipt
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
      </main>
    </div>
  );
}
