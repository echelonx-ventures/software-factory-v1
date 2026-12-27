"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FormError, inputClass } from "@/components/AuthCard";
import PlaceFields, { usePlaces } from "@/components/PlaceFields";
import { dangerButton, primaryButton, secondaryButton } from "@/components/ui";
import {
  errorMessage,
  getSettings,
  invoicesCsvUrl,
  listInvoices,
  listTaxRules,
  saveTaxRules,
  type FieldValues,
  type Invoice,
  type TaxRule,
} from "@/lib/api";
import { formatDay, formatPrice } from "@/lib/format";

const NEW_RULE: TaxRule = { country: "", region: "", taxes: [{ name: "", percent: "" }], reverse_charge: false, note: "" };

/** A starting point for a business in the given Indian state; everything can be changed. */
const indianRules = (state: string): TaxRule[] => [
  { ...NEW_RULE, country: "IN", region: state, taxes: [{ name: "CGST", percent: "9" }, { name: "SGST", percent: "9" }] },
  { ...NEW_RULE, country: "IN", taxes: [{ name: "IGST", percent: "18" }] },
  { ...NEW_RULE, taxes: [] },
];

function Rules({ settings }: { settings: FieldValues }) {
  const places = usePlaces();
  const [rules, setRules] = useState<TaxRule[] | null>(null);
  const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState("");

  useEffect(() => {
    listTaxRules().then(setRules).catch((err) => setError(errorMessage(err)));
  }, []);

  if (!rules || !places) return error ? <FormError>{error}</FormError> : <p className="text-zinc-500">Loading...</p>;

  const change = (next: TaxRule[]) => {
    setStatus("idle");
    setRules(next);
  };
  const update = (index: number, values: Partial<TaxRule>) =>
    change(rules.map((rule, i) => (i === index ? { ...rule, ...values } : rule)));
  const updateTax = (index: number, k: number, values: Partial<TaxRule["taxes"][number]>) =>
    update(index, { taxes: rules[index].taxes.map((t, i) => (i === k ? { ...t, ...values } : t)) });
  const gstin = settings.business_country === "IN" ? String(settings.tax_number ?? "") : "";

  return (
    <form
      className="space-y-6"
      onSubmit={async (e) => {
        e.preventDefault();
        setStatus("saving");
        setError("");
        try {
          setRules(await saveTaxRules(rules));
          setStatus("saved");
        } catch (err) {
          setError(errorMessage(err));
          setStatus("idle");
        }
      }}
    >
      {rules.length === 0 && <p className="text-zinc-500">There are no rates yet, so nobody is charged tax.</p>}
      {rules.map((rule, i) => (
        <fieldset key={i} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <legend className="px-2 text-white font-medium">Customers in</legend>
          <div className="grid sm:grid-cols-2 gap-4">
            <PlaceFields allowAny places={places} country={rule.country} region={rule.region}
              onChange={(place) => update(i, place)} />
          </div>
          {rule.taxes.length === 0 && <p className="text-sm text-zinc-400">Pay no tax.</p>}
          {rule.taxes.map((t, k) => (
            <div key={k} className="flex flex-wrap items-end gap-4">
              <label className="flex-1 min-w-40 text-sm text-zinc-300 space-y-1.5">
                <span>Tax</span>
                <input required maxLength={40} placeholder="VAT" className={inputClass} value={t.name}
                  onChange={(e) => updateTax(i, k, { name: e.target.value })} />
              </label>
              <label className="w-32 text-sm text-zinc-300 space-y-1.5">
                <span>Percent</span>
                <input required type="number" min={0} max={100} step="any" className={inputClass} value={t.percent}
                  onChange={(e) => updateTax(i, k, { percent: e.target.value })} />
              </label>
              <button type="button" className={`${dangerButton} mb-2`}
                onClick={() => update(i, { taxes: rule.taxes.filter((_, n) => n !== k) })}>
                Remove tax
              </button>
            </div>
          ))}
          <label className="flex items-start gap-3 text-sm text-zinc-300">
            <input type="checkbox" className="mt-1 accent-sky-500" checked={rule.reverse_charge}
              onChange={(e) => update(i, { reverse_charge: e.target.checked })} />
            <span>
              Customers with a tax number pay no tax here (reverse charge)
              <span className="block text-xs text-zinc-500">
                Tax numbers are not looked up in official registers, except that the form of a GSTIN is checked.
              </span>
            </span>
          </label>
          <label className="block text-sm text-zinc-300 space-y-1.5">
            <span>Text on these invoices (optional)</span>
            <input maxLength={500} className={inputClass} value={rule.note}
              onChange={(e) => update(i, { note: e.target.value })} />
          </label>
          <div className="flex gap-3">
            <button type="button" className={secondaryButton}
              onClick={() => update(i, { taxes: [...rule.taxes, { name: "", percent: "" }] })}>
              Add tax
            </button>
            <button type="button" className={`${dangerButton} ml-auto`} onClick={() => change(rules.filter((_, n) => n !== i))}>
              Remove place
            </button>
          </div>
        </fieldset>
      ))}
      {error && <FormError>{error}</FormError>}
      <div className="flex flex-wrap items-center gap-4">
        <button type="submit" disabled={status === "saving"} className={primaryButton}>
          {status === "saving" ? "Saving..." : "Save rates"}
        </button>
        <button type="button" className={secondaryButton} onClick={() => change([...rules, NEW_RULE])}>
          Add place
        </button>
        {gstin && rules.length === 0 && (
          <button type="button" className={secondaryButton} onClick={() => change(indianRules(gstin.slice(0, 2)))}>
            Fill in 18% GST
          </button>
        )}
        {status === "saved" && <p role="status" className="text-sm text-green-400">Saved.</p>}
      </div>
    </form>
  );
}

