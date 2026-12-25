"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import BuildStatus from "@/components/BuildStatus";
import ArtifactViewer from "@/components/ArtifactViewer";
import QAReport from "@/components/QAReport";
import CostEstimate from "@/components/CostEstimate";
import Link from "next/link";
import {
  ArrowLeft,
  Rocket,
  Download,
  Trash2,
  RefreshCw,
  Clock,
  DollarSign,
  FolderOpen,
} from "lucide-react";
import { getProject, buildProject, downloadProject } from "@/lib/api";

interface ModuleStatus {
  module: string;
  status: string;
  duration?: string;
}

interface Artifact {
  name: string;
  type: string;
  size: string;
  url: string;
}

interface QAIssue {
  id: string;
  severity: "critical" | "warning" | "info";
  title: string;
  description: string;
  file?: string;
}

export default function ProjectDetailPage() {
  const params = useParams();
  const router = useRouter();
  const id = params.id as string;
  const { loading: authLoading } = useAuth();

  const [project, setProject] = useState<any>(null);
  const [modules, setModules] = useState<ModuleStatus[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [qaIssues, setQaIssues] = useState<QAIssue[]>([]);
  const [qaScore, setQaScore] = useState(0);
  const [progress, setProgress] = useState(0);
  const [building, setBuilding] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const data = await getProject(id);
        setProject(data);
        setModules(
          (data.modules || []).map((m: any) => ({
            module: m.name || m.module,
            status: m.status || "pending",
            duration: m.duration,
          }))
        );
        setArtifacts(data.artifacts || []);
        setProgress(data.progress || 0);
        setQaScore(data.qa_score || 0);
        setQaIssues(data.qa_issues || []);
      } catch (err: any) {
        setError(err.message || "Failed to load project");
      }
    }
    if (!authLoading) load();
  }, [id, authLoading]);

  const handleBuild = async () => {
    setBuilding(true);
    setError("");
    try {
      await buildProject(id);
      // Reload project data
      const data = await getProject(id);
      setProject(data);
      setProgress(data.progress || 0);
    } catch (err: any) {
      setError(err.message || "Build failed");
    } finally {
      setBuilding(false);
    }
  };

  const handleDownload = async () => {
    try {
      const url = await downloadProject(id);
      window.open(url, "_blank");
    } catch (err: any) {
      setError(err.message || "Download failed");
    }
  };

  if (authLoading || !project) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-zinc-500">Loading...</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        {/* Breadcrumb */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Link
              href="/projects"
              className="flex items-center gap-2 text-sm text-zinc-400 hover:text-white transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              Projects
            </Link>
            <div className="h-4 w-px bg-zinc-800" />
            <h1 className="text-xl font-bold text-white">{project.name}</h1>
          </div>

          {/* Actions */}
          <div className="flex items-center gap-2">
            <button
              onClick={handleBuild}
              disabled={building}
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-gradient-to-r from-sky-500 to-blue-600 text-white font-medium hover:from-sky-400 hover:to-blue-500 transition-all disabled:opacity-50 text-sm"
            >
              {building ? (
                <RefreshCw className="w-4 h-4 animate-spin" />
              ) : (
                <Rocket className="w-4 h-4" />
              )}
              {building ? "Building..." : "Rebuild"}
            </button>
            <button
              onClick={handleDownload}
              className="flex items-center gap-2 px-4 py-2 rounded-lg border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors text-sm"
            >
              <Download className="w-4 h-4" />
              Download
            </button>
            <button
              className="flex items-center gap-2 px-4 py-2 rounded-lg border border-red-800/50 text-red-400 hover:bg-red-500/10 transition-colors text-sm"
              onClick={async () => {
                if (confirm("Are you sure you want to delete this project?")) {
                  // DELETE API call would go here
                  router.push("/projects");
                }
              }}
            >
              <Trash2 className="w-4 h-4" />
              Delete
            </button>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        {/* Project info */}
        <div className="grid sm:grid-cols-4 gap-4">
          <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50">
            <div className="flex items-center gap-2 text-zinc-500 text-sm mb-1">
              <Clock className="w-4 h-4" />
              Status
            </div>
            <p className="text-white font-medium capitalize">{project.status}</p>
          </div>
          <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50">
            <div className="flex items-center gap-2 text-zinc-500 text-sm mb-1">
              <Clock className="w-4 h-4" />
              Created
            </div>
            <p className="text-white font-medium">{project.created_at}</p>
          </div>
          <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50">
            <div className="flex items-center gap-2 text-zinc-500 text-sm mb-1">
              <FolderOpen className="w-4 h-4" />
              Modules
            </div>
            <p className="text-white font-medium">{modules.length}</p>
          </div>
          <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50">
            <div className="flex items-center gap-2 text-zinc-500 text-sm mb-1">
              <DollarSign className="w-4 h-4" />
              Cost
            </div>
            <p className="text-white font-medium">
              ${project.cost?.toFixed(2) || "0.00"}
            </p>
          </div>
        </div>

        {/* Build progress */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <h2 className="text-lg font-semibold text-white">Build Progress</h2>
          <BuildStatus modules={modules} overallProgress={progress} />
        </div>

        {/* QA Report */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <h2 className="text-lg font-semibold text-white">QA Report</h2>
          <QAReport score={qaScore} issues={qaIssues} />
        </div>

        {/* Artifacts */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <h2 className="text-lg font-semibold text-white">Artifacts</h2>
          <ArtifactViewer artifacts={artifacts} projectId={id} />
        </div>

        {/* Cost breakdown */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <h2 className="text-lg font-semibold text-white">Cost Breakdown</h2>
          <CostEstimate
            estimatedCost={project.cost || 0}
            confidence="high"
            breakdown={
              project.cost_breakdown || [
                { label: "Frontend", cost: project.cost * 0.3 || 0 },
                { label: "Backend", cost: project.cost * 0.35 || 0 },
                { label: "Database", cost: project.cost * 0.1 || 0 },
                { label: "QA & Security", cost: project.cost * 0.15 || 0 },
                { label: "Deployment", cost: project.cost * 0.1 || 0 },
              ]
            }
          />
        </div>

        {/* Navigation to artifacts */}
        <div className="flex justify-center">
          <Link
            href={`/projects/${id}/artifacts`}
            className="flex items-center gap-2 px-6 py-3 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors"
          >
            <FolderOpen className="w-4 h-4" />
            View All Artifacts
          </Link>
        </div>
      </main>
    </div>
  );
}
