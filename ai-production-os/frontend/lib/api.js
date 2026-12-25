const BASE = process.env.NEXT_PUBLIC_API || "http://localhost:8000";

export async function createBuild(payload) {
  const r = await fetch(BASE + "/builds", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  return r.json();
}

export async function getJobs() {
  const r = await fetch(BASE + "/jobs", { cache: "no-store" });
  return r.json();
}
