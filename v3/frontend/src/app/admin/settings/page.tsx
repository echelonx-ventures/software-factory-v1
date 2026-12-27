"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import ConfigField from "@/components/ConfigField";
import { FormError } from "@/components/AuthCard";
import { primaryButton } from "@/components/ui";
import { errorMessage, getCatalog, getSettings, saveSettings, type Catalog, type FieldValues } from "@/lib/api";

export default function AdminSettingsPage() {
  const router = useRouter();
  const [groups, setGroups] = useState<Catalog["setting_groups"]>([]);
  const [values, setValues] = useState<FieldValues | null>(null);
  const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([getCatalog(), getSettings()])
      .then(([catalog, settings]) => {
        setGroups(catalog.setting_groups);
        setValues(settings);
      })
      .catch((err) => setError(errorMessage(err)));
  }, []);

  if (!values) return error ? <FormError>{error}</FormError> : <p className="text-zinc-500">Loading...</p>;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStatus("saving");
    setError("");
    try {
      setValues(await saveSettings(values));
      setStatus("saved");
      router.refresh(); // the site name and other public settings
    } catch (err) {
      setError(errorMessage(err));
      setStatus("idle");
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {groups.map((group) => (
        <fieldset key={group.label} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-5">
          <legend className="px-2 text-lg font-semibold text-white">{group.label}</legend>
          {group.fields.map((field) => (
            <ConfigField
              key={field.key}
              field={field}
              value={values[field.key]}
              onChange={(value) => {
                setStatus("idle");
                setValues({ ...values, [field.key]: value });
              }}
            />
          ))}
        </fieldset>
      ))}
      {error && <FormError>{error}</FormError>}
      <div className="flex items-center gap-4">
        <button type="submit" disabled={status === "saving"} className={primaryButton}>
          {status === "saving" ? "Saving..." : "Save settings"}
        </button>
        {status === "saved" && (
          <p role="status" className="text-sm text-green-400">
            Saved. Changes apply within 10 seconds.
          </p>
        )}
      </div>
    </form>
  );
}
