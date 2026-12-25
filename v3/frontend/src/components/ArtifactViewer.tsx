"use client";

import { Download, FileText, Archive, ImageIcon, Code, Eye } from "lucide-react";

interface Artifact {
  name: string;
  type: string;
  size: string;
  url: string;
}

interface ArtifactViewerProps {
  artifacts: Artifact[];
  projectId: string;
}

const typeIcons: Record<string, React.ElementType> = {
  zip: Archive,
  tar: Archive,
  pdf: FileText,
  png: ImageIcon,
  jpg: ImageIcon,
  svg: ImageIcon,
  ts: Code,
  tsx: Code,
  js: Code,
};

function getIcon(type: string) {
  const Icon = typeIcons[type] || FileText;
  return Icon;
}

export default function ArtifactViewer({ artifacts, projectId }: ArtifactViewerProps) {
  if (artifacts.length === 0) {
    return (
      <div className="text-center py-8 text-zinc-500">
        <FileText className="w-8 h-8 mx-auto mb-2 opacity-50" />
        <p>No artifacts available.</p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {artifacts.map((a, i) => {
        const Icon = getIcon(a.type);
        return (
          <div
            key={i}
            className="flex items-center justify-between p-3 rounded-lg border border-zinc-800 bg-zinc-900/50 hover:bg-zinc-800/50 transition-colors"
          >
            <div className="flex items-center gap-3">
              <Icon className="w-5 h-5 text-zinc-500" />
              <div>
                <p className="text-sm text-white font-medium">{a.name}</p>
                <p className="text-xs text-zinc-500">
                  {a.type.toUpperCase()} &middot; {a.size}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <a
                href={a.url}
                target="_blank"
                rel="noopener noreferrer"
                className="p-2 rounded-lg hover:bg-zinc-700 text-zinc-400 hover:text-white transition-colors"
                title="Preview"
              >
                <Eye className="w-4 h-4" />
              </a>
              <a
                href={`/projects/${projectId}/download`}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-500/10 text-sky-400 hover:bg-sky-500/20 transition-colors text-sm"
              >
                <Download className="w-4 h-4" />
                Download
              </a>
            </div>
          </div>
        );
      })}
    </div>
  );
}
