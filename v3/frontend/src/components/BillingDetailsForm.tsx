"use client";

import { useState } from "react";
import { inputClass } from "@/components/AuthCard";
import PlaceFields, { usePlaces } from "@/components/PlaceFields";
import { primaryButton, secondaryButton } from "@/components/ui";
import type { BillingDetails } from "@/lib/api";

const EMPTY: BillingDetails = { name: "", address: "", country: "", region: "", tax_number: "" };

interface Props {
  details: BillingDetails | null;
  busy: boolean;
  /** Resolves to whether they were saved. */
  onSave: (details: BillingDetails) => Promise<boolean>;
}

/** Who invoices are addressed to. Also decides which tax is charged. */
export default function BillingDetailsForm({ details, busy, onSave }: Props) {
  const places = usePlaces();
  const [draft, setDraft] = useState<BillingDetails | null>(null);

  if (details && !draft) {
    const names = places?.regions[details.country];
    return (
      <section className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 flex flex-wrap items-start gap-4">
        <div className="mr-auto min-w-0 text-sm text-zinc-400 break-words">
          <h2 className="text-lg font-semibold text-white mb-2">Billing details</h2>
          <p className="text-zinc-200">{details.name}</p>
          <p className="whitespace-pre-line">{details.address}</p>
          <p>
            {[names?.find((r) => r.code === details.region)?.name ?? details.region,
              places?.countries.find((c) => c.code === details.country)?.name ?? details.country]
              .filter(Boolean).join(", ")}
          </p>
          {details.tax_number && <p>Tax number: {details.tax_number}</p>}
        </div>
        <button className={secondaryButton} onClick={() => setDraft(details)}>
          Change
        </button>
      </section>
    );
  }
  if (!places) return null;

  const values = draft ?? EMPTY;
  const set = (change: Partial<BillingDetails>) => setDraft({ ...values, ...change });
  return (
    <form
      className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        if (await onSave(values)) setDraft(null);
      }}
    >
      <div>
        <h2 className="text-lg font-semibold text-white">Billing details</h2>
        <p className="text-sm text-zinc-400">For your invoices, and to work out the tax. Needed before you choose a plan.</p>
      </div>
      <div className="grid sm:grid-cols-2 gap-4">
        <label className="block text-sm text-zinc-300 space-y-1.5">
          <span>Name or company</span>
          <input required maxLength={200} autoComplete="organization" className={inputClass} value={values.name}
            onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="block text-sm text-zinc-300 space-y-1.5">
          <span>{values.country === "IN" ? "GSTIN (optional)" : "Tax number, such as a VAT number (optional)"}</span>
          <input maxLength={40} className={inputClass} value={values.tax_number}
            onChange={(e) => set({ tax_number: e.target.value })} />
        </label>
        <PlaceFields places={places} country={values.country} region={values.region} onChange={set} />
        <label className="block text-sm text-zinc-300 space-y-1.5 sm:col-span-2">
          <span>Address</span>
          <textarea required rows={3} maxLength={500} autoComplete="street-address" className={inputClass}
            value={values.address} onChange={(e) => set({ address: e.target.value })} />
        </label>
      </div>
      <div className="flex gap-3">
        <button type="submit" disabled={busy} className={primaryButton}>
          Save details
        </button>
        {details && (
          <button type="button" className={secondaryButton} onClick={() => setDraft(null)}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
