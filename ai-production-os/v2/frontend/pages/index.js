
import {useState} from "react";

import {API} from "../components/api";

export default function Home(){

  const [email,setEmail]=useState("");

  const [password,setPassword]=useState("");

  const [msg,setMsg]=useState("");

  async function signup(){

    const r = await fetch(API+"/auth/signup",{

      method:"POST",

      headers:{"Content-Type":"application/json"},

      body:JSON.stringify({email,password})

    });

    setMsg(await r.text());

  }

  async function login(){

    const r = await fetch(API+"/auth/login",{

      method:"POST",

      headers:{"Content-Type":"application/json"},

      body:JSON.stringify({email,password})

    });

    const d = await r.json();

    if(d.access_token){

      localStorage.setItem("token", d.access_token);

      location.href="/projects";

    }else{

      setMsg(JSON.stringify(d));

    }

  }

  return (

    <div className="wrap">

      <h1>AI Production OS</h1>

      <div className="card">

        <h2>Signup / Login</h2>

        <input placeholder="Email" onChange={e=>setEmail(e.target.value)} />

        <input type="password" placeholder="Password" onChange={e=>setPassword(e.target.value)} />

        <button onClick={signup}>Signup</button>{" "}

        <button onClick={login}>Login</button>

        <p>{msg}</p>

      </div>

      <div className="card">

        <h2>Pricing</h2>

        <div className="grid">

          <div className="card"><h3>Starter</h3><p>₹999</p></div>

          <div className="card"><h3>Growth</h3><p>₹4999</p></div>

          <div className="card"><h3>Pro</h3><p>₹14999</p></div>

        </div>

      </div>

    </div>

  );

}

