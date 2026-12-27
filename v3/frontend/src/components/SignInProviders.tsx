"use client";

import { useSite } from "@/lib/site";

export default function SignInProviders() {
  const { sign_in_providers } = useSite();
  if (sign_in_providers.length === 0) return null;
  return (
    <div className="space-y-3">
      <p className="text-center text-sm text-zinc-500">or</p>
      {sign_in_providers.map((provider) => (
        <a
          key={provider.id}
          href={`/api/auth/oauth/start?provider=${provider.id}`}
          className="block w-full text-center py-3 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors font-medium"
        >
          Continue with {provider.name}
        </a>
      ))}
    </div>
  );
}
