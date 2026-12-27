"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { FormError } from "@/components/AuthCard";
import Navbar from "@/components/Navbar";
import { primaryButton } from "@/components/ui";
import { errorMessage, getInvoice, type Invoice } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDay } from "@/lib/format";

/** Always with the currency's decimals, unlike prices on the website. */
function money(amount: string, currency: string) {
  return new Intl.NumberFormat("en", { style: "currency", currency, currencyDisplay: "code" }).format(Number(amount));
}

export default function InvoicePage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [error, setError] = useState("");
  const isAdmin = user?.is_platform_admin;

  useEffect(() => {
    if (isAdmin === undefined) return;
    getInvoice(id, isAdmin).then(setInvoice).catch((err) => setError(errorMessage(err)));
  }, [id, isAdmin]);

  const print = (number: string) => {
    // Browsers suggest the title as the name of the PDF
    const title = document.title;
    document.title = `Invoice ${number.replaceAll("/", "-")}`;
    window.print();
    document.title = title;
  };

  return (
    <div className="min-h-screen print:bg-white">
      <Navbar />
      <main className="max-w-3xl mx-auto px-4 sm:px-6 py-8 space-y-4 print:p-0">
        {error && <FormError>{error}</FormError>}
        {invoice && (
          <>
            <button className={`${primaryButton} print:hidden`} onClick={() => print(invoice.number)}>
              Print or save as PDF
            </button>
            <article className="bg-white text-zinc-900 rounded-xl p-6 sm:p-10 text-sm space-y-8 break-words print:rounded-none print:p-0">
              <header className="flex flex-wrap justify-between gap-6">
                <div>
                  <h1 className="text-2xl font-bold">{invoice.taxes.length > 0 ? "Tax invoice" : "Invoice"}</h1>
                  <p>Number: {invoice.number}</p>
                  <p>Date: {formatDay(invoice.issued_on)}</p>
                  <p>Paid on: {formatDay(invoice.paid_on)}</p>
                </div>
                <div className="max-w-xs">
                  <p className="font-semibold">{invoice.seller.name}</p>
                  <p className="whitespace-pre-line">{invoice.seller.address}</p>
                  <p>{invoice.seller.country}</p>
                  {invoice.seller.tax_number && <p>Tax number: {invoice.seller.tax_number}</p>}
                  {invoice.seller.email && <p>{invoice.seller.email}</p>}
                </div>
              </header>
              {invoice.buyer && (
                <section>
                  <h2 className="font-semibold">Billed to</h2>
                  <p>{invoice.buyer.name}</p>
                  <p className="whitespace-pre-line">{invoice.buyer.address}</p>
                  <p>{[invoice.buyer.region, invoice.buyer.country].filter(Boolean).join(", ")}</p>
                  {invoice.buyer.tax_number && <p>Tax number: {invoice.buyer.tax_number}</p>}
                  <p>
                    Place of supply: {invoice.buyer.region || invoice.buyer.country}
                    {invoice.buyer.region_code !== invoice.buyer.region && ` (${invoice.buyer.region_code})`}
                  </p>
                </section>
              )}
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b border-zinc-400">
                    <th className="py-2 pr-4">Description</th>
                    {invoice.service_code && <th className="py-2 pr-4">Service code</th>}
                    <th className="py-2 text-right">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  <tr className="border-b border-zinc-200">
                    <td className="py-2 pr-4">{invoice.description}</td>
                    {invoice.service_code && <td className="py-2 pr-4">{invoice.service_code}</td>}
                    <td className="py-2 text-right whitespace-nowrap">{money(invoice.net, invoice.currency)}</td>
                  </tr>
                </tbody>
              </table>
              <dl className="ml-auto max-w-xs space-y-1">
                <div className="flex justify-between gap-6">
                  <dt>Before tax</dt>
                  <dd>{money(invoice.net, invoice.currency)}</dd>
                </div>
                {invoice.taxes.map((t) => (
                  <div key={t.name} className="flex justify-between gap-6">
                    <dt>
                      {t.name} {t.percent}%
                    </dt>
                    <dd>{money(t.amount, invoice.currency)}</dd>
                  </div>
                ))}
                <div className="flex justify-between gap-6 border-t border-zinc-400 pt-1 font-semibold">
                  <dt>Total, paid</dt>
                  <dd>{money(invoice.total, invoice.currency)}</dd>
                </div>
              </dl>
              <footer className="space-y-2 text-zinc-600 whitespace-pre-line">
                <p>Tax payable on reverse charge: {invoice.reverse_charge ? "Yes" : "No"}</p>
                {invoice.note && <p>{invoice.note}</p>}
                {invoice.footer && <p>{invoice.footer}</p>}
              </footer>
            </article>
          </>
        )}
      </main>
    </div>
  );
}
