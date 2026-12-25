"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import ArtifactViewer from "@/components/ArtifactViewer";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { getProject } from "@/lib/api";

export default function ArtifactsPage() {
  const params = useParams();
  const id = params.id as string;
  const { loading: authLoading } = useAuth();
  const [project, setProject] = useState<any>(null);
  const [artifacts, setArtifacts] = useState<any[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const data = await getProject(id);
        setProject(data);
        setArtifacts(data.artifacts || []);
      } catch (err: any) {
        setError(err.message || "Failed to load artifacts");
      }
    }
    if (!authLoading) load();
  }, [id, authLoading]);

  if (authLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-zinc-500">Loading...</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        <div className="flex items-center gap-4">
          <Link
            href={`/projects/${id}`}
            className="flex items-center gap-2 text-sm text-zinc-400 hover:text-white transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
            Back
          </Link>
          <div className="h-4 w-px bg-zinc-800" />
          <h1 className="text-xl font-bold text-white">
            {project?.name || "Project"} Artifacts
          </h1>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50">
          <ArtifactViewer artifacts={artifacts} projectId={id} />
        </div>
      </main>
    </div>
  );
}