/** First and last day of the month that was `back` months ago. */
function month(back: number): [string, string] {
  const now = new Date();
  const day = (d: Date) => d.toISOString().slice(0, 10);
  return [
    day(new Date(Date.UTC(now.getFullYear(), now.getMonth() - back, 1))),
    day(new Date(Date.UTC(now.getFullYear(), now.getMonth() - back + 1, 0))),
  ];
}

function Invoices() {
  const [[first, last], setPeriod] = useState(() => month(0));
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!first || !last) return;
    let current = true;
    listInvoices(first, last)
      .then((found) => {
        if (!current) return;
        setInvoices(found);
        setError("");
      })
      .catch((err) => current && setError(errorMessage(err)));
    return () => {
      current = false;
    };
  }, [first, last]);

  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold text-white">Invoices</h2>
      <div className="flex flex-wrap items-end gap-4">
        <label className="text-sm text-zinc-300 space-y-1.5">
          <span>From</span>
          <input type="date" className={inputClass} value={first} onChange={(e) => setPeriod([e.target.value, last])} />
        </label>
        <label className="text-sm text-zinc-300 space-y-1.5">
          <span>To</span>
          <input type="date" className={inputClass} value={last} onChange={(e) => setPeriod([first, e.target.value])} />
        </label>
        <button type="button" className={`${secondaryButton} mb-2`} onClick={() => setPeriod(month(1))}>
          Last month
        </button>
        {invoices.length > 0 && (
          <a href={invoicesCsvUrl(first, last)} className={`${primaryButton} mb-2`}>
            Download as spreadsheet (CSV)
          </a>
        )}
      </div>
      {error && <FormError>{error}</FormError>}
      {invoices.length === 0 && <p className="text-zinc-500">No invoices in this period.</p>}
      <ul className="divide-y divide-zinc-800 text-sm text-zinc-300">
        {invoices.map((invoice) => (
          <li key={invoice.id} className="py-3 flex flex-wrap gap-x-6 gap-y-1">
            <Link href={`/invoices/${invoice.id}`} className="w-40 text-sky-400 hover:text-sky-300">
              {invoice.number}
            </Link>
            <span className="w-28">{formatDay(invoice.issued_on)}</span>
            <span className="mr-auto break-words min-w-0">{invoice.buyer?.name}</span>
            <span className="text-white">{formatPrice(Number(invoice.total), invoice.currency)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function AdminTaxPage() {
  const [settings, setSettings] = useState<FieldValues | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getSettings().then(setSettings).catch((err) => setError(errorMessage(err)));
  }, []);

  if (!settings) return error ? <FormError>{error}</FormError> : <p className="text-zinc-500">Loading...</p>;
  return (
    <div className="space-y-10">
      <section className="space-y-6">
        <p className="text-sm text-zinc-400">
          {settings.tax_enabled ? "Tax is charged on new subscriptions." : "Tax is turned off."} Turn it on or off, and
          enter your tax number, under{" "}
          <Link href="/admin/settings" className="text-sky-400 hover:text-sky-300">Settings</Link>. The entry that fits a
          customer&apos;s place best applies; places without one pay no tax. Customers keep the tax they subscribed
          with, so after a change of rates they have to subscribe again. Ask an accountant which rates apply to you.
        </p>
        <Rules settings={settings} />
      </section>
      <Invoices />
    </div>
  );
}
