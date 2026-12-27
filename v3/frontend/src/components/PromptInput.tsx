"use client";

import { Lightbulb, Sparkles } from "lucide-react";
import { useState } from "react";

const EXAMPLE_PROMPTS = [
  "A task board for a small team: tasks with an assignee, due date and priority, moved between To do, Doing and Done",
  "An appointment book for a salon: customers, services with prices, and a daily schedule that prevents double bookings",
  "An inventory tracker for a shop: products, stock received and sold, and a list of items running low",
  "An expense tracker: expenses by category and month, with totals and a monthly budget per category",
];

interface PromptInputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
}

export default function PromptInput({
  value,
  onChange,
  placeholder = "Describe what you want to build...",
  label = "Project Prompt",
}: PromptInputProps) {
  const [showExamples, setShowExamples] = useState(false);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <label htmlFor="prompt" className="text-sm font-medium text-zinc-300">{label}</label>
        <button
          type="button"
          onClick={() => setShowExamples(!showExamples)}
          className="flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 transition-colors"
        >
          <Sparkles className="w-3 h-3" />
          {showExamples ? "Hide examples" : "Show examples"}
        </button>
      </div>

      <textarea
        id="prompt"
        required
        maxLength={8000}
        rows={5}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full p-4 rounded-xl bg-zinc-900 border border-zinc-800 text-white placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all resize-none"
      />

      {showExamples && (
        <div className="space-y-2">
          {EXAMPLE_PROMPTS.map((example, i) => (
            <button
              key={i}
              type="button"
              onClick={() => onChange(example)}
              className="w-full text-left p-3 rounded-lg border border-zinc-800 bg-zinc-900/50 hover:bg-zinc-800/50 hover:border-zinc-700 transition-all group"
            >
              <div className="flex items-start gap-2">
                <Lightbulb className="w-4 h-4 text-yellow-500 mt-0.5 shrink-0" />
                <p className="text-sm text-zinc-400 group-hover:text-zinc-300 transition-colors">
                  {example}
                </p>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
