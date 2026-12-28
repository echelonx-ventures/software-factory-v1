import Link from "next/link";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { getSite } from "@/lib/get-site";
import { API_URL, forwardedFor } from "@/lib/session";

export type LegalPageName = "terms" | "privacy" | "refunds";

async function load(page: LegalPageName): Promise<{ title: string; text: string } | null> {
  const res = await fetch(`${API_URL}/api/v1/site/legal/${page}`, {
    cache: "no-store",
    headers: forwardedFor(await headers()),
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`The API returned ${res.status}`);
  return (await res.json()).data;
}

export async function legalMetadata(page: LegalPageName): Promise<Metadata> {
  const [site, content] = [await getSite(), await load(page).catch(() => null)];
  return content ? { title: `${content.title} - ${site?.site_name}` } : {};
}

/** Headings, list items and paragraphs; the text itself is never treated as HTML. */
function Body({ text }: { text: string }) {
  const blocks: { kind: "h" | "ul" | "p"; lines: string[] }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("- ")) {
      const last = blocks.at(-1);
      if (last?.kind === "ul") last.lines.push(line.slice(2));
      else blocks.push({ kind: "ul", lines: [line.slice(2)] });
    } else if (line.startsWith("## ")) {
      blocks.push({ kind: "h", lines: [line.slice(3)] });
    } else {
      blocks.push({ kind: "p", lines: [line] });
    }
  }
  return blocks.map((block, i) =>
    block.kind === "h" ? (
      <h2 key={i} className="text-lg font-semibold text-white pt-4">
        {block.lines[0]}
      </h2>
    ) : block.kind === "ul" ? (
      <ul key={i} className="list-disc pl-6 space-y-1">
        {block.lines.map((line, k) => (
          <li key={k}>{line}</li>
        ))}
      </ul>
    ) : (
      <p key={i}>{block.lines[0]}</p>
    )
  );
}

export default async function LegalPage({ page }: { page: LegalPageName }) {
  const site = await getSite(); // also makes the page render on every request
  const content = await load(page);
  if (!site || !content) notFound();
  return (
    <main className="max-w-3xl mx-auto px-4 sm:px-6 py-16 space-y-4 text-zinc-300 leading-relaxed break-words">
      <Link href="/" className="text-sm text-sky-400 hover:text-sky-300">
        {site.site_name}
      </Link>
      <h1 className="text-3xl font-bold text-white">{content.title}</h1>
      <Body text={content.text} />
    </main>
  );
}
