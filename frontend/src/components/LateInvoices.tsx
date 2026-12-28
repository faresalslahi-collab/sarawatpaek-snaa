import { useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"

type Bill = {folio:string; reservation:string; room:string; departed:string; due:string; days:number;
  total:string; reason:string; receipts:string[]; recorded_by?:string}
type Report = {day:string; rows:Bill[]}
type Plan = {row:Bill; phrase:string; token:string}

async function request<T>(method:string, data:Record<string,string>) {
  const result = await frappeFetch<{message:T}>("/api/method/kamra.sarawat_late_invoice."+method,
    {method:"POST", body:JSON.stringify(data)})
  if (!result.message) throw new Error()
  return result.message
}

export default function LateInvoices({property,updated}:{property:string;updated:string}) {
  const [report,setReport] = useState<Report>()
  const [plan,setPlan] = useState<Plan>()
  const [typed,setTyped] = useState("")
  const [pin,setPin] = useState("")
  const [notice,setNotice] = useState("")
  const [failed,setFailed] = useState(false)
  const [busy,setBusy] = useState(false)
  const [revision,reload] = useState(0)
  const lock = useRef(false)
  useEffect(()=>{
    let current=true
    request<Report>("review",{property}).then(data=>{
      if (!current) return
      setReport(data)
      setFailed(false)
    }).catch(()=>{if(current){setReport(undefined);setFailed(true);setPlan(undefined);setPin("")}})
    return ()=>{current=false}
  },[property,updated,revision])
  function clear(){setPlan(undefined);setTyped("");setPin("")}
  useEffect(()=>{
    if(!plan) return
    const id=window.setTimeout(()=>{clear();setNotice("انتهت المعاينة. اطلب معاينة جديدة.")},180000)
    return ()=>window.clearTimeout(id)
  },[plan])
  async function preview(folio:string){
    if(lock.current)return
    lock.current=true
    setBusy(true); clear(); setNotice("")
    try {setPlan(await request<Plan>("preview",{property,folio}))}
    catch {setNotice("تعذرت المعاينة. راجع السندات والدفتر والخصومات والحوالات وحالة المغادرة.")}
    finally {setBusy(false);lock.current=false}
  }
  async function approve(){
    if(!plan || typed.trim()!==plan.phrase || lock.current)return
    lock.current=true
    setBusy(true)
    try{
      const result=await request<{invoice_number:string}>("confirm",{
        property,folio:plan.row.folio,typed:typed.trim(),token:plan.token,pin})
      if(!result.invoice_number)throw new Error()
      setNotice("تم إغلاق الفاتورة برقم "+result.invoice_number)
    }catch{setNotice("لم يتأكد الإغلاق. راجع سجل الفواتير والوردية قبل أي محاولة جديدة.")}
    finally{clear();setReport(undefined);reload(n=>n+1);setBusy(false);lock.current=false}
  }
  const button="rounded-lg bg-brand-700 px-3 py-2 text-white disabled:opacity-40"
  return <section className="space-y-3 rounded-xl border bg-white p-5 text-sm leading-7">
    <h2 className="font-semibold text-base">متابعة المغادرات والفواتير المفتوحة</h2>
    <p aria-live="polite">{notice}</p>
    {failed?<p role="alert">تعذر فحص الفواتير المفتوحة.</p>:!report?<p>جارٍ التحقق…</p>:<>
      <p>يوم العمل {report.day} · مغادرات مسجّلة برصيد صفر {report.rows.filter(r=>r.departed).length} · تحتاج تحققًا من المغادرة {report.rows.filter(r=>!r.departed).length}</p>
      {report.rows.length===0 && <p>لا توجد فواتير غرف مفتوحة برصيد صفر ومدفوعات موجبة لمغادرات مسجلة أو إقامات حلّ موعد مغادرتها.</p>}
      {report.rows.map(r=><article key={r.folio} className="rounded-lg border p-3">
        <b>غرفة {r.room} · <bdi>{r.reservation}</bdi> · {Number(r.total).toLocaleString("en-US")} ريال</b>
        <p>{r.departed?"المغادرة الفعلية "+r.departed:"موعد المغادرة "+r.due} · أيام العمل المنقضية {r.days}</p>
        <p>مسجّل آخر دفعة · {r.recorded_by || "غير محدد"}</p>
        <Link className="me-4 underline" to={"/billing/"+encodeURIComponent(r.folio)}><bdi>{r.folio}</bdi></Link>
        {r.reason?<span className="text-amber-900">{r.reason}</span>:
          <button className={button} disabled={busy||!!plan} onClick={()=>preview(r.folio)}>معاينة الإغلاق</button>}
      </article>)}
      {plan && <div className="space-y-3 rounded-lg border border-amber-400 bg-amber-50 p-4">
        <b>معاينة إغلاق فاتورة الغرفة {plan.row.room} · <bdi>{plan.row.folio}</bdi></b>
        <p>المغادرة {plan.row.departed} · المسدد {Number(plan.row.total).toLocaleString("en-US")} ريال · الرصيد 0 · سندات القبض <bdi>{plan.row.receipts.join(", ")}</bdi></p>
        <p>التأكيد يصدر رقم فاتورة الآن دون تحصيل جديد أو تغيير المغادرة أو إقفال اليوم. خلال ثلاث دقائق اكتب <b>{plan.phrase}</b></p>
        <input className="w-full rounded border p-2" aria-label="تأكيد فارس" value={typed} onChange={e=>setTyped(e.target.value)}/>
        <input className="w-full rounded border p-2" type="password" autoComplete="off" placeholder="رمز الصندوق إذا كان مطلوبًا" value={pin} onChange={e=>setPin(e.target.value)}/>
        <button className={button} disabled={busy||typed.trim()!==plan.phrase} onClick={approve}>تأكيد نهائي وإصدار الفاتورة</button>
        <button className="mx-4 underline" disabled={busy} onClick={clear}>إلغاء المعاينة</button>
      </div>}
    </>}
  </section>
}
