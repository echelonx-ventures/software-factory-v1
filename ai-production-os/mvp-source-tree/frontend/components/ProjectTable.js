export default function ProjectTable({items=[]}) {
  return (
    <table border="1" cellPadding="10">
      <thead>
        <tr>
          <th>Name</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {items.map(x=>(
          <tr key={x.id}>
            <td>{x.name}</td>
            <td>{x.status}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
