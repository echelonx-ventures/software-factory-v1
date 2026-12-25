
import {useEffect,useState} from "react";

import {API,token} from "../../components/api";

export default function Projects(){

  const [rows,setRows]=useState([]);

  const [name,setName]=useState("");

  const [prompt,setPrompt]=useState("");

  const [ptype,setPtype]=useState("SaaS MVP Builder");

  async function load(){

    const r = await fetch(API+"/projects",{

      headers:{Authorization:"Bearer "+token()}

    });

    const d = await r.json();

    setRows(d);

  }

  async function create(){

    await fetch(API+"/projects",{

      method:"POST",

      headers:{

        "Content-Type":"application/json",

        Authorization:"Bearer "+token()

      },

      body:JSON.stringify({

        name,

        prompt: ptype + " :: " + prompt

      })

    });

    setName("");

    setPrompt("");

    load();

  }

  useEffect(()=>{

    load();

    const x=setInterval(load,3000);

    return ()=>clearInterval(x);

  },[]);

  return (

    <div className="wrap">

      <h1>Projects Dashboard</h1>

      <div className="card">

        <h2>Create Project</h2>

        <input

          placeholder="Project Name"

          value={name}

          onChange={e=>setName(e.target.value)}

        />

        <select

          value={ptype}

          onChange={e=>setPtype(e.target.value)}

        >

          <option>SaaS MVP Builder</option>

          <option>Landing Page Builder</option>

          <option>SEO Content Engine</option>

          <option>CRM Setup</option>

          <option>Consultancy Funnel</option>

          <option>Custom</option>

        </select>

        <textarea

          rows="5"

          placeholder="Describe requirement"

          value={prompt}

          onChange={e=>setPrompt(e.target.value)}

        />

        <button onClick={create}>Create Project</button>

      </div>

      {rows.map(r=>(

        <div className="card" key={r.id}>

          <h3>

            <a href={"/projects/"+r.id}>{r.name}</a>

          </h3>

          <span className={"badge "+r.status}>

            {r.status}

          </span>

          <p>{r.prompt}</p>

        </div>

      ))}

    </div>

  );

}

