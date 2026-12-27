"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Download, Loader2, RefreshCw, Rocket, Trash2 } from "lucide-react";
import { useAuth } from "@/lib/auth";
import {
  buildProject,
  deleteProject,
  downloadUrl,
  errorMessage,
  getBuild,
  getProject,
  listArtifacts,
  type Artifact,
  type Build,
  type Project,
} from "@/lib/api";
import Navbar from "@/components/Navbar";
import BuildStatus from "@/components/BuildStatus";
import ArtifactViewer from "@/components/ArtifactViewer";
import QAReport from "@/components/QAReport";

const POLL_MS = 3000;

const HEADLINES: Record<Build["status"], string> = {
  draft: "This project has not been built yet.",
  queued: "Your build is waiting to start.",
  building: "Your app is being built. You can leave this page and come back.",
  done: "Your app is ready to download.",
  failed: "The build failed.",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
      <h2 className="text-lg font-semibold text-white">{title}</h2>
      {children}
    </section>
  );
}

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { loading: authLoading } = useAuth();
  const startError = useSearchParams().get("error");

  const [project, setProject] = useState<Project | null>(null);
  const [build, setBuild] = useState<Build | null>(null);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(startError || "");

  const active = build?.status === "queued" || build?.status === "building";

  const refresh = useCallback(
    () =>
      Promise.all([getBuild(id), listArtifacts(id)]).then(([latest, files]) => {
        setBuild(latest);
        setArtifacts(files);
      }),
    [id]
  );

  useEffect(() => {
    if (authLoading) return;
    getProject(id)
      .then((loaded) => {
        setProject(loaded);
        return refresh();
      })
      .catch((err) => setError(errorMessage(err)));
  }, [id, authLoading, refresh]);

  useEffect(() => {
    if (!active) return;
    // A failed poll is retried by the next one
    const timer = setInterval(() => refresh().catch(console.error), POLL_MS);
    return () => clearInterval(timer);
  }, [active, refresh]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleBuild = () =>
    run(async () => {
      await buildProject(id);
      await refresh();
    });

  const handleDelete = () => {
    if (!confirm("Delete this project? You will no longer be able to download it.")) return;
    run(async () => {
      await deleteProject(id);
      router.push("/projects");
    });
  };

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        <Link
          href="/projects"
          className="inline-flex items-center gap-2 text-sm text-zinc-400 hover:text-white transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          Projects
        </Link>

        {error && (
          <div role="alert" className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        {!project || !build ? (
          !error && <p className="text-zinc-500">Loading...</p>
        ) : (
          <>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="min-w-0">
                <h1 className="text-2xl font-bold text-white break-words">{project.name}</h1>
                <p aria-live="polite" className="text-zinc-400 text-sm mt-1">
                  {HEADLINES[build.status]}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {artifacts.length > 0 && (
                  <a
                    href={downloadUrl(id)}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg bg-gradient-to-r from-sky-500 to-blue-600 text-white font-medium hover:from-sky-400 hover:to-blue-500 transition-all text-sm"
                  >
                    <Download className="w-4 h-4" />
                    {build.status === "done" ? "Download" : "Download previous build"}
                  </a>
                )}
                <button
                  onClick={handleBuild}
                  disabled={busy || active}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors disabled:opacity-50 text-sm"
                >
                  {active ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : build.status === "draft" ? (
                    <Rocket className="w-4 h-4" />
                  ) : (
                    <RefreshCw className="w-4 h-4" />
                  )}
                  {active ? "Building..." : build.status === "draft" ? "Build" : "Build again"}
                </button>
                <button
                  onClick={handleDelete}
                  disabled={busy}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg border border-red-800/50 text-red-400 hover:bg-red-500/10 transition-colors disabled:opacity-50 text-sm"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete
                </button>
              </div>
            </div>

            {build.status === "failed" && build.error && (
              <div role="alert" className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
                {build.error} Failed builds don&apos;t count towards your monthly limit.
              </div>
            )}

            {build.modules.length > 0 && (
              <Section title="Build Progress">
                <BuildStatus modules={build.modules} progress={build.progress_percent} />
              </Section>
            )}

            {build.qa && !active && (
              <Section title="Code Checks">
                <QAReport report={build.qa} />
              </Section>
            )}

            {artifacts.length > 0 && (
              <Section title="Files">
                <ArtifactViewer artifacts={artifacts} />
              </Section>
            )}

            <Section title="Request">
              <p className="text-sm text-zinc-400 whitespace-pre-wrap break-words">{project.prompt}</p>
            </Section>
          </>
        )}
      </main>
    </div>
  );
}
