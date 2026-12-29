import { SlipButton } from "./SarawatPaymentSlip"
import { Link as ReceiptLink } from "react-router-dom"
import { ExpectedDue } from "../components/ExpectedDue"
import ShiftAttribution, { type Attribution } from "./ShiftAttribution"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"

type Shift = {name:string; cashier:string; day:string; closed:string}
type Detail = Shift & {
  attribution?: Attribution
  opened:string; opening:number; expected:number; counted:number; variance:number
  totals:Record<string,number>; total:number; verified:boolean
  receipts:{id:string; order?:string; folio?:string; source:string; mode:string; amount:number; voucher:string; account:string; state:string}[]
  stays:{stay:string; unit:string; price:number|null; discount:number; due:number|null; expected_due?:number|null; created_here:number}[]
  reviews:{provider:string; reference:string; amount:number; status:string; source:string; posting:string}[]
  exceptions:{kind:string;amount:number}[]
}
const money=(n:number|null)=>n==null?"غير متاح":Number(n).toLocaleString("en-US")
const mode=(s:string)=>({Cash:"نقد",JIB:"جيب",KURAIMI:"الكريمي",ONE_CASH:"ون كاش",other:"أخرى"} as Record<string,string>)[s]||s
const label=(s:Shift)=>s.cashier+" · "+s.day+" · "+s.name
const key="sarawat.reports.lastSeen.v1"
async function read<T>(property:string,session?:string){
  const res=await frappeFetch<{message:T}>("/api/method/kamra.sarawat_shift_reports.inbox",
    {method:"POST",body:JSON.stringify({property,session})})
  return res.message
}
export default function OwnerShiftInbox({property,compact=false}:{property:string;compact?:boolean}){
  const [list,setList]=useState<Shift[]>([])
  const [selected,select]=useState("")
  const [report,show]=useState<Detail>()
  const [error,fail]=useState("")
  const [tick,refresh]=useState(0)
  useEffect(()=>{
    let live=true,seq=0
    async function load(){
      if(document.hidden)return
      const id=++seq
      try{
        const rows=await read<Shift[]>(property)
        if(!live||seq!==id)return
        setList(rows)
        if(compact||!rows.length){fail("");return}
        const name=selected||rows[0].name
        const data=await read<Detail>(property,name).catch(async error=>{
          // One retry for this read only, never revive a previous selection.
          await new Promise(resolve=>window.setTimeout(resolve,900))
          if(!live || seq!==id || document.hidden)throw error
          return read<Detail>(property,name)
        })
        if(!live||seq!==id)return
        show(data);fail("")
        if(!document.hidden && name===rows[0].name)localStorage.setItem(key,name)
      }catch{if(live&&seq===id){show(undefined);fail("تعذّرت قراءة تقرير الوردية")}}
    }
    void load()
    const t=window.setInterval(load,30000)
    document.addEventListener("visibilitychange",load)
    return ()=>{live=false;window.clearInterval(t);document.removeEventListener("visibilitychange",load)}
  },[property,selected,tick,compact])
  const latest=list[0]
  if(compact)return error||latest&&latest.name!==localStorage.getItem(key)?
    <Link role="status" className="rounded-lg bg-amber-100 px-2 py-1 text-xs text-amber-950" to="/assistant?view=shifts">{error||"تقرير إقفال جديد · "+latest.cashier}</Link>:null
  const d=report
  return <section className="space-y-3 rounded-xl border bg-white p-5 text-sm" dir="rtl">
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-semibold">تقارير إقفال الورديات · ريال يمني</h2>
    <button className="underline" onClick={()=>refresh(n=>n+1)}>تحديث التقارير</button></div>
    {latest&&<div className="flex flex-wrap gap-2">
      {list.slice(0,6).map(s=><button key={s.name} type="button"
        aria-pressed={(selected||latest.name)===s.name}
        className="rounded-lg border px-3 py-2 text-start aria-pressed:bg-emerald-50 aria-pressed:border-emerald-700"
        onClick={()=>{show(undefined);select(s.name);refresh(n=>n+1)}}>
        <b>{s.cashier}</b> · <bdi>{s.day}</bdi> · <bdi>{s.name}</bdi>
        <small className="block">أُقفلت <bdi>{s.closed.slice(0,16)}</bdi></small>
      </button>)}
    </div>}
    {latest&&<select aria-label="الوردية المغلقة" className="w-full rounded-lg border p-2" value={selected} onChange={e=>{show(undefined);select(e.target.value)}}>
      <option value="">الأحدث تلقائيًا · {label(latest)}</option>
      {list.map(s=><option key={s.name} value={s.name}>{label(s)}</option>)}</select>}
    {selected&&latest&&selected!==latest.name&&<button className="underline" onClick={()=>{show(undefined);select("")}}>عرض آخر إقفال · {label(latest)}</button>}
    {error?<p role="alert">{error}</p>:d?<div className="space-y-3" aria-live="polite">
      <p>{label(d)} · من <bdi>{d.opened}</bdi> إلى <bdi>{d.closed}</bdi></p>
      <p>افتتاحي {money(d.opening)} · النقد المتوقع {money(d.expected)} · المعدود {money(d.counted)} · الفرق {money(d.variance)}</p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{Object.entries(d.totals).map(([k,v])=><p key={k} className="rounded-lg bg-zinc-50 p-2">{mode(k)} <b>{money(v)}</b></p>)}
      <p className="rounded-lg bg-emerald-50 p-2">إجمالي المقبوضات المسجلة في الوردية <b>{money(d.total)}</b></p></div>
      <ShiftAttribution data={d.attribution}/>
      <h3 className="font-semibold">سندات القبض ومطابقة ERPNext · {d.receipts.length}</h3>
      {!d.verified&&<p>تعذر إثبات ربط الشركة بدفتر الأستاذ</p>}
      {d.receipts.map(r=><p className="border-b py-1" key={r.id}>{r.id} · {r.source} · {mode(r.mode)} · {money(r.amount)} · {r.account} · {r.voucher} · <b>{r.state}</b>
        {r.order && <SlipButton order={r.order}/>}
        {r.folio && <ReceiptLink className="mx-2 underline print:hidden" to={"/billing/"+encodeURIComponent(r.folio)}>سندات الحساب</ReceiptLink>}
      </p>)}
      {d.exceptions.map((r,i)=><p key={i}>حركة منفصلة عن القبض · {r.kind} · {money(r.amount)}</p>)}
      <h3 className="font-semibold">الحجوزات التي أنشأها الموظف أو ارتبطت بحركات الوردية · {d.stays.length}</h3>
      {d.stays.map(s=><p key={s.stay}>{s.stay} · الوحدة {s.unit} · {s.created_here?"أنشأها الموظف":"مرتبطة بالوردية"} · سعر الإقامة بعد الخصم {money(s.price)} · خصم الاستقبال {money(s.discount)} · {s.expected_due !== undefined ? <ExpectedDue value={s.expected_due} /> : <>المتبقي الآن {money(s.due)}</>}</p>)}
      <h3 className="font-semibold">طلبات الحوالات · {d.reviews.length}</h3>
      {d.reviews.map((r,i)=><p className="rounded-lg bg-zinc-50 p-2" key={i}>{mode(r.provider)} · <bdi>{r.reference}</bdi> · {r.source} · {money(r.amount)} · {r.status} · {r.posting}</p>)}
      <p className="text-xs text-zinc-600">تخص المقبوضات وقت الوردية. بيانات الحجوزات والحوالات والمطابقة تُحدَّث عند القراءة. لا تُجمع الطلبات مع السندات. لا تعد التحصيل عند وجود فرق.</p>
    </div>:<p>بانتظار التقرير</p>}
  </section>
}
