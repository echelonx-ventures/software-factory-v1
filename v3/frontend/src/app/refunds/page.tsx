import LegalPage, { legalMetadata } from "@/components/LegalPage";

export const generateMetadata = () => legalMetadata("refunds");

export default function RefundsPage() {
  return <LegalPage page="refunds" />;
}
