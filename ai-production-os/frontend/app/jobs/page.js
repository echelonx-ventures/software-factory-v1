async function getJobs() {
  const res = await fetch("http://localhost:8000/jobs", {
    cache: "no-store"
  });
  return res.json();
}

export default async function Jobs() {
  const jobs = await getJobs();

  return (
    <div className="wrap">
      <h1>Jobs Dashboard</h1>

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>ID</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map(j => (
              <tr key={j.id}>
                <td>{j.name}</td>
                <td>{j.id}</td>
                <td><span className="badge">{j.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <a href="/">← Back</a>
      </div>
    </div>
  );
}
