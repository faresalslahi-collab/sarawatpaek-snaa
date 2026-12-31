import {useEffect, useRef, useState} from "react"
import {Link} from "react-router-dom"
import {frappeFetch} from "../lib/api"

export type Advice={online:boolean;answer:string;checks?:string[];actions?:{code:string;step:string}[]}
type Provider={configured:boolean;model:string;error?:string}
const paths:Record<string,[string,string]>={
  custody:["/cashier/custody","مراجعة العهد"],transfers:["/assistant?view=transfers","مطابقة الحوالات"],
  invoices:["/assistant?view=invoices","الغرف والفواتير"],allowances:["/allowances","طلبات الخصم"],
  audit:["/assistant?view=audit","فحص التسوية"],advances:["/assistant?view=advances","المقدمات"],
  report:["/assistant?view=report","التقارير"]
}
export async function financeAI<T>(method:"status"|"connect"|"assist",payload:Record<string,unknown>){
  const res=await frappeFetch<{message:T}>("/api/method/kamra.sarawat_finance_ai."+method,
    {method:"POST",cache:"no-store",redirect:"error",body:JSON.stringify(payload)})
  return res.message
}

export function ProviderPanel({property,ready}:{property:string;ready:(active:boolean)=>void}){
  const [provider,setProvider]=useState<Provider>()
  const [note,setNote]=useState("")
  const [busy,setBusy]=useState(false)
  const field=useRef<HTMLInputElement>(null)
  const lock=useRef(false)
  useEffect(()=>{
    let live=true
    ready(false)
    financeAI<Provider>("status",{property}).then(p=>{if(live){setProvider(p);ready(p.configured)}})
      .catch(()=>{if(live)setNote("تعذرت قراءة الربط. يلزم الدخول بحساب المالك مباشرة.")})
    function clear(){if(document.hidden && field.current)field.current.value=""}
    document.addEventListener("visibilitychange",clear)
    return ()=>{live=false;document.removeEventListener("visibilitychange",clear)}
  },[property,ready])
  async function verify(save:boolean){
    if(lock.current)return
    const password=save?field.current?.value.trim():""
    if(field.current)field.current.value=""
    if(save&&!password){setNote("أدخل مفتاح مشروع OpenAI في حقل الربط أولًا.");return}
    lock.current=true;setBusy(true);setNote("")
    try{
      const r=await financeAI<{ok:boolean;note:string}>("connect",{property,save:save?1:0,password})
      setNote(r.note)
      if(r.ok){
        const p=await financeAI<Provider>("status",{property})
        setProvider(p);ready(p.configured)
      }
    }catch{setNote("تعذر تأكيد الاتصال. حدّث الصفحة للتحقق من الإعداد قبل إعادة المحاولة.")}
    finally{setBusy(false);lock.current=false}
  }
  return <details className="rounded-lg border bg-zinc-50 p-3 text-sm" onToggle={e=>{if(!e.currentTarget.open&&field.current)field.current.value=""}}>
    <summary className="cursor-pointer font-semibold">ربط OpenAI · {provider?.configured?"مفتاح متاح":provider?"إعداد الاتصال":"التحقق من الصلاحية"}</summary>
    <p className="my-2">للمالك فقط. الفحص يرسل سؤالًا تجريبيًا بلا سجلات الفندق وقد يستهلك رصيدًا. لا تضع أي مفتاح في المحادثة.</p>
    {provider?.configured&&<button type="button" className="rounded-lg border bg-white p-2" disabled={busy} onClick={()=>void verify(false)}>اختبار الاتصال · {provider.model}</button>}
    {provider&&<div className="my-2 flex flex-wrap gap-2">
      <input ref={field} type="password" autoComplete="off" spellCheck={false} maxLength={493} dir="ltr" aria-label="مفتاح مشروع OpenAI" placeholder="OpenAI project key" disabled={busy} className="min-w-0 flex-1 rounded-lg border p-2"/>
      <button type="button" disabled={busy} className="rounded-lg bg-emerald-900 px-3 py-2 text-white" onClick={()=>void verify(true)}>اختبار وحفظ مفتاح المالك</button>
    </div>}
    <p className="text-xs">يُحفظ المفتاح الخاص مشفرًا بعد نجاح اختبار gpt-4.1-mini ويحل محل مفتاح المالك السابق فقط. لا يغيّر إعدادات الفندق العامة.</p>
    <p role="status" className="font-medium">{busy?"جارٍ اختبار الاتصال…":note||provider?.error}</p>
  </details>
}

export function RoleChecks({result,preview}:{result:Advice;preview:()=>void}){
  return <div className="space-y-2 text-sm">
    <strong>{result.online?"فهم الطلب عبر OpenAI · الأرقام من كامرا":"التحليل المحلي"}</strong>
    {result.checks?.length?<details className="rounded-lg bg-sky-50 p-3" open={result.checks.some(x=>/راجع|تعذر|لم تثبت|مخالفة/.test(x))}><summary className="cursor-pointer font-semibold">تدقيق المنشأة بالكامل</summary>
      {result.checks.map((x,i)=><p key={i}>{x}</p>)}</details>:null}
    {result.actions?.length?<div className="rounded-lg border p-3"><strong>المساعد التنفيذي · للمراجعة قبل اعتمادك</strong>
      {result.actions.map(a=><div key={a.code} className="mt-2 flex flex-wrap justify-between gap-2 border-t pt-2">
        <span>{a.step}</span>{a.code==="close"?<button type="button" className="underline" onClick={preview}>معاينة الإقفال فقط</button>:
        Object.prototype.hasOwnProperty.call(paths,a.code)&&<Link className="font-semibold text-emerald-900 underline" to={paths[a.code][0]}>{paths[a.code][1]}</Link>}</div>)}
      <p className="mt-2 text-xs">لم تُنفّذ حركة مالية. بعد اعتمادك راجع المستند في قائمة المتابعة.</p>
    </div>:null}

  </div>
}
