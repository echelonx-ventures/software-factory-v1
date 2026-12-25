import { useEffect, useState } from "react";

export default function Home() {
  const [name, setName] = useState("ConsultOS");
  const [prompt, setPrompt] = useState("Build astrology marketplace with frontend backend booking payments dashboard");
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState(null);

  async function loadProjects() {
    try {
      const res = await fetch("http://localhost:8000/projects");
      const data = await res.json();
      setProjects(data);
    } catch (e) {}
  }

  async function loadProject(id) {
    try {
      const res = await fetch(`http://localhost:8000/projects/${id}`);
      const data = await res.json();
      setView(data);
    } catch (e) {}
  }

  useEffect(() => {
    loadProjects();
    const t = setInterval(loadProjects, 3000);
    return () => clearInterval(t);
  }, []);

  async function createProject() {
    setLoading(true);

    await fetch("http://localhost:8000/projects", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({ name, prompt })
    });

    setLoading(false);
    loadProjects();
  }

  return (
    <div style={{
      fontFamily:"Arial",
      background:"#0b1020",
      color:"#fff",
      minHeight:"100vh",
      padding:"30px"
    }}>
      <div style={{maxWidth:"1300px",margin:"0 auto"}}>
        <h1 style={{fontSize:"42px",marginBottom:"10px"}}>
          AI Software Production OS
        </h1>

        <p style={{opacity:.8}}>
          Prompt → Execution Graph → AI Agents → Production Output
        </p>

        <div style={{
          display:"grid",
          gridTemplateColumns:"1.2fr .8fr",
          gap:"20px",
          marginTop:"30px"
        }}>
          <div style={{
            background:"#121933",
            padding:"20px",
            borderRadius:"14px"
          }}>
            <h2>Create Build</h2>

            <input
              value={name}
              onChange={(e)=>setName(e.target.value)}
              style={{
                width:"100%",
                padding:"12px",
                marginBottom:"12px",
                borderRadius:"8px",
                border:"none"
              }}
            />

            <textarea
              rows={10}
              value={prompt}
              onChange={(e)=>setPrompt(e.target.value)}
              style={{
                width:"100%",
                padding:"12px",
                borderRadius:"8px",
                border:"none"
              }}
            />

            <button
              onClick={createProject}
              disabled={loading}
              style={{
                marginTop:"14px",
                padding:"14px 24px",
                borderRadius:"10px",
                border:"none",
                cursor:"pointer",
                fontWeight:"bold"
              }}
            >
              {loading ? "Creating..." : "Generate + Queue"}
            </button>
          </div>

          <div style={{
            background:"#121933",
            padding:"20px",
            borderRadius:"14px"
          }}>
            <h2>Live Stats</h2>

            <p>Total Projects: {projects.length}</p>
            <p>Queued: {projects.filter(x=>x.status==="queued").length}</p>
            <p>Running: {projects.filter(x=>x.status==="running").length}</p>
            <p>Done: {projects.filter(x=>x.status==="done").length}</p>
          </div>
        </div>

        <div style={{marginTop:"30px"}}>
          <h2>Projects</h2>

          {projects.map((p)=>(
            <div key={p.id}
              style={{
                background:"#121933",
                padding:"18px",
                borderRadius:"12px",
                marginBottom:"14px"
              }}
            >
              <strong style={{fontSize:"18px"}}>{p.name}</strong><br/>
              Status: {p.status}<br/>
              ID: {p.id}<br/><br/>

              <button
                onClick={()=>loadProject(p.id)}
                style={{marginRight:"10px"}}
              >
                View Graph
              </button>

              <a
                href={`http://localhost:8000/projects/${p.id}/download`}
                target="_blank"
              >
                Download ZIP
              </a>
            </div>
          ))}
        </div>

        {view && (
          <div style={{
            marginTop:"30px",
            background:"#121933",
            padding:"20px",
            borderRadius:"14px"
          }}>
            <h2>Execution Graph</h2>
            <pre style={{whiteSpace:"pre-wrap"}}>
              {JSON.stringify(view.graph, null, 2)}
            </pre>
          </div>
        )}
      </div>
    </div>
  );
}
