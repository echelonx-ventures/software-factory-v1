export default function Home() {
  return (
    <main style={{padding:40,fontFamily:"Arial"}}>
      <h1>AI Production OS</h1>
      <p>Prompt to production-grade software.</p>
      <form>
        <textarea rows="12" style={{width:"100%"}} />
        <br /><br />
        <button>Generate + Queue</button>
      </form>
    </main>
  );
}
