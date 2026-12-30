import {PauseCircle, Files, ReceiptText, Undo2, History, UserPlus, Printer, LockKeyhole} from "lucide-react"
import { useState,useEffect } from "react"
import { frappeFetch } from "../lib/api"
import { SaleInvoice } from "./SarawatInvoice"

export type Policy={credit:number;partial:number;new_customer:number;discount_cap:number;return_cap:number}
export type Tools={policy:Policy;locked:boolean;pin:boolean;opened:string;store:string}
type Order={name:string;business_date:string;creation:string;paid:number;posted_to_folio:number;payment_mode:string;order_total:number;returned:number;collected:number;discount_amount:number;customer_name:string;room:string;notes:string;lines:{item_name:string;qty:number;amount:number}[]}
type History={orders:Order[];shifts:{business_date:string;opened_at:string;closed_at:string;expected_cash:number;counted_cash:number;variance:number}[]}
const money=(n:number)=>Number(n||0).toLocaleString("en-US")+" ريال"
const box="w-full rounded-lg border bg-white px-3 py-2"
const action="rounded-lg bg-emerald-900 px-3 py-2 text-white disabled:opacity-40"
export async function rpc<T>(activity:string,action:string,args:object={}){
  return (await frappeFetch<{message:T}>("/api/method/kamra_erpnext_integration.official_counters.retail_action",{method:"POST",cache:"no-store",body:JSON.stringify({activity,action,...args})})).message
}
export function Controls({activity}:{activity:string}){
  const [p,set]=useState<Policy>()
  const [pin,code]=useState("")
  const [status,msg]=useState("")
  const [busy,wait]=useState(false)
  async function apply(save:boolean){
    wait(true);msg("")
    try{set(await rpc<Policy>(activity,save?"save":"settings",save?{pin,options:JSON.stringify(p)}:{}));if(save)msg("تم حفظ الصلاحيات")}
    catch(e){msg(String(e))}finally{code("");wait(false)}
  }
  return <details className="my-2 rounded-xl bg-stone-50 p-3" onToggle={e=>{if(e.currentTarget.open&&!p)void apply(false);else code("")}}>
    <summary className="cursor-pointer font-semibold">صلاحيات المنفذ والمخزون</summary>
    <a className="my-3 block underline" href={"/kamra/pos/"+activity}>عرض الأصناف والمخزون والصور</a>
    {p&&<fieldset className="space-y-2" disabled={busy}>
    {([["credit","البيع الآجل"],["partial","نقد جزئي والباقي آجل"],["new_customer","إضافة عميل"]] as const).map(([key,label])=>
      <label key={key} className="block"><input type="checkbox" checked={!!p[key]} onChange={e=>set({...p,[key]:Number(e.target.checked)})}/> {label}</label>)}
    {([["discount_cap","أقصى خصم نقدي %"],["return_cap","سقف المرتجعات النقدية للوردية بالريال"]] as const).map(([key,label])=>
      <label className="block" key={key}>{label}<input type="number" min="0" className={box} value={p[key]} onChange={e=>set({...p,[key]:Number(e.target.value)})}/></label>)}
    <small>الصفر يمنع الإجراء. المرتجع لفاتورة نقدية كاملة دون خصم من نفس الوردية.</small>
    <input className={box} type="password" autoComplete="off" placeholder="رمز المالك" value={pin} onChange={e=>code(e.target.value)}/>
    <button disabled={!pin} className={action} onClick={()=>apply(true)}>حفظ صلاحيات المنفذ</button></fieldset>}
    <p role="status">{status}</p>
  </details>
}
export function Lock({activity,refresh}:{activity:string;refresh:()=>void}){
  const [pin,set]=useState(""),[msg,error]=useState("")
  return <div dir="rtl" className="fixed inset-0 z-50 grid place-items-center bg-emerald-950">
    <div className="w-80 space-y-4 rounded-xl bg-white p-6"><h2>الشاشة مقفلة</h2>
    <input className={box} type="password" autoComplete="off" inputMode="numeric" placeholder="رمز الصندوق" value={pin} onChange={e=>set(e.target.value)}/>
    <button className={action} disabled={!pin} onClick={async()=>{try{await rpc(activity,"unlock",{pin});refresh()}catch(e){error(String(e))}finally{set("")}}}>فتح القفل</button><p>{msg}</p></div></div>
}
type Draft={id:string;time:string;lines:[string,number][]}
type Props={activity:string;tools:Tools;session?:string;cart:Map<string,number>;restore:(v:Map<string,number>)=>void;refresh:()=>void;busy:boolean;cashier:string}
export function RetailTools({empty,activity,tools,session,cart,restore,refresh,busy,cashier}:Props&{empty:boolean}){
  const storage="kamra-drafts-"+activity+"-"+cashier
  const [drafts,update]=useState<Draft[]>(()=>{try{return JSON.parse(localStorage.getItem(storage)||"[]")}catch{return []}})
  const [page,open]=useState(""),[data,load]=useState<History>(),[err,error]=useState(""),[query,search]=useState("")
  const [reason,why]=useState(""),[pin,code]=useState(""),[title,setTitle]=useState(""),[phone,setPhone]=useState("")
  const [selected,pick]=useState<Order>(),[waiting,wait]=useState(false)
  const [now,tick]=useState(Date.now()),[online,connected]=useState(navigator.onLine)
  useEffect(()=>{const id=setInterval(()=>{tick(Date.now());connected(navigator.onLine)},5000);return ()=>clearInterval(id)},[])
  const minutes=Math.max(0,Math.floor((now-Date.parse(tools.opened.split(".")[0].replace(" ","T")+"+03:00"))/60000))
  function save(next:Draft[]){
    try{localStorage.setItem(storage,JSON.stringify(next));update(next);return true}
    catch{error("تعذر حفظ المسودة على هذا الجهاز");return false}
  }
  async function show(p:string){
    open(p);error("");search("");pick(undefined);code("");why("");load(undefined)
    if(["سجل الفواتير","المرتجعات","سجل الورديات"].includes(p)){
      wait(true)
      try{load(await rpc<History>(activity,"history"))}catch(e){error(String(e))}finally{wait(false)}
    }
  }
  async function send(type:string){
    if(waiting||busy)return
    if(type!=="lock"&&!confirm(type==="return"?"رد كامل الفاتورة نقدًا وإرجاع البضاعة؟":"إنشاء العميل في ERPNext؟"))return
    wait(true);error("")
    try{
      const r=await rpc<{name:string}>(activity,type,{session:session||"",order:selected?.name||"",reason,pin,title,phone})
      open("");setTitle("");setPhone("");pick(undefined);refresh()
      if(type!=="lock")alert("تم الحفظ · "+r.name)
    }catch(e){error(String(e))}finally{code("");wait(false)}
  }
  return <>
  <div className={empty?"market-tools":"market-tools compact"}>
    <span className={online?"text-emerald-800":"text-red-800"}>{online?"● متصل":"غير متصل"} · {tools.store||"خدمات"} {tools.opened&&" · "+Math.floor(minutes/60)+" س "+minutes%60+" د"}</span>
    <button className="rounded-lg bg-amber-100 px-3 py-2" disabled={!cart.size||busy||drafts.length>=20} onClick={()=>{
      if(save([{id:crypto.randomUUID(),time:new Date().toLocaleString("ar"),lines:Array.from(cart)},...drafts]))restore(new Map())
    }} title="تعليق السلة" aria-label="تعليق السلة"><PauseCircle/><span>تعليق السلة</span></button>
    {["المسودات","سجل الفواتير","المرتجعات","سجل الورديات","عميل جديد","الطابعة"].map((p,i)=>
      <button title={p} aria-label={p+(i===0?" ("+drafts.length+")":"")} key={p} disabled={busy||waiting} className="rounded-lg border px-2 py-2" onClick={()=>show(p)}>{[<Files/>,<ReceiptText/>,<Undo2/>,<History/>,<UserPlus/>,<Printer/>][i]}<span>{p}{p==="المسودات"?" ("+drafts.length+")":""}</span></button>)}
    <button disabled={busy||waiting} className={action} onClick={()=>tools.pin?send("lock"):error("اضبط رمز الصندوق أولًا أو استخدم تسجيل الخروج")} title="قفل الشاشة" aria-label="قفل الشاشة"><LockKeyhole/><span>قفل الشاشة</span></button>
    {!page&&err&&<span role="alert">{err}</span>}
  </div>
  {page&&<div dir="rtl" role="dialog" aria-label={page} className="fixed inset-0 z-40 grid place-items-center bg-black/40 p-3 print:hidden">
    <section className="max-h-[88dvh] w-full max-w-2xl space-y-3 overflow-auto rounded-2xl bg-white p-5 shadow-xl">
      <header className="flex justify-between"><strong>{page}</strong><button className="underline" disabled={waiting} onClick={()=>show("")}>إغلاق</button></header>
      {waiting&&<p>جارٍ التحميل…</p>}{err&&<p role="alert" className="text-red-800">{err}</p>}
      {page==="الطابعة"&&<p>اختر الطابعة الحرارية ومقاس 80 مم من نافذة الطباعة بعد عرض الفاتورة. يمكنك إعادة الطباعة من سجل الفواتير. اتصال الطابعة غير قابل للفحص من المتصفح.</p>}
      {page==="المسودات"&&<><p>تُحفظ السلة فقط على هذا الجهاز. تُراجع الأسعار والكمية عند الاستعادة. أعد اختيار طريقة الدفع.</p>
        {!drafts.length&&<p>لا توجد مسودات</p>}
        {drafts.map(d=><div className="flex items-center justify-between rounded-lg border p-2" key={d.id}>
          {d.time} · {d.lines.length} صنف
          <button disabled={!!cart.size} className={action} onClick={()=>{if(save(drafts.filter(x=>x!==d))){restore(new Map(d.lines));open("")}}}>استعادة</button>
          <button onClick={()=>{if(confirm("حذف المسودة المحلية؟"))save(drafts.filter(x=>x!==d))}}>حذف</button></div>)}
          {!!cart.size&&<p>علّق السلة الحالية قبل الاستعادة.</p>}</>}
      {page==="عميل جديد"&&<>
        <input className={box} placeholder="اسم العميل" value={title} onChange={e=>setTitle(e.target.value)}/>
        <input className={box} placeholder="رقم الهاتف" value={phone} onChange={e=>setPhone(e.target.value)}/>
        <p>إنشاء العميل لا يمنحه حدًا ائتمانيًا. يتطلب وردية وصلاحية من المالك.</p>
        <button className={action} disabled={waiting||!session||!tools.policy.new_customer||!phone||!title} onClick={()=>send("customer")}>إضافة العميل</button></>}
      {page==="سجل الورديات"&&data&&<>{!data.shifts.length&&"لا توجد ورديات سابقة"}
        {data.shifts.map((s,i)=><div key={i} className="rounded-lg border p-3">{s.business_date} · {s.opened_at} ← {s.closed_at||"مفتوحة"}
          <p>المتوقع {money(s.expected_cash)} {s.closed_at&&" · المعدود "+money(s.counted_cash)+" · الفرق "+money(s.variance)}</p></div>)}</>}
      {page==="المرتجعات"&&<p>مرتجع نقدي كامل لفاتورة دون خصم من ورديتك الحالية فقط. سقف الوردية {money(tools.policy.return_cap)}</p>}
      {data&&page!=="سجل الورديات"&&<>
        <input className={box} placeholder="بحث في آخر 100 فاتورة برقم الطلب أو العميل أو الغرفة" value={query} onChange={e=>search(e.target.value)}/>
        {!data.orders.length&&<p>لا توجد فواتير</p>}
        {data.orders.filter(x=>[x.name,x.customer_name,x.room].join(" ").toLowerCase().includes(query.toLowerCase())).map(x=>
          <details key={x.name} className="rounded-lg border p-3">
            <summary className="cursor-pointer">{x.name} · {money(x.order_total)} · {x.returned?"مرتجعة":x.paid?(x.payment_mode==="Cash"?"نقد":"حوالة"):x.posted_to_folio?"غرفة":x.notes==="Retail:Advance"?"رصيد دائن":"آجل"}</summary>
            <p>{x.creation} {x.room||x.customer_name}</p>
            {x.lines.map((l,i)=><p key={i}>{l.item_name} × {l.qty} · {money(l.amount)}</p>)}
            <p>خصم {money(x.discount_amount)} · تحصيل المنفذ {money(x.collected)} · مرتجع {money(x.returned)}</p>
            {!!x.paid&&<SaleInvoice order={x.name} thermal/>}
            {page==="المرتجعات"&&x.payment_mode==="Cash"&&!x.returned&&!x.discount_amount&&<button className={action} disabled={!session||!tools.policy.return_cap} onClick={()=>{pick(x);code("");why("")}}>طلب إرجاع</button>}
          </details>)}
        {selected&&<><strong>{selected.name} · {money(selected.order_total)}</strong><input className={box} placeholder="سبب الإرجاع" value={reason} onChange={e=>why(e.target.value)}/>
          <input className={box} type="password" autoComplete="off" placeholder="رمز الصندوق" value={pin} onChange={e=>code(e.target.value)}/>
          <button className={action} disabled={waiting||!pin||reason.trim().length<4} onClick={()=>send("return")}>تأكيد المرتجع النقدي</button></>}
      </>}
    </section>
  </div>}
  </>
}
