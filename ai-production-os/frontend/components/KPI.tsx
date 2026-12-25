export default function KPI({title,value}:{title:string,value:string}) {
  return (
    <div style={{border:"1px solid #ddd",padding:16,borderRadius:12}}>
      <div>{title}</div>
      <strong>{value}</strong>
    </div>
  )
}
