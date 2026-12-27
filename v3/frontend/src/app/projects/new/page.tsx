"use client";

import { useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import PromptInput from "@/components/PromptInput";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Loader2 } from "lucide-react";
import { buildProject, createProject, errorMessage } from "@/lib/api";

export default function NewProjectPage() {
  const { loading } = useAuth();
  const router = useRouter();
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setCreating(true);
    let id: string;
    try {
      id = (await createProject(name.trim(), prompt.trim())).id;
    } catch (err) {
      setError(errorMessage(err));
      setCreating(false);
      return;
    }
    try {
      await buildProject(id);
    } catch (err) {
      // The project is saved; its page explains and offers the build again
      router.push(`/projects/${id}?error=${encodeURIComponent(errorMessage(err))}`);
      return;
    }
    router.push(`/projects/${id}`);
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
            Describe what the app should store and what people should be able to do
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
            <label htmlFor="name" className="block text-sm font-medium text-zinc-300 mb-1.5">
              Project Name
            </label>
            <input
              id="name"
              maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="my-awesome-app"
              required
              className="w-full px-4 py-3 rounded-xl bg-zinc-900 border border-zinc-800 text-white placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all"
            />
          </div>

          {/* Prompt */}
          <PromptInput value={prompt} onChange={setPrompt} />

          <p className="text-sm text-zinc-500">
            You get a complete web app to download and run: a Python (FastAPI) backend with a
            SQLite database, a web page to use it, and Docker files. Builds usually take several
            minutes.
          </p>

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
                  Starting build...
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
