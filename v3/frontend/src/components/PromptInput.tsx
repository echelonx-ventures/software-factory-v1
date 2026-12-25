"use client";

import { Lightbulb, Sparkles } from "lucide-react";
import { useState } from "react";

const EXAMPLE_PROMPTS = [
  "Build a REST API for an e-commerce store with user auth, product catalog, and order management",
  "Create a SaaS dashboard with real-time analytics, team management, and subscription billing",
  "Develop a microservices architecture for a food delivery app with tracking and payments",
  "Design a full-stack social media platform with posts, comments, and real-time notifications",
];

interface PromptInputProps {
  value: string;
  onChange: (value: string) => void;
  onAnalyze?: () => void;
  placeholder?: string;
  label?: string;
}

export default function PromptInput({
  value,
  onChange,
  onAnalyze,
  placeholder = "Describe what you want to build...",
  label = "Project Prompt",
}: PromptInputProps) {
  const [showExamples, setShowExamples] = useState(false);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <label className="text-sm font-medium text-zinc-300">{label}</label>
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

      {onAnalyze && value.length > 10 && (
        <button
          type="button"
          onClick={onAnalyze}
          className="px-4 py-2 rounded-lg bg-zinc-800 text-sm text-zinc-300 hover:bg-zinc-700 hover:text-white transition-colors"
        >
          Analyze Prompt
        </button>
      )}
    </div>
  );
}
