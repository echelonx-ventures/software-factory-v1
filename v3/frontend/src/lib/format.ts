/** One locale for everyone, so the server and the browser render the same text. */
export function formatPrice(amount: number, currency: string) {
  return new Intl.NumberFormat("en", {
    style: "currency",
    currency,
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
  }).format(amount);
}

export function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString("en", { dateStyle: "medium" });
}

/** For a calendar day such as "2027-04-01", which is the same in every time zone. */
export function formatDay(day: string) {
  return new Date(day).toLocaleDateString("en", { dateStyle: "medium", timeZone: "UTC" });
}

/** What to write next to a price. */
export function taxNote(tax: "included" | "added" | null) {
  return tax === null ? "" : tax === "included" ? "including tax" : "plus tax";
}
