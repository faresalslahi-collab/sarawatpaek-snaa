import { Controls } from "../components/RetailTools"
import { useEffect, useState } from "react"
import { frappeFetch } from "../lib/api"

type Employee = {
  employee:string; count:number; gross:number; net:number; cash:number; transfers:number; room:number;credit:number;advance:number;other:number; refunds:number
  receipts:{order:string;time:string;mode:string;amount:number;refund:boolean}[]
}
type Report = { day:string; current:string; net:number
  outlets:{title:string; assigned?:string; net:number; count:number; employees:Employee[]}[] }
const money=(value:number)=>Number(value).toLocaleString("en-US")+" ريال"
const modeName=(mode:string)=>mode==="Cash"?"نقدًا":mode==="Bank Transfer"?"حوالة":mode

export default function RetailSales(){
  const [day,setDay]=useState("")
  const [revision,refresh]=useState(0)
  const [report,setReport]=useState<Report>()
  const [error,setError]=useState(false)
  useEffect(()=>{
    let active=true
    setError(false)
    setReport(undefined)
    frappeFetch<{message:Report}>("/api/method/kamra.sarawat_retail_report.sales?day="+encodeURIComponent(day),
      {method:"GET",cache:"no-store"}).then(r=>{if(active)setReport(r.message)})
      .catch(()=>{if(active)setError(true)})
    return ()=>{active=false}
  },[day,revision])
  return <section dir="rtl" className="mx-auto max-w-4xl space-y-4 p-4 text-sm">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-xl font-bold">نقاط البيع</h1>
      <div className="flex flex-wrap items-center gap-2">
        <label>يوم العمل <input className="rounded-lg border bg-white p-2" type="date" max={report?.current}
          value={day||report?.day||""} onChange={e=>setDay(e.target.value)}/></label>
        {day&&<button className="underline" onClick={()=>setDay("")}>يوم العمل الحالي</button>}
        <button className="rounded-lg border bg-white px-4 py-2" onClick={()=>refresh(n=>n+1)}>تحديث</button>
      </div>
    </header>
    {error?<p role="alert">تعذّر تحميل المبيعات. تأكد من يوم العمل وأعد المحاولة.</p>:!report?
      <p role="status">جارٍ تحميل المبيعات…</p>:<>
      <div className="rounded-xl bg-emerald-950 p-5 text-white">
        <p>صافي مبيعات المنفذين بعد المرتجعات</p>
        <strong className="block py-1 text-2xl">{money(report.net)}</strong>
        <p className="text-xs">التحميل والآجل والرصيد الدائن خارج عهدة النقد · الحوالات المعلّقة خارج الإجمالي</p>
      </div>
      <div className="grid items-start gap-4 md:grid-cols-2">
        {report.outlets.map(o=><article key={o.title} className="rounded-xl border bg-white p-4">
          <div className="flex flex-wrap justify-between gap-2">
            <h2 className="text-lg font-bold">{o.title}</h2>
            <strong className="text-lg text-emerald-900">{money(o.net)}</strong>
          </div>
          <p className="mt-1 text-gray-600">المكلّف بالمنفذ {o.assigned||"غير محدد"} · عدد فواتير البيع {o.count}</p>
          <Controls activity={o.title==="البقالة"?"grocery":"shisha"}/>
          {!o.employees.length&&<p className="mt-4 rounded-lg bg-gray-50 p-3">لا توجد مبيعات أو مرتجعات مسجلة في هذا اليوم.</p>}
          {o.employees.map((e,i)=><div key={i} className="mt-4 space-y-2 border-t pt-3">
            <div className="flex justify-between font-bold"><span>{e.employee}</span><span>الصافي {money(e.net)}</span></div>
            <p>المبيعات {money(e.gross)} · عدد الفواتير {e.count}</p>
            <div className="flex flex-wrap gap-2 text-xs">
              {Object.entries({"نقدًا":e.cash,"حوالات":e.transfers,"على الغرفة":e.room,"آجل":e.credit,"رصيد دائن":e.advance,"أخرى":e.other,"مرتجعات":e.refunds})
                .filter(([,v])=>Number(v)!==0).map(([k,v])=><span className="rounded bg-gray-100 p-2" key={k}>{k} {money(v)}</span>)}
            </div>
            <details><summary className="cursor-pointer text-emerald-900">تفاصيل العمليات ({e.receipts.length})</summary>
              {e.receipts.map((r,j)=><div className="flex flex-wrap justify-between gap-1 border-b py-2 text-xs" key={j}>
                <bdi>{r.order}</bdi><span>{r.time} · {r.refund?"مرتجع ":""}{modeName(r.mode)}</span><strong>{money(r.amount)}</strong>
              </div>)}
            </details>
          </div>)}
        </article>)}
      </div>
      <p className="text-xs text-gray-600">تُنسب كل عملية إلى الموظف الذي سجّلها في الصندوق، وتظهر المرتجعات في يوم ردّ المبلغ.</p>
    </>}
  </section>
}
