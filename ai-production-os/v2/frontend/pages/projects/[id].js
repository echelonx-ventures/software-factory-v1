
import {useRouter} from "next/router";

import {useEffect,useState} from "react";

import {API,token} from "../../components/api";

export default function Detail(){

  const router = useRouter();

  const {id} = router.query;

  const [row,setRow] = useState(null);

  async function load(){

    if(!id) return;

    const r = await fetch(API+"/projects/"+id,{

      headers:{Authorization:"Bearer "+token()}

    });

    const d = await r.json();

    setRow(d);

  }

  function download(){

    const blob = new Blob([row.output || ""], {type:"text/plain"});

    const a = document.createElement("a");

    a.href = URL.createObjectURL(blob);

    a.download = "project-"+id+".txt";

    a.click();

  }

  useEffect(()=>{

    load();

    const x=setInterval(load,3000);

    return ()=>clearInterval(x);

  },[id]);

  if(!row){

    return <div className="wrap">Loading...</div>;

  }

  return (

    <div className="wrap">

      <h1>{row.name}</h1>

      <p>Status: {row.status}</p>

      <div className="card">

        <h3>Prompt</h3>

        <pre>{row.prompt}</pre>

      </div>

      <div className="card">

        <h3>Output</h3>

        <pre>{row.output || "Waiting..."}</pre>

        <button onClick={download}>Download Result</button>

      </div>

    </div>

  );

}

