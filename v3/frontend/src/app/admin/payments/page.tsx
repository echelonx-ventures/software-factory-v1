"use client";

import { useEffect, useState } from "react";
import { FormError } from "@/components/AuthCard";
import { secondaryButton } from "@/components/ui";
import { errorMessage, listManualPayments, recordManualPayment, type ManualPayment } from "@/lib/api";
import { formatDate, formatPrice } from "@/lib/format";

const STATUS = { pending: "Waiting for first payment", active: "Paid until", past_due: "Late since" };

export default function AdminPaymentsPage() {
  const [items, setItems] = useState<ManualPayment[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    listManualPayments().then(setItems).catch((err) => setError(errorMessage(err)));
  }, []);

  const record = async (item: ManualPayment) => {
    const price = formatPrice(item.amount, item.currency);
    if (!confirm(`Confirm that ${item.organization} paid ${price} for one month?`)) return;
    setBusy(true);
    setError("");
    try {
      setItems(await recordManualPayment(item.id));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-zinc-400">
        Customers who pay outside this website. When a payment arrives, record it here: the plan then
        runs for one month. Card and UPI payments through a connected provider need no action.
      </p>
      {error && <FormError>{error}</FormError>}
      {items?.length === 0 && <p className="text-zinc-500">No manual payments are expected.</p>}
      {items?.map((item) => (
        <article key={item.id} className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 flex flex-wrap items-center gap-4">
          <div className="mr-auto min-w-0 text-sm text-zinc-400">
            <h2 className="font-medium text-white break-words">{item.organization}</h2>
            <p className="break-words">
              {item.email} · {item.plan} · {formatPrice(item.amount, item.currency)} · Reference{" "}
              <span className="font-mono text-zinc-200">{item.reference}</span>
            </p>
            <p className={item.status === "past_due" ? "text-red-400" : ""}>
              {STATUS[item.status]} {item.period_end && formatDate(item.period_end)}
            </p>
          </div>
          <button className={secondaryButton} disabled={busy} onClick={() => record(item)}>
            Record payment
          </button>
        </article>
      ))}
    </div>
  );
}
