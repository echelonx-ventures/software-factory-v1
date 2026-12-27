import { FileText } from "lucide-react";
import type { Artifact } from "@/lib/api";

function size(bytes: number) {
  return bytes < 1024 ? `${bytes} B` : `${(bytes / 1024).toFixed(1)} KB`;
}

export default function ArtifactViewer({ artifacts }: { artifacts: Artifact[] }) {
  return (
    <ul className="divide-y divide-zinc-800">
      {artifacts.map((file) => (
        <li key={file.id} className="flex items-center gap-3 py-2 text-sm">
          <FileText className="w-4 h-4 shrink-0 text-zinc-500" />
          <span className="font-mono text-zinc-300 break-all">{file.path}</span>
          <span className="ml-auto text-xs text-zinc-500 whitespace-nowrap">{size(file.size)}</span>
        </li>
      ))}
    </ul>
  );
}
