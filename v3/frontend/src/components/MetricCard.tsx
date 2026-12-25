"use client";

import { LucideIcon } from "lucide-react";

interface MetricCardProps {
  title: string;
  value: string | number;
  icon: LucideIcon;
  trend?: { value: number; positive: boolean };
  subtitle?: string;
}

export default function MetricCard({
  title,
  value,
  icon: Icon,
  trend,
  subtitle,
}: MetricCardProps) {
  return (
    <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-sm text-zinc-500">{title}</p>
        <Icon className="w-5 h-5 text-zinc-600" />
      </div>
      <p className="text-2xl font-bold text-white">{value}</p>
      {(trend || subtitle) && (
        <div className="flex items-center gap-2">
          {trend && (
            <span
              className={`text-xs font-medium ${
                trend.positive ? "text-green-400" : "text-red-400"
              }`}
            >
              {trend.positive ? "+" : ""}
              {trend.value}%
            </span>
          )}
          {subtitle && <span className="text-xs text-zinc-600">{subtitle}</span>}
        </div>
      )}
    </div>
  );
}
