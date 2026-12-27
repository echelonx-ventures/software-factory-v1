import type { Subscription } from "@/lib/api";
import { formatPrice } from "@/lib/format";
import { primaryButton, secondaryButton } from "@/components/ui";

interface Props {
  pending: Subscription;
  planName: string;
  busy: boolean;
  onCancel: () => void;
}

/** Tells the customer how to finish paying; the page notices when it has arrived. */
export default function PaymentPanel({ pending, planName, busy, onCancel }: Props) {
  const price = formatPrice(pending.amount, pending.currency);
  return (
    <section aria-label="Payment" className="p-6 rounded-xl border border-sky-500/30 bg-sky-500/5 space-y-4">
      <h2 className="text-lg font-semibold text-white">
        Pay for {planName}: {price} per month
      </h2>
      {pending.instructions !== null ? (
        <>
          <p className="text-sm text-zinc-300 whitespace-pre-wrap break-words">{pending.instructions}</p>
          <p className="text-sm text-zinc-300">
            Quote this reference: <span className="font-mono text-white">{pending.reference}</span>
          </p>
          <p className="text-sm text-zinc-400">Your plan starts as soon as we have confirmed your payment.</p>
        </>
      ) : (
        <p role="status" className="text-sm text-zinc-400">
          Finish the payment at {pending.provider}, then return to this page. It updates by itself.
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        {pending.checkout_url && (
          <a href={pending.checkout_url} target="_blank" rel="noopener noreferrer" className={primaryButton}>
            Open payment page
          </a>
        )}
        <button onClick={onCancel} disabled={busy} className={secondaryButton}>
          Don&apos;t buy
        </button>
      </div>
    </section>
  );
}
