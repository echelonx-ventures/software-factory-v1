"use client";

import { useCallback, useEffect, useState } from "react";
import ProviderEditor from "@/components/ProviderEditor";
import { FormError } from "@/components/AuthCard";
import { dangerButton, primaryButton, secondaryButton } from "@/components/ui";
import {
  deleteProvider,
  errorMessage,
  getCatalog,
  listProviders,
  orderProviders,
  testProvider,
  updateProvider,
  type Catalog,
  type Provider,
} from "@/lib/api";

export default function ProvidersPage() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]);
  /** A provider's id, or the kind of provider being added. */
  const [editing, setEditing] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { ok: boolean; message: string }>>({});
  const [error, setError] = useState("");

  const refresh = useCallback(() => listProviders().then(setProviders), []);

  useEffect(() => {
    getCatalog()
      .then((loaded) => {
        setCatalog(loaded);
        return refresh();
      })
      .catch((err) => setError(errorMessage(err)));
  }, [refresh]);

  const run = async (action: () => Promise<unknown>) => {
    setError("");
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const test = async (id: string) => {
    setTesting(id);
    await run(async () => {
      const result = await testProvider(id);
      setResults((current) => ({ ...current, [id]: result }));
    });
    setTesting(null);
  };

  const handleSaved = async (id: string) => {
    setEditing(null);
    await run(refresh);
    test(id);
  };

  if (!catalog) return error ? <FormError>{error}</FormError> : <p className="text-zinc-500">Loading...</p>;

  return (
    <div className="space-y-10">
      {error && <FormError>{error}</FormError>}
      {Object.entries(catalog.provider_kinds).map(([kind, group]) => {
        const list = providers.filter((p) => p.kind === kind);
        return (
          <section key={kind} aria-label={group.label} className="space-y-4">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold text-white">{group.label}</h2>
                <p className="text-sm text-zinc-400">{group.help}</p>
              </div>
              {editing !== kind && (
                <button onClick={() => setEditing(kind)} className={`${primaryButton} whitespace-nowrap`}>
                  Add provider
                </button>
              )}
            </div>

            {kind === "signin" && (
              <p className="text-sm text-zinc-400 break-words">
                {catalog.sign_in_callback ? (
                  <>
                    Enter this as the redirect (callback) address at the provider:{" "}
                    <code className="text-zinc-200">{catalog.sign_in_callback}</code>
                  </>
                ) : (
                  "First enter the address of this website under Settings."
                )}
              </p>
            )}

            {kind === "payment" && !catalog.payment_webhook && (
              <p className="text-sm text-zinc-400">First enter the address of this website under Settings.</p>
            )}

            {editing === kind && (
              <ProviderEditor kind={kind} types={group.types} onSaved={handleSaved} onCancel={() => setEditing(null)} />
            )}
            {list.length === 0 && editing !== kind && (
              <p className="p-4 rounded-xl border border-dashed border-zinc-800 text-sm text-zinc-500">None yet.</p>
            )}

            {list.map((provider, index) => {
              if (editing === provider.id) {
                return (
                  <ProviderEditor
                    key={provider.id}
                    kind={kind}
                    types={group.types}
                    provider={provider}
                    onSaved={handleSaved}
                    onCancel={() => setEditing(null)}
                  />
                );
              }
              const result =
                results[provider.id] ??
                (provider.tested_at
                  ? { ok: !provider.test_error, message: provider.test_error ?? "Last test passed." }
                  : null);
              return (
                <article
                  key={provider.id}
                  aria-label={provider.name}
                  className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-3"
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="min-w-0 mr-auto">
                      <h3 className="font-medium text-white break-words">
                        {provider.name}
                        {!provider.enabled && <span className="text-zinc-500 font-normal"> (off)</span>}
                      </h3>
                      <p className="text-xs text-zinc-500 break-words">
                        {[group.types[provider.type]?.label, provider.values.model].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                    {index > 0 && (
                      <button
                        className={secondaryButton}
                        onClick={() => {
                          const ids = list.map((p) => p.id);
                          [ids[index - 1], ids[index]] = [ids[index], ids[index - 1]];
                          run(() => orderProviders(ids));
                        }}
                      >
                        Move up
                      </button>
                    )}
                    <button className={secondaryButton} disabled={testing !== null} onClick={() => test(provider.id)}>
                      {testing === provider.id ? "Testing..." : "Test"}
                    </button>
                    <button
                      className={secondaryButton}
                      onClick={() =>
                        run(() =>
                          updateProvider(provider.id, {
                            name: provider.name,
                            values: provider.values,
                            enabled: !provider.enabled,
                          })
                        )
                      }
                    >
                      {provider.enabled ? "Turn off" : "Turn on"}
                    </button>
                    <button className={secondaryButton} onClick={() => setEditing(provider.id)}>
                      Edit
                    </button>
                    <button
                      className={dangerButton}
                      onClick={() => {
                        if (confirm(`Delete ${provider.name} and its saved credentials?`)) {
                          run(() => deleteProvider(provider.id));
                        }
                      }}
                    >
                      Delete
                    </button>
                  </div>
                  {kind === "payment" && provider.type !== "manual" && catalog.payment_webhook && (
                    <p className="text-xs text-zinc-500 break-all">
                      Webhook address: <code className="text-zinc-300">{`${catalog.payment_webhook}/${provider.id}`}</code>
                      {!provider.saved_secrets.includes("webhook_secret") && " (no signing secret saved yet)"}
                    </p>
                  )}
                  {result && (
                    <p role="status" className={`text-sm break-words ${result.ok ? "text-green-400" : "text-red-400"}`}>
                      {result.message}
                    </p>
                  )}
                </article>
              );
            })}
          </section>
        );
      })}
    </div>
  );
}
