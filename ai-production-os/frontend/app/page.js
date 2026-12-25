"use client";

import { useState } from "react";
import { createBuild } from "../lib/api";

export default function Home() {
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [msg, setMsg] = useState("");

  async function submit() {
    const res = await createBuild({ name, prompt });
    setMsg("Queued Build ID: " + res.build_id);
    setName("");
    setPrompt("");
  }

  return (
    <div className="wrap">
      <h1>AI Production OS</h1>
      <p>Describe product. Agents build it.</p>

      <div className="card">
        <h2>Create Build</h2>

        <input
          placeholder="Project Name"
          value={name}
          onChange={e => setName(e.target.value)}
        />

        <textarea
          rows="12"
          placeholder="Explain what to build..."
          value={prompt}
          onChange={e => setPrompt(e.target.value)}
        />

        <button onClick={submit}>Generate + Queue</button>

        <p style={{marginTop:"15px"}}>{msg}</p>
      </div>

      <div className="card">
        <a href="/jobs">View Jobs Dashboard →</a>
      </div>
    </div>
  );
}
