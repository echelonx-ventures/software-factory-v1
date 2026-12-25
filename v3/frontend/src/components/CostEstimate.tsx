"use client";

import { DollarSign, AlertTriangle } from "lucide-react";

interface CostEstimateProps {
  estimatedCost: number;
  breakdown?: {
    label: string;
    cost: number;
  }[];
  confidence?: "low" | "medium" | "high";
}

const confidenceConfig = {
  low: { color: "text-red-400", label: "Estimate may vary" },
  medium: { color: "text-yellow-400", label: "Approximate" },
  high: { color: "text-green-400", label: "High confidence" },
};

export default function CostEstimate({
  estimatedCost,
  breakdown,
  confidence = "medium",
}: CostEstimateProps) {
  const conf = confidenceConfig[confidence];

  return (
    <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-zinc-300">Estimated Cost</h3>
        <span className={`flex items-center gap-1 text-xs ${conf.color}`}>
          <AlertTriangle className="w-3 h-3" />
          {conf.label}
        </span>
      </div>

      <div className="text-3xl font-bold text-white">
        ${estimatedCost.toFixed(2)}
      </div>

      {breakdown && breakdown.length > 0 && (
        <div className="space-y-1.5 pt-2 border-t border-zinc-800">
          {breakdown.map((item, i) => (
            <div key={i} className="flex items-center justify-between text-sm">
              <span className="text-zinc-500">{item.label}</span>
              <span className="text-zinc-300 flex items-center gap-1">
                <DollarSign className="w-3 h-3" />
                {item.cost.toFixed(2)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
