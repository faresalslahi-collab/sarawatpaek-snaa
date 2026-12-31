import {NamePhotos} from "./NamePhotos"
import {PhotoSuggestions} from "./PhotoSuggestions"
import {ShoppingBag, LogOut, RefreshCw, List, LayoutGrid, ScanBarcode, ImageIcon, ShoppingCart} from "lucide-react"
import {RetailPhoto} from "./RetailPhoto"
import "./retail.css"
import { RetailTools, Lock, type Tools } from "./RetailTools"
import { matchesProduct, scanProduct } from "../lib/productSearch"
import { SaleInvoice } from "./SarawatInvoice"
import { SlipButton } from "./SarawatPaymentSlip"
import { useEffect, useState, useRef } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { officialSite, walletNames } from "../lib/officialWallets"
import { useWalletCheck, OutletLookup, ApprovedWallet } from "./WalletCheck"

type Ticket = { ticket:string; hall:string; qr_image:string }
type State = {tools?:Tools;totals?:{bills:number;net:number;expected:number;cash:number};personal?:boolean;ownShift?:string;setup?:{menu:number;linked:number;priced:number;terminals:number;cash:boolean;open:number};day:string;admin:boolean; reviewer:boolean;ready:boolean;session?:string;cashier?:string;notice?:string
  items:{name:string;item_name:string;price:number;item_code?:string;barcodes?:string[];unit?:string;image?:string;available_qty?:number;blocked?:string}[];providers:string[]
  rows:{summary?:string;name:string;own:boolean;status:string;collector:string;item_name:string;qty:number;amount:number;reference:string;provider:string;business_date:string}[] }
