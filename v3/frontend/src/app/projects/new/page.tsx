"use client";

import { useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import PromptInput from "@/components/PromptInput";
import CostEstimate from "@/components/CostEstimate";
import Link from "next/link";
import { ArrowLeft, Loader2 } from "lucide-react";
import { createProject } from "@/lib/api";

const TEMPLATES = [
  { id: "blank", label: "Blank Project", description: "Start from scratch" },
  { id: "saas", label: "SaaS Dashboard", description: "Analytics, auth, billing" },
  { id: "ecommerce", label: "E-Commerce", description: "Store, cart, checkout" },
  { id: "api", label: "REST API", description: "Backend-only project" },
  { id: "social", label: "Social Platform", description: "Posts, comments, feed" },
];

const MODULES = [
  { id: "frontend", label: "Frontend (React)" },
  { id: "backend", label: "Backend (FastAPI)" },
  { id: "database", label: "Database Schema" },
  { id: "auth", label: "Authentication" },
  { id: "qa", label: "QA & Testing" },
  { id: "security", label: "Security Scan" },
  { id: "deploy", label: "Deployment Config" },
];

export default function NewProjectPage() {
  const { loading } = useAuth();
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [template, setTemplate] = useState("blank");
  const [selectedModules, setSelectedModules] = useState<string[]>([
    "frontend",
    "backend",
    "database",
    "qa",
  ]);
  const [analyzing, setAnalyzing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  const estimatedCost =
    10 +
    selectedModules.length * 5 +
    (template !== "blank" ? 5 : 0);

  const toggleModule = (id: string) => {
    setSelectedModules((prev) =>
      prev.includes(id) ? prev.filter((m) => m !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !prompt.trim()) return;

    setError("");
    setCreating(true);

    try {
      const data = await createProject(name, prompt);
      window.location.href = `/projects/${data.id || data.project_id}`;
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || "Failed to create project");
    } finally {
      setCreating(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-zinc-500">Loading...</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <Link
          href="/projects"
          className="inline-flex items-center gap-2 text-sm text-zinc-400 hover:text-white mb-6 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Projects
        </Link>

        <div className="mb-8">
          <h1 className="text-2xl font-bold text-white">Create New Project</h1>
          <p className="text-zinc-400 mt-1">
            Describe what you want to build and select modules
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-8">
          {error && (
            <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
              {error}
            </div>
          )}

          {/* Project name */}
          <div>
            <label className="block text-sm font-medium text-zinc-300 mb-1.5">
              Project Name
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="my-awesome-app"
              required
              className="w-full px-4 py-3 rounded-xl bg-zinc-900 border border-zinc-800 text-white placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all"
            />
          </div>

          {/* Prompt */}
          <PromptInput value={prompt} onChange={setPrompt} />

          {/* Template selector */}
          <div>
            <label className="block text-sm font-medium text-zinc-300 mb-3">
              Template
            </label>
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {TEMPLATES.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTemplate(t.id)}
                  className={`p-3 rounded-xl border text-left transition-all ${
                    template === t.id
                      ? "border-sky-500 bg-sky-500/10"
                      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
                  }`}
                >
                  <p className="text-sm font-medium text-white">{t.label}</p>
                  <p className="text-xs text-zinc-500 mt-0.5">{t.description}</p>
                </button>
              ))}
            </div>
          </div>

          {/* Module selector */}
          <div>
            <label className="block text-sm font-medium text-zinc-300 mb-3">
              Modules
            </label>
            <div className="grid sm:grid-cols-2 gap-2">
              {MODULES.map((m) => (
                <label
                  key={m.id}
                  className={`flex items-center gap-3 p-3 rounded-lg border cursor-pointer transition-all ${
                    selectedModules.includes(m.id)
                      ? "border-sky-500/50 bg-sky-500/5"
                      : "border-zinc-800 hover:border-zinc-700"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedModules.includes(m.id)}
                    onChange={() => toggleModule(m.id)}
                    className="w-4 h-4 rounded border-zinc-700 bg-zinc-900 text-sky-500 focus:ring-sky-500"
                  />
                  <span className="text-sm text-zinc-300">{m.label}</span>
                </label>
              ))}
            </div>
          </div>

          {/* Cost estimate */}
          <CostEstimate
            estimatedCost={estimatedCost}
            confidence="medium"
            breakdown={[
              { label: "Base cost", cost: 10 },
              { label: `Modules (${selectedModules.length})`, cost: selectedModules.length * 5 },
              { label: "Template", cost: template !== "blank" ? 5 : 0 },
            ]}
          />

          {/* Submit */}
          <div className="flex items-center gap-3 pt-4">
            <button
              type="submit"
              disabled={creating || !name.trim() || !prompt.trim()}
              className="flex items-center gap-2 px-8 py-3 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {creating ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Building...
                </>
              ) : (
                "Build Project"
              )}
            </button>
            <Link
              href="/projects"
              className="px-6 py-3 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 transition-colors text-sm"
            >
              Cancel
            </Link>
          </div>
        </form>
      </main>
    </div>
  );
}
