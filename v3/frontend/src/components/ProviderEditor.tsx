"use client";

import { useState } from "react";
import ConfigField from "@/components/ConfigField";
import { FormError, inputClass } from "@/components/AuthCard";
import {
  addProvider,
  errorMessage,
  listModels,
  updateProvider,
  type FieldValues,
  type Provider,
  type ProviderType,
} from "@/lib/api";
import { primaryButton, secondaryButton } from "@/components/ui";

interface Props {
  kind: string;
  types: Record<string, ProviderType>;
  /** The provider being edited; absent when adding one. */
  provider?: Provider;
  onSaved: (id: string) => void;
  onCancel: () => void;
}

const defaults = (type: ProviderType): FieldValues =>
  Object.fromEntries(type.fields.map((field) => [field.key, field.default]));

export default function ProviderEditor({ kind, types, provider, onSaved, onCancel }: Props) {
  const [type, setType] = useState(provider?.type ?? Object.keys(types)[0]);
  const spec = types[type];
  const [name, setName] = useState(provider?.name ?? "");
  const [values, setValues] = useState<FieldValues>({ ...defaults(spec), ...provider?.values });
  const [models, setModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const form = { name, values, enabled: provider?.enabled ?? true };
      const saved = provider
        ? await updateProvider(provider.id, form)
        : await addProvider(kind, type, form);
      onSaved(saved.id);
    });
  };

  const loadModels = () =>
    run(async () => {
      const found = (await listModels(type, values, provider?.id)).models;
      setModels(found);
      if (found.length === 0) setError("The provider has no models available for this account.");
    });

  return (
    <form onSubmit={handleSubmit} className="p-6 rounded-xl border border-sky-500/30 bg-zinc-900/50 space-y-5">
      {error && <FormError>{error}</FormError>}

      {!provider && Object.keys(types).length > 1 && (
        <div>
          <label htmlFor="provider-type" className="block text-sm font-medium text-zinc-300 mb-1.5">
            Type
          </label>
          <select
            id="provider-type"
            value={type}
            onChange={(e) => {
              setType(e.target.value);
              setValues(defaults(types[e.target.value]));
              setModels([]);
            }}
            className={inputClass}
          >
            {Object.entries(types).map(([key, option]) => (
              <option key={key} value={key}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      )}
      {spec.help && <p className="text-sm text-zinc-400">{spec.help}</p>}

      {!provider && spec.presets.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-zinc-500">Fill in for:</span>
          {spec.presets.map((preset) => (
            <button
              key={preset.label}
              type="button"
              onClick={() => {
                setValues({ ...values, ...preset.values });
                setName(preset.label);
                setModels([]);
              }}
              className={secondaryButton}
            >
              {preset.label}
            </button>
          ))}
        </div>
      )}

      <div>
        <label htmlFor="provider-name" className="block text-sm font-medium text-zinc-300 mb-1.5">
          Name
        </label>
        <input
          id="provider-name"
          required
          maxLength={80}
          autoComplete="off"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className={inputClass}
        />
      </div>

      {spec.fields.map((field) => (
        <div key={field.key}>
          <ConfigField
            field={field}
            value={values[field.key] ?? null}
            onChange={(value) => setValues((current) => ({ ...current, [field.key]: value }))}
            secretSaved={provider?.saved_secrets.includes(field.key)}
            models={field.kind === "model" ? models : undefined}
          />
          {field.kind === "model" && (
            <div className="mt-2 space-y-2">
              <button type="button" onClick={loadModels} disabled={busy} className={secondaryButton}>
                Show available models
              </button>
              {models.length > 0 && (
                <ul className="flex flex-wrap gap-2 max-h-40 overflow-y-auto">
                  {models.map((model) => (
                    <li key={model}>
                      <button
                        type="button"
                        aria-pressed={values[field.key] === model}
                        onClick={() => setValues((current) => ({ ...current, [field.key]: model }))}
                        className={`px-2 py-1 rounded text-xs font-mono border ${
                          values[field.key] === model
                            ? "border-sky-500 text-sky-400"
                            : "border-zinc-800 text-zinc-400 hover:text-white"
                        }`}
                      >
                        {model}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      ))}

      <div className="flex gap-3">
        <button type="submit" disabled={busy} className={primaryButton}>
          {busy ? "Please wait..." : provider ? "Save" : "Add"}
        </button>
        <button type="button" onClick={onCancel} className={secondaryButton}>
          Cancel
        </button>
      </div>
    </form>
  );
}
