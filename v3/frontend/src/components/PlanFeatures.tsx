import { CheckCircle } from "lucide-react";
import type { PublicPlan } from "@/lib/site";

export default function PlanFeatures({ plan }: { plan: PublicPlan }) {
  const features = [plan.builds === null ? "Unlimited builds" : `${plan.builds} builds per month`, ...plan.features];
  return (
    <ul className="space-y-3">
      {features.map((feature) => (
        <li key={feature} className="flex items-center gap-2 text-sm text-zinc-400">
          <CheckCircle className="w-4 h-4 text-green-400 shrink-0" />
          {feature}
        </li>
      ))}
    </ul>
  );
}
