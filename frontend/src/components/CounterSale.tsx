import { matchesProduct } from "../lib/productSearch"
import { SaleInvoice } from "./SarawatInvoice"
import { SlipButton } from "./SarawatPaymentSlip"
import { useEffect, useState, useRef } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { officialSite, walletNames } from "../lib/officialWallets"
import { useWalletCheck, OutletLookup, ApprovedWallet } from "./WalletCheck"

type Ticket = { ticket:string; hall:string; qr_image:string }
type State = {personal?:boolean;ownShift?:string;setup?:{menu:number;linked:number;priced:number;terminals:number;cash:boolean;open:number};day:string;admin:boolean; reviewer:boolean;ready:boolean;session?:string;cashier?:string;notice?:string
  items:{name:string;item_name:string;price:number;item_code?:string;barcodes?:string[];blocked?:string}[];providers:string[]
  rows:{name:string;own:boolean;status:string;collector:string;item_name:string;qty:number;amount:number;reference:string;provider:string;business_date:string}[] }
type Result = {pending?:boolean;order?:string;tickets?:Ticket[];prepared?:boolean}
async function call<T>(method:string,args:object) {
  const r=await frappeFetch<{message:T}>("/api/method/kamra_erpnext_integration.official_counters."+method,
    {method:"POST",body:JSON.stringify(args),cache:"no-store"})
  return r.message
}
const btn="rounded-lg bg-emerald-900 text-white px-4 py-2 disabled:opacity-40 disabled:cursor-not-allowed"
const field="block mt-1 w-full rounded-lg border p-2 bg-white"
const price=(n:number)=>Number(n).toLocaleString("en-US")+" ريال"
export function CounterSale({title,activity}:{title:string;activity:string}) {
  if(!officialSite) return <OutletLookup title={title}/>
  return <Counter key={activity} title={title} activity={activity}/>
}
function Counter({title,activity}:{title:string;activity:string}){
  const {ensureUnlocked}=useCashierAuth()
  const [state,setState]=useState<State>()
  const [error,setError]=useState("")
  const [result,setResult]=useState<Result>()
  const [item,setItem]=useState("")
  const retail=activity==="grocery"||activity==="shisha"
  const [query,setQuery]=useState("")
  const visible=retail ? state?.items.filter(i=>matchesProduct(i,query)) : state?.items
  function search(value:string){
    setQuery(value)
    setItem("")
    setQty(1)
  }
  const [qty,setQty]=useState(1)
  const [provider,setProvider]=useState("Cash")
  const [ref,setRef]=useState("")
  const [busy,setBusy]=useState(false)
  const lock=useRef(false)
  const key=useRef(crypto.randomUUID())
  const wallet=provider!=="Cash"
  const check=useWalletCheck(wallet,ref)
  const selected=state?.items.find(i=>i.name===item)
  const total=Number(selected?.price||0)*qty
  async function load(){
    try{setState(await call<State>("state",{activity}))}
    catch(e){setState(undefined);setError(String(e))}
  }
  useEffect(()=>{void load()},[activity])
  async function run(method:string,args:object){
    if(lock.current)return
    if(method==="sell"&&!confirm(wallet&&!('review' in args)?"إرسال طلب اعتماد الحوالة؟":"تأكيد التحصيل مرة واحدة؟"))return
    lock.current=true;setBusy(true);setError("")
    try{
      if(method==="sell")await ensureUnlocked()
      const data=await call<Result>(method,method==="prepare_admission"?{}:{activity,...args})
      setResult(data);setItem("");setQty(1);setRef("");key.current=crypto.randomUUID()
    }catch(e){setError(String(e))}
    finally{await load();lock.current=false;setBusy(false)}
  }
  async function shift(){
    if(lock.current||!state?.personal)return
    const session=state.ownShift
    const counted=session?prompt("أدخل النقد المعدود فعليًا بالريال اليمني"):""
    if(counted===null)return
    if(session&&!/^[0-9]{1,12}$/.test(counted)){setError("أدخل النقد المعدود بالأرقام");return}
    if(!confirm(session?"تأكيد إغلاق ورديتك بمبلغ "+counted+" ريال؟":"فتح وردية "+title+" برصيد افتتاحي صفر؟"))return
    lock.current=true;setBusy(true);setError("");setResult(undefined)
    try{
      await ensureUnlocked()
      await call("personal_shift",{activity,action:session?"close":"open",session:session||"",counted})
      setItem("");setRef("");setQty(1)
    }catch(e){setError(String(e))}
    finally{await load();lock.current=false;setBusy(false)}
  }
  const ready=state?.ready&&!!state.session&&!busy
  return <main dir="rtl" className="mx-auto max-w-2xl space-y-4 p-5 text-sm">
    <header className="flex items-center justify-between print:hidden"><h1 className="text-xl font-semibold">{title}</h1>
      <button disabled={busy} className="underline" onClick={()=>{setError("");void load()}}>تحديث</button></header>
    {error&&<div className="rounded-lg bg-red-50 p-3 text-red-900" role="alert">{error}</div>}
    {result&&<section className="rounded-xl border bg-white p-4">
      <strong>{result.prepared?"تم تجهيز المجلس والتذاكر":result.pending?"بانتظار الاعتماد المالي":result.order?"تم التحصيل":"حُفظ القرار"} {result.order}</strong>
      {result.order && !result.pending && !result.prepared && <><SaleInvoice order={result.order}/><SlipButton key={result.order} order={result.order}/></>}
      {result.tickets?.map(t=><div key={t.ticket} className="break-inside-avoid border-b p-3 text-center">
        <img className="mx-auto mb-2 w-20" src="/assets/kamra/images/sarawat-statement-logo.png" alt="السروات بارك"/>مجلس {t.hall} · {state?.day}<img className="mx-auto w-48" src={t.qr_image} alt="تذكرة دخول فردية"/>{t.ticket.slice(0,12)}</div>)}
      {result.tickets?.length?<button className={btn+" print:hidden"} onClick={()=>window.print()}>طباعة التذاكر</button>:null}
    </section>}
    <section className="space-y-3 rounded-xl border bg-white p-4 print:hidden">
      <p>{state?.day} · {activity==="admission"?"صندوق الاستقبال":"صندوق المنفذ"} {state?.cashier} {state?.session}</p>
      {state?.personal&&<button type="button" className={btn} disabled={busy} onClick={shift}>{state.ownShift?"عدّ النقد وإغلاق ورديتي":"فتح ورديتي"}</button>}
      {state?.setup && <div className="space-y-1 rounded-lg bg-stone-50 p-3 text-sm">
        <strong>جاهزية {title} · فحص المالك</strong>
        <p>أصناف متاحة {state.setup.menu} · مرتبطة بنظام ERPNext {state.setup.linked} · بسعر مطابق {state.setup.priced}</p>
        <p>حساب النقد {state.setup.cash?"موجود":"غير متاح"} · أجهزة مفعّلة {state.setup.terminals} · ورديات مفتوحة {state.setup.open}</p>
        {!state.setup.priced && <p>راجع قائمة الأصناف وأسعار البيع بالريال اليمني وربطها بالمنفذ. تحقق من رصيد المخزون قبل البيع.</p>}
        <p>يبيع المحصّل من حسابه ووردية المنفذ المخصصة له.</p>
      </div>}
      {state?.notice&&<div className="rounded-lg bg-amber-50 p-3">{state.notice}</div>}
      {state?.admin&&activity==="admission"&&!state.items.length&&<button className={btn} disabled={busy}
        onClick={()=>run("prepare_admission",{})}>تجهيز وحدة 705 وتذكرتي المجلسين</button>}
      {state?.admin&&<p>معاينة إدارية فقط. التحصيل من حساب الموظف وورديته.</p>}
      {activity==="admission"&&<p>للإيجار الكامل استخدم حجز الاستقبال. التذاكر لدخول الأفراد في يوم العمل فقط.</p>}
      {retail&&state&&<section className="space-y-2">
        <label className="block font-semibold" htmlFor="product-search">بحث بالاسم أو الكود أو الباركود</label>
        <div className="flex items-center gap-2">
          <input id="product-search" type="search" dir="auto" autoComplete="off" placeholder="اكتب هنا أو امسح الباركود"
            className={field+" min-w-0"} disabled={busy} value={query} onChange={e=>search(e.target.value)}
            onKeyDown={e=>{if(e.key==="Enter")e.preventDefault()}} />
          {query&&<button type="button" disabled={busy} onClick={()=>search("")} className="underline">مسح</button>}
        </div>
        <p role="status">{visible?.length ? `النتائج ${visible.length} من ${state.items.length}` : "لا توجد أصناف مطابقة"}</p>
      </section>}
      <div className="grid grid-cols-2 gap-2">{visible?.map(i=><button type="button" key={i.name} disabled={!!i.blocked||busy}
        className={"rounded-xl border p-3 text-start "+(item===i.name?"border-emerald-900 bg-emerald-50":"")}
        onClick={()=>setItem(i.name)}>{i.item_name}
        {retail&&<span className="block break-words text-xs text-slate-600">الكود <bdi>{i.item_code||"غير متوفر"}</bdi></span>}
        <strong className="block">{price(i.price)}</strong>
        {i.blocked&&<span className="text-red-800">{i.blocked}</span>}</button>)}</div>
      <label className="block">العدد<input type="number" className={field} value={qty||""} min={1} max={100} onChange={e=>setQty(Number(e.target.value))}/></label>
      <div className="flex flex-wrap gap-2">{["Cash",...Object.keys(walletNames)].map(p=><button key={p}
        className={"rounded-lg border px-3 py-2 "+(p===provider?"border-emerald-900 bg-emerald-50":"")}
        onClick={()=>{setRef("");setProvider(p)}}>{walletNames[p]||"نقداً"}</button>)}</div>
      {wallet&&<><label className="block">رقم الحوالة<input dir="ltr" value={ref} autoComplete="off" className={field}
        placeholder="رقم العملية كما يظهر لدى المزود" onChange={e=>setRef(e.target.value)}/></label>{check.feedback}</>}
      <div className="flex items-center justify-between"><strong>{price(total)}</strong>
      <button className={btn} disabled={!ready||!selected||!!selected.blocked||!Number.isInteger(qty)||qty<1||qty>100||check.blocked||
        (wallet&&!state?.providers.includes(provider))}
        onClick={()=>run("sell",{session:state?.session,item,qty,expected:String(total),provider,reference:ref.trim(),request_id:key.current})}>
        {wallet?"إرسال للاعتماد":"تحصيل نقدي"}</button></div>
    </section>
    {state?.rows.map(r=><section key={r.name} className="space-y-2 rounded-xl border bg-white p-4 print:hidden">
      <strong>{r.item_name} × {r.qty} · {price(r.amount)}</strong>
      <p>{walletNames[r.provider]} · {r.reference} · {r.business_date} · {r.collector}</p>
      <p>{r.status==="Approved"?"معتمدة":"بانتظار الاعتماد"}</p>
      {r.status==="Pending"&&state.reviewer&&!r.own&&["Approved","Rejected"].map(decision=>
        <button key={decision} className={btn+" mx-1"} disabled={busy} onClick={()=>{
          const reason=prompt(decision==="Approved"?"أدخل سبب الاعتماد بعد مطابقة كشف المحفظة":"سبب الرفض")
          if(reason)void run("decide",{review:r.name,reason,decision})
        }}>{decision==="Approved"?"اعتماد":"رفض"}</button>)}
      {r.status==="Approved"&&r.own&&<ApprovedWallet id={r.name} reference={r.reference}>{blocked=>
        <button className={btn} disabled={blocked||!ready||r.business_date!==state.day}
          onClick={()=>run("sell",{session:state.session,review:r.name,request_id:key.current})}>تحصيل الحوالة المعتمدة</button>}</ApprovedWallet>}
    </section>)}
    {state?.personal ? null : activity === "admission"
      ? <Link to="/" className="block underline print:hidden">العودة إلى الاستقبال</Link>
      : <Link to="/pos" className="block underline print:hidden">نقاط البيع</Link>}
  </main>
}