type Result = {message?:string;pending?:boolean;order?:string;tickets?:Ticket[];prepared?:boolean}
async function call<T>(method:string,args:object) {
  const r=await frappeFetch<{message:T}>("/api/method/kamra_erpnext_integration.official_counters."+method,
    {method:"POST",body:JSON.stringify(args),cache:"no-store"})
  return r.message
}
const btn="rounded-lg bg-emerald-900 text-white px-4 py-2 disabled:opacity-40 disabled:cursor-not-allowed"
const field="block mt-1 w-full rounded-lg border p-2 bg-white"
const price=(n:number)=>Number(n).toLocaleString("en-US")+" ريال"
type CounterProps={title:string;activity:string;staff?:string;logout?:()=>void}
export function CounterSale({title,activity,staff,logout}:CounterProps) {
  if(!officialSite) return <OutletLookup title={title}/>
  return <Counter staff={staff} logout={logout} key={activity} title={title} activity={activity}/>
}
function Counter({title,activity,staff,logout}:CounterProps){
  const {ensureUnlocked}=useCashierAuth()
  const [state,setState]=useState<State>()
  const [error,setError]=useState("")
  const [result,setResult]=useState<Result>()
  const [item,setItem]=useState("")
  const retail=activity==="grocery"||activity==="shisha"
  const [query,setQuery]=useState("")
  const [table,setTable]=useState(false)
  const [discount,setDiscount]=useState(0)
  const [partial,setPartial]=useState(0)
  const [missingOnly,filterMissing]=useState(false)
  const [stockOnly,setStockOnly]=useState(false)
  const [cart,setCart]=useState<Map<string,number>>(new Map())
  const [category,setCategory]=useState("")
  const [target,setTarget]=useState("")
  const [stay,setStay]=useState("")
  const [receipt,setReceipt]=useState("")
  const [hint,setHint]=useState("")
  const input=useRef<HTMLInputElement>(null)
  const products=state?.items||[]
  type Product=State["items"][number]
  const categoryOf=(p:Product)=>productGroup(p.item_name,activity)
  const groups=Array.from(new Set(products.map(categoryOf)))
  const visible=retail ? products.filter(i=>(!state?.setup||!missingOnly||!i.image)&&(!stockOnly||Number(i.available_qty)>0)&&matchesProduct(i,query)&&(!category||categoryOf(i)===category)) : products
  const lines=products.filter(p=>cart.has(p.name)).map(p=>({...p,qty:cart.get(p.name)!}))
  const short=lines.some(p=>activity==="grocery"&&Number(p.available_qty||0)<p.qty)
  function change(p:Product,delta:number){
    if(delta<0&&cart.size===1&&cart.get(p.name)===-delta){restore(new Map());return}
    if(provider==="Advance"&&receipt){setReceipt("")}
    setDiscount(0);setPartial(0)
    setCart(old=>{
      const next=new Map(old), n=(old.get(p.name)||0)+delta
      if(n<=0) next.delete(p.name)
      else next.set(p.name,Math.min(n,100))
      return next
    })
    setResult(undefined)
    setHint(delta>0?p.item_name+" · الحد الأعلى 100 لكل صنف":"")
    if(delta>0){setQuery("");input.current?.focus({preventScroll:true})}
  }
  function scan(){
    const found=scanProduct(products,query)
    if(found) change(found,1)
    else {setHint("لم يتطابق الكود مع صنف واحد. اختر الصنف من القائمة.");input.current?.select()}
  }
  const [qty,setQty]=useState(1)
  const [provider,setProvider]=useState("Cash")
  const [ref,setRef]=useState("")
  const [busy,setBusy]=useState(false)
  const lock=useRef(false)
  const key=useRef(crypto.randomUUID())
  const account=["Room","Credit","Advance"].includes(provider)
  const wallet=!account&&provider!=="Cash"
  const check=useWalletCheck(wallet,ref)
  const selected=state?.items.find(i=>i.name===item)
  const gross=retail?lines.reduce((sum,p)=>sum+Number(p.price)*p.qty,0):Number(selected?.price||0)*qty
  const total=gross-discount
  function restore(next:Map<string,number>){
    setCart(next);setReceipt("");setTarget("");setStay("");setRef("");setProvider("Cash");setDiscount(0);setPartial(0);setQuery("");setResult(undefined)
    setHint(Array.from(next.keys()).some(k=>!products.some(p=>p.name===k))?"صنف لم يعد متاحًا. راجع السلة قبل البيع.":"")
  }
  async function load(){
    try{setState(await call<State>("state",{activity}))}
    catch(e){setState(undefined);setError(String(e))}
  }
  useEffect(()=>{void load()},[activity])
  async function run(method:string,args:object){
    if(lock.current)return
    if(method==="sell"&&!confirm(partial&&!("review" in args)?"قبض "+price(partial)+" نقدًا والباقي "+price(total-partial)+" على "+target+"؟":account&&!("review" in args)?("تأكيد "+({Room:"التحميل على الغرفة",Credit:"البيع الآجل للعميل",Advance:"استخدام رصيد العميل"}[provider])+" "+target+" بمبلغ "+price(total)+" دون تحصيل جديد؟"):wallet&&!('review' in args)?"إرسال طلب اعتماد الحوالة؟":"تأكيد التحصيل مرة واحدة؟"))return
    lock.current=true;setBusy(true);setError("")
    try{
      if(method==="sell")await ensureUnlocked()
      const data=await call<Result>(method,method==="prepare_admission"?{}:{activity,...args})
      if(method==="sell"&&!("review" in args)){setDiscount(0);setPartial(0);setCart(new Map());setHint("");setTarget("");setStay("");setReceipt("");setProvider("Cash");setQuery("")}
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
  if(state?.tools?.locked)return <Lock activity={activity} refresh={()=>void load()}/>
  const policy=state?.tools?.policy
  const ready=state?.ready&&!!state.session&&!busy&&(!retail||navigator.onLine)
  const invalid=discount<0||partial<0||!Number.isInteger(discount)||!Number.isInteger(partial)||discount*100>gross*(policy?.discount_cap||0)||partial>=total||(provider==="Credit"&&!policy?.credit)
  return <main dir="rtl" className={retail?"market text-sm":"mx-auto max-w-2xl space-y-4 p-5 text-sm"}>
    {retail?<header className="market-head print:hidden">
      <ShoppingBag className="market-logo" size={36}/><strong>{title}</strong>
      <span>{state?.day} · {state?.cashier}</span>
      {state?.personal&&<button className="market-shift" disabled={busy} onClick={shift}>{state.ownShift?"عدّ النقد وإغلاق ورديتي":"فتح ورديتي"}</button>}
      <button aria-label="تحديث" title="تحديث" disabled={busy} onClick={()=>{setError("");void load()}}><RefreshCw size={17}/></button>
      <b className="ms-auto">{staff}</b>
      {logout&&<button title="تسجيل الخروج" aria-label="تسجيل الخروج" onClick={logout}><LogOut size={18}/></button>}
    </header>:<header className="flex items-center justify-between print:hidden"><h1 className="text-xl font-semibold">{title}</h1>
      <button disabled={busy} className="underline" onClick={()=>{setError("");void load()}}>تحديث</button></header>}
    {error&&<div className="rounded-lg bg-red-50 p-3 text-red-900" role="alert">{error}</div>}
    {result&&<section className="rounded-xl border bg-white p-4">
      <strong>{result.message?result.message:result.prepared?"تم تجهيز المجلس والتذاكر":result.pending?"بانتظار الاعتماد المالي":result.order?"تم التحصيل":"حُفظ القرار"} {result.order}</strong>
      {result.order && !result.message && !result.pending && !result.prepared && <><SaleInvoice order={result.order} thermal={retail}/><SlipButton key={result.order} order={result.order}/></>}
      {result.tickets?.map(t=><div key={t.ticket} className="break-inside-avoid border-b p-3 text-center">
        <img className="mx-auto mb-2 w-20" src="/assets/kamra/images/sarawat-statement-logo.png" alt="السروات بارك"/>مجلس {t.hall} · {state?.day}<img className="mx-auto w-48" src={t.qr_image} alt="تذكرة دخول فردية"/>{t.ticket.slice(0,12)}</div>)}
      {result.tickets?.length?<button className={btn+" print:hidden"} onClick={()=>window.print()}>طباعة التذاكر</button>:null}
    </section>}
    <section className="space-y-3 rounded-xl border bg-white p-4 print:hidden">
      {!retail&&<div className="flex flex-wrap items-center justify-between gap-2"><p>{state?.day} · {activity==="admission"?"صندوق الاستقبال":"صندوق المنفذ"} {state?.cashier} {state?.session}</p>
      {state?.personal&&<button type="button" className={btn} disabled={busy} onClick={shift}>{state.ownShift?"عدّ النقد وإغلاق ورديتي":"فتح ورديتي"}</button>}
      </div>}
      {state?.setup && <div className="space-y-1 rounded-lg bg-stone-50 p-3 text-sm">
        <strong>جاهزية {title} · فحص المالك</strong>
        {activity==="grocery"&&<div className="flex flex-wrap items-center gap-2">
          <button className="rounded-lg border bg-white px-3 py-2 aria-pressed:bg-blue-100" aria-pressed={missingOnly}
            onClick={()=>{setQuery("");setCategory("");setStockOnly(false);filterMissing(!missingOnly)}}>
            {missingOnly?"عرض جميع الأصناف":"الأصناف بدون صور · "+products.filter(i=>!i.image).length}
          </button>
          <NamePhotos items={visible} refresh={()=>void load()}/>
        </div>}
        <PhotoSuggestions activity={activity} items={visible} refresh={()=>void load()}/>
        <p>أصناف متاحة {state.setup.menu} · مرتبطة بنظام ERPNext {state.setup.linked} · بسعر مطابق {state.setup.priced}</p>
        <p>حساب النقد {state.setup.cash?"موجود":"غير متاح"} · أجهزة مفعّلة {state.setup.terminals} · ورديات مفتوحة {state.setup.open}</p>
        {!state.setup.priced && <p>راجع قائمة الأصناف وأسعار البيع بالريال اليمني وربطها بالمنفذ. تحقق من رصيد المخزون قبل البيع.</p>}
        <p>يبيع المحصّل من حسابه ووردية المنفذ المخصصة له.</p>
      </div>}
      {state?.notice&&(!retail||!state.notice.includes("يمكنك تجربة السلة دون بيع"))&&<div className="rounded-lg bg-amber-50 p-1.5">{state.notice}</div>}
      {state?.admin&&activity==="admission"&&!state.items.length&&<button className={btn} disabled={busy}
        onClick={()=>run("prepare_admission",{})}>تجهيز وحدة 705 وتذكرتي المجلسين</button>}
      {state?.admin&&<p>معاينة إدارية فقط. التحصيل من حساب الموظف وورديته.</p>}
      {activity==="admission"&&<p>للإيجار الكامل استخدم حجز الاستقبال. التذاكر لدخول الأفراد في يوم العمل فقط.</p>}
      {retail&&state?<div className="market-layout">
        <section className="market-products min-w-0">
          <div className="flex items-center gap-2">
            <ScanBarcode className="text-blue-700" size={21}/><input ref={input} autoFocus id="product-search" type="search" dir="auto" autoComplete="off"
              aria-label="بحث بالاسم أو الكود أو الباركود" placeholder="بحث بالاسم أو الكود أو امسح الباركود ثم Enter"
              className="min-w-0 grow rounded-lg border border-emerald-800 p-3" disabled={busy} value={query}
              onChange={e=>{setQuery(e.target.value);setCategory("");setHint("")}}
              onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();if(!e.repeat)scan()}}}/>
            <button className="rounded-lg border p-2" onClick={()=>setTable(!table)} title={table?"بطاقات":"جدول"} aria-label={table?"بطاقات":"جدول"}>{table?<LayoutGrid size={18}/>:<List size={18}/>}</button>
            {activity==="grocery"&&<button aria-pressed={stockOnly} className="rounded-lg border p-2" onClick={()=>setStockOnly(!stockOnly)}>{stockOnly?"كل الكميات":"المتوفر فقط"}</button>}
            <span>{visible.length} / {products.length}</span>
          </div>
          {groups.length>0&&<div className="flex gap-1 overflow-x-auto pb-1">{["",...groups].map(g=>
            <button key={g} aria-pressed={category===g} className={"shrink-0 rounded-full border px-3 py-1.5 "+(category===g?"bg-emerald-900 text-white":"")} onClick={()=>setCategory(g)}>{g||"جميع المنتجات"}</button>)}</div>}
          {(hint||!visible.length)&&<div role="status" className="text-xs text-blue-900">{hint||"لا توجد أصناف مطابقة"}</div>}
          {table?<div className="market-table overflow-auto">
            <table className="w-full text-right text-xs"><thead className="sticky top-0 bg-emerald-50"><tr>{["الصنف","الكود","السعر","المتاح","الوحدة"].map(h=><th className="p-2" key={h}>{h}</th>)}</tr></thead>
            <tbody>{visible.map(p=><tr className="border-b hover:bg-emerald-50" key={p.name}>
              <td><button className="w-full p-2 text-start font-semibold text-emerald-900" disabled={busy} onClick={()=>change(p,1)}>＋ {p.item_name}</button></td>
              <td>{p.item_code}</td><td>{price(p.price)}</td><td><Stock qty={p.available_qty}/></td><td>{p.unit}</td>
            </tr>)}</tbody></table></div>:<div className="market-grid">
            {visible.map(p=><div key={p.name} className="market-card"><button disabled={busy} aria-pressed={cart.has(p.name)} onClick={()=>change(p,1)}>
              <div className="market-picture"><ProductImage name={p.item_name} image={p.image}/></div>
              <strong title={p.item_name}>{p.item_name}</strong>
              <small title={p.item_code}>الكود <bdi>{p.item_code}</bdi></small>
              <b>{price(p.price)}</b>
              {activity==="grocery"&&<Stock qty={p.available_qty}/>}
            </button>
            {state.setup&&p.item_code&&<RetailPhoto activity={activity} product={p} done={()=>{setHint("تم حفظ صورة "+p.item_name);void load()}}/>}</div>)}
          </div>}
        </section>
        <aside className="market-cart">
          <div className="min-h-0 space-y-2 overflow-y-auto pb-2 grow">
          <div className="flex justify-between"><strong className="flex items-center gap-2"><ShoppingCart size={18}/>سلة البيع · {lines.reduce((a,p)=>a+p.qty,0)}</strong>
            {!!cart.size&&<button disabled={busy} onClick={()=>{restore(new Map())}}>تفريغ السلة</button>}</div>
      {state?.personal&&<details><summary className="cursor-pointer font-bold text-emerald-900">ملخص ورديتي</summary>
        {state.totals?<p>فواتير محصلة {state.totals.bills} · صافي التحصيل {price(state.totals.net)} · صافي النقد {price(state.totals.cash)} · العهدة المتوقعة {price(state.totals.expected)}</p>:<p>لا توجد وردية مفتوحة.</p>}</details>}
    {state?.tools&&<RetailTools empty={!cart.size} tools={state.tools} cashier={state.cashier||activity} activity={activity} session={state.session} cart={cart} restore={restore} refresh={()=>void load()} busy={busy}/>}
          <div className="max-h-[28vh] space-y-2 overflow-y-auto">
            {!lines.length&&<p className="py-4 text-center text-stone-600">السلة فارغة · اختر صنفًا أو امسح الباركود</p>}
            {lines.map(p=><div key={p.name} className="rounded-lg bg-white p-2">
              <div className="flex justify-between gap-2"><span>{p.item_name}</span><strong>{price(p.qty*p.price)}</strong></div>
              <div className="mt-1 flex items-center gap-3">
                <button disabled={busy||p.qty===100} className="size-8 rounded border" onClick={()=>change(p,1)}>+</button>
                {p.qty}<button disabled={busy} className="size-8 rounded border" onClick={()=>change(p,-1)}>−</button>
                <small>× {price(p.price)}</small><button className="ms-auto text-red-800" disabled={busy} onClick={()=>change(p,-p.qty)}>حذف</button>
              </div></div>)}
          </div>

          {!!cart.size&&<><div className="grid grid-cols-2 gap-1">{Object.entries({Cash:"نقدًا",...walletNames,Room:"على الغرفة",Credit:"آجل للعميل",Advance:"رصيد دائن"}).map(([k,v])=>
            <button key={k} disabled={busy} aria-pressed={provider===k} className={"rounded-lg border p-2 "+(provider===k?"bg-emerald-900 text-white":"bg-white")}
              onClick={()=>{if(provider===k)return;setPartial(0);setDiscount(0);setProvider(k);setTarget("");setStay("");setReceipt("");setRef("")}}>{v}</button>)}</div>
          {provider==="Cash"&&!!policy?.discount_cap&&<label>خصم بالريال · الحد {policy.discount_cap}%<input className={field} type="number" min="0" max={Math.floor(gross*policy.discount_cap/100)} value={discount||""} onChange={e=>setDiscount(Number(e.target.value))}/></label>}
          {provider==="Credit"&&!!policy?.partial&&<label>المقبوض نقدًا الآن · الباقي آجل {price(total-partial)}<input className={field} type="number" min="0" max={total-1} value={partial||""} onChange={e=>setPartial(Number(e.target.value))}/></label>}
          {wallet&&<><input className={field} placeholder="رقم الحوالة" value={ref} onChange={e=>setRef(e.target.value)}/>{check.feedback}</>}
          {account&&(state.personal?<Picker key={provider} kind={provider} activity={activity} total={total}
            choose={(t,s,r)=>{setTarget(t);setStay(s);setReceipt(r)}}/>:<p>اختيار النزيل والعميل من حساب موظف المنفذ فقط.</p>)}</>}
          </div>
          <div className="sticky bottom-0 z-10 shrink-0 space-y-1 border-t bg-white p-2">
          {short&&<p className="text-xs text-amber-900">الكمية غير كافية في المخزن</p>}
          <div className="flex items-center justify-between gap-1"><strong>الإجمالي · {price(total)}</strong>
          <button className={btn} disabled={!ready||invalid||short||!total||(provider==="Room"&&!stay)||cart.size!==lines.length||check.blocked||(wallet&&!state.providers.includes(provider))||(account&&!target.trim())||(provider==="Advance"&&!receipt.trim())}
            onClick={()=>run("sell",{session:state.session,lines_json:JSON.stringify(lines.map(p=>({menu_item:p.name,qty:p.qty,rate:p.price}))),expected:String(total),provider,reference:ref.trim(),target:target.trim(),receipt:receipt.trim(),stay,partial,discount,request_id:key.current})}>
            {wallet?"إرسال للاعتماد":partial?"تأكيد الدفع الجزئي":account?"تأكيد بدون تحصيل":"تحصيل نقدي"}</button>
          </div></div>
        </aside>
      </div>:<>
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
      </>}
    </section>
    {state?.rows.map(r=><section key={r.name} className="space-y-2 rounded-xl border bg-white p-4 print:hidden">
      <strong>{r.summary||r.item_name+" × "+r.qty} · {price(r.amount)}</strong>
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

function productGroup(name:string,activity:string){
  if(activity==="shisha")return name.startsWith("راس")?"رؤوس":name.startsWith("شيشة")?"شيش":"ملحقات"
  if(/بسكويت|كيك|ش[و]?كلات/.test(name))return "حلويات"
  if(/سجار/.test(name))return "سجائر"
  if(/ماء|حليب/.test(name))return "مياه وحليب"
  if(/عصير/.test(name))return "عصائر"
  return /توصيلة/.test(name)?"ملحقات":"مشروبات"
}
function ProductImage({name,image}:{name:string;image?:string}){
  const [failed,setFailed]=useState("")
  if(image?.startsWith("/files/")&&image!==failed)return <img loading="lazy" src={image} alt={name} onError={()=>setFailed(image)}/>
  return <ImageIcon size={26} aria-label="بدون صورة"/>
}


type Room={guest:string;stay:string;number:string;allowed:number}
type Customer={name:string;title:string;ending?:string}
type Advance={name:string;amount:number}
function Picker({kind,activity,total,choose}:{kind:string;activity:string;total:number;choose:(target:string,stay:string,receipt:string)=>void}){
  const [q,query]=useState("")
  const [rooms,setRooms]=useState<Room[]>([])
  const [customers,setCustomers]=useState<Customer[]>([])
  const [selected,select]=useState<Customer>()
  const [stay,setStay]=useState("")
  const [payments,setPayments]=useState<Advance[]>([])
  const [reference,setReference]=useState("")
  const [message,msg]=useState("")
  const room=kind==="Room"
  useEffect(()=>{
    let active=true
    if(!room&&!selected&&q.trim().length<3){msg("اكتب 3 أحرف أو أرقام على الأقل");return}
    if(selected&&kind==="Credit"){msg("ضمن الحد الائتماني المعتمد فقط");return}
    msg("جارٍ البحث…")
    const id=setTimeout(async()=>{
      try{
        const data=await call<Room[]|Advance[]|Customer[]>("lookup",{activity,kind,query:room?"":q,customer:selected?.name||""})
        if(!active)return
        if(room)setRooms(data as Room[])
        else if(selected)setPayments(data as Advance[])
        else setCustomers(data as Customer[])
        msg(data.length?"":room?"لا توجد غرف مشغولة":selected?"لا يوجد رصيد متاح من سندات غير مخصصة":"لا توجد نتائج")
      }catch{if(active)msg("تعذّر تحميل البيانات. أعد اختيار طريقة البيع.")}
    },room?0:320)
    return ()=>{active=false;clearTimeout(id)}
  },[kind,activity,room,selected,room?"":q])
  useEffect(()=>{setReference("")},[total])
  const found=rooms.filter(r=>matchesProduct({item_name:r.guest||"",item_code:String(r.number)},q))
  const row="w-full rounded-lg border p-2 text-start disabled:opacity-50 "
  return <div className="space-y-1">
    {!selected&&<input className={field} placeholder={room?"بحث برقم الغرفة أو اسم النزيل":"اسم العميل أو الهاتف أو الكود"} value={q}
      onChange={e=>{query(e.target.value);setCustomers([]);setStay("");choose("","","")}}/>}
    {message&&<p role="status">{message}</p>}
    {room?<div className="grid grid-cols-2 gap-1">
      {!message&&!found.length&&"لا توجد غرفة مطابقة"}
      {found.map(r=><button key={r.stay} disabled={!r.allowed} aria-pressed={stay===r.stay} className={row+(stay===r.stay?"bg-emerald-100":"bg-white")}
        onClick={()=>{setStay(r.stay);choose(String(r.number),r.stay,"")}}>
        <b>غرفة {r.number}</b> · {r.guest}{!r.allowed&&" · ممنوع التحميل"}</button>)}
    </div>:selected?<div>
      <button className="underline" onClick={()=>{select(undefined);setReference("");setPayments([]);setCustomers([]);choose("","","")}}>{selected.title} · تغيير</button>
      {payments.length>0&&<><p>الرصيد المتاح {price(payments.reduce((s,x)=>s+Number(x.amount),0))} · اختر سندًا يغطي الفاتورة</p>
        {payments.map(x=><button className={row+(reference===x.name?"bg-emerald-100":"bg-white")} key={x.name} disabled={x.amount<total}
          onClick={()=>{setReference(x.name);choose(selected.name,"",x.name)}}>{x.name} · {price(x.amount)}</button>)}</>}
    </div>:customers.map(c=><button key={c.name} className={row+"bg-white"} onClick={()=>{select(c);choose(c.name,"","")}}>{c.title} · {c.name} {c.ending&&" · …"+c.ending}</button>)}
  </div>
}

function Stock({qty}:{qty?:number}){
  if(qty===undefined)return <span>خدمة</span>
  return <span className={"mx-1 inline-block rounded-lg px-2 py-1 text-xs font-bold "+(qty<=0?"bg-rose-100 text-rose-900":qty<=5?"bg-amber-100 text-amber-950":"bg-emerald-100 text-emerald-900")}>المتاح {qty}</span>
}
