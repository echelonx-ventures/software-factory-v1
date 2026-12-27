"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FormError } from "@/components/AuthCard";
import { primaryButton } from "@/components/ui";
import { errorMessage, listBackups, requestBackup, type Backup } from "@/lib/api";

const STATUS = { requested: "Waiting to start", running: "Running", done: "Done", failed: "Problem" };

function size(bytes: number) {
  const mb = bytes / 1024 / 1024;
  return mb < 1 ? `${Math.ceil(bytes / 1024)} KB` : mb < 1024 ? `${mb.toFixed(1)} MB` : `${(mb / 1024).toFixed(1)} GB`;
}

export default function AdminBackupsPage() {
  const [items, setItems] = useState<Backup[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const working = items?.some((b) => b.status === "requested" || b.status === "running") ?? false;

  useEffect(() => {
    listBackups().then(setItems).catch((err) => setError(errorMessage(err)));
  }, []);

  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => listBackups().then(setItems).catch(() => {}), 5000);
    return () => clearInterval(timer);
  }, [working]);

  const start = async () => {
    setBusy(true);
    setError("");
    try {
      setItems(await requestBackup());
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-4">
        <div className="flex-1 min-w-64 text-sm text-zinc-400 space-y-2">
          <p>
            A backup of all accounts, projects and settings is made every day. Choose the hour and how long to keep them
            under <Link href="/admin/settings" className="text-sky-400 hover:text-sky-300">Settings</Link>.
          </p>
          <p>
            To survive the loss of the server, add a backup storage under{" "}
            <Link href="/admin/providers" className="text-sky-400 hover:text-sky-300">Providers</Link>, and keep a copy
            of the server&apos;s <code className="text-zinc-300">.env</code> file somewhere else: backups can&apos;t be
            opened without it.
          </p>
        </div>
        <button className={primaryButton} disabled={busy || working} onClick={start}>
          {working ? "Backing up..." : "Back up now"}
        </button>
      </div>
      {error && <FormError>{error}</FormError>}
      {items?.length === 0 && <p className="text-zinc-500">No backups yet.</p>}
      {items?.map((item) => (
        <article key={item.id} className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 text-sm text-zinc-400">
          <h2 className="font-medium text-white">
            {new Date(item.created_at).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" })}
            <span className={`ml-3 font-normal ${item.status === "failed" ? "text-red-400" : "text-zinc-400"}`}>
              {STATUS[item.status]}
            </span>
          </h2>
          {item.file_name && (
            <p className="break-words">
              <span className="font-mono text-zinc-300">{item.file_name}</span>
              {item.size !== null && ` · ${size(item.size)}`} · {["This server", ...item.copies].join(", ")}
            </p>
          )}
          {item.error && <p className="text-red-400 whitespace-pre-line break-words">{item.error}</p>}
        </article>
      ))}
    </div>
  );
}
