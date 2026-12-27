"use client";

import { useId } from "react";
import type { FieldSpec, FieldValue } from "@/lib/api";
import { inputClass } from "@/components/AuthCard";

interface Props {
  field: FieldSpec;
  value: FieldValue;
  onChange: (value: FieldValue) => void;
  /** A value is stored for this secret; leaving the box empty keeps it. */
  secretSaved?: boolean;
  /** Offered as suggestions for a model field. */
  models?: string[];
}

/** One input, built from its description in the server's catalog. */
export default function ConfigField({ field, value, onChange, secretSaved, models }: Props) {
  const id = useId();
  const help = field.help && (
    <p id={`${id}-help`} className="text-xs text-zinc-500 mt-1">
      {field.help}
    </p>
  );

  if (field.kind === "boolean") {
    return (
      <div>
        <label className="flex items-center gap-3 text-sm text-zinc-300 cursor-pointer">
          <input
            type="checkbox"
            checked={value === true}
            onChange={(e) => onChange(e.target.checked)}
            className="w-4 h-4 accent-sky-500"
          />
          {field.label}
        </label>
        {help}
      </div>
    );
  }

  const common = {
    id,
    "aria-describedby": field.help ? `${id}-help` : undefined,
    value: value === null || value === undefined ? "" : String(value),
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      onChange(e.target.value),
    className: inputClass,
  };
  const required = field.required && !(field.kind === "secret" && secretSaved);

  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-zinc-300 mb-1.5">
        {field.label}
        {!field.required && <span className="text-zinc-500"> (optional)</span>}
      </label>
      {field.kind === "longtext" ? (
        <textarea rows={String(value ?? "").length > 500 ? 16 : 3} required={required} {...common} />
      ) : field.kind === "select" ? (
        <select required={required} {...common}>
          {!field.required && <option value="">None</option>}
          {field.choices?.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          type={
            field.kind === "secret" ? "password"
            : field.kind === "integer" || field.kind === "number" ? "number"
            : field.kind === "url" || field.kind === "email" ? field.kind
            : "text"
          }
          step={field.kind === "number" ? "any" : undefined}
          autoComplete={field.kind === "secret" ? "new-password" : "off"}
          placeholder={secretSaved ? "Saved. Leave empty to keep it" : undefined}
          list={models?.length ? `${id}-models` : undefined}
          required={required}
          {...common}
        />
      )}
      {models && models.length > 0 && (
        <datalist id={`${id}-models`}>
          {models.map((model) => (
            <option key={model} value={model} />
          ))}
        </datalist>
      )}
      {help}
    </div>
  );
}
