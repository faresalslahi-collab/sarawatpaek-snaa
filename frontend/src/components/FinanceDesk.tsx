import {useState,useEffect,useRef} from "react"
import {Link} from "react-router-dom"
import {frappeFetch} from "../lib/api"
import OwnerCustody from "./OwnerCustody"

type Item={group:string;title:string;ref:string;why:string;step:string;action:string;rank:number}
type Scan={day:string;stamp:string;previous:string;items:Item[];errors:string[]
  evidence:{day:string;who:string;label:string;ref:string;voucher:string}[]
  summary:{total?:Record<string,number>;revenue:number;explanation:string[];audit:string[];review:boolean}}
const format=(n:number|undefined)=>n==null?"غير متاح":Number(n).toLocaleString("en-US")
const labels:Record<string,string>={Cash:"نقد",JIB:"جيب",KURAIMI:"الكريمي",ONE_CASH:"ون كاش",other:"أخرى"}
const links:Record<string,string>={transfers:"الحوالات",invoices:"الفواتير",audit:"التدقيق",report:"التقارير",allowances:"طلبات الخصم"}
const button="rounded-lg border bg-white px-3 py-2 text-xs font-semibold text-emerald-900"
export default function FinanceDesk({property,day,close,previous}:{property:string;day:string;close:()=>void;previous:()=>void}){
  const [scan,setScan]=useState<Scan>()
  const [failed,setFailed]=useState(false)
  const [busy,setBusy]=useState(false)
  const [filter,setFilter]=useState("")
  const [query,setQuery]=useState("")
  const [session,setSession]=useState("")
  const [limit,setLimit]=useState(5)
  const refresh=useRef(()=>{})
  useEffect(()=>{
    let live=true,loading=false
    async function load(){
      if(!live||loading||document.hidden)return
      loading=true;setBusy(true)
      try {
        const {message:s}=await frappeFetch<{message:Scan}>("/api/method/kamra.sarawat_worklist.inspect_day",{method:"POST",body:JSON.stringify({property})})
        if(!live)return
        if(s.day!==day||!Array.isArray(s.items))throw new Error()
        setScan(s);setFailed(false)
      }catch{if(live){setFailed(true);setScan(undefined)}}
      finally{loading=false;if(live)setBusy(false)}
    }
    refresh.current=load
    void load()
    const timer=window.setInterval(load,120000)
    return ()=>{live=false;window.clearInterval(timer)}
  },[property,day])
  const items=scan?.items||[]
  const rows=items.filter(i=>(!filter||i.group===filter)&&[i.title,i.ref,i.why,i.step].join(" ").toLowerCase().includes(query.trim().toLowerCase().replace(/عبد\s*الواحد|عبده|عبدو/g,"abdo").replace(/أيمن|ايمن/g,"aymen").replace(/فارس/g,"fares").replace(/[٠-٩]/g,d=>String(d.charCodeAt(0)-1632))))
  const s=scan?.summary
  return <section className="space-y-3 rounded-xl border bg-white p-4 text-sm" dir="rtl">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><h2 className="text-lg font-bold">ما يحتاج قرارك</h2>
      <p className="text-xs text-zinc-600">يوم العمل {day} · ريال يمني · {scan?"آخر فحص "+scan.stamp:"التحقق من المصادر"}</p></div>
      <button className={button} disabled={busy} onClick={()=>refresh.current()}>{busy?"جارٍ الفحص…":"إعادة الفحص"}</button>
    </div>
    {failed&&<p role="alert">تعذر تأكيد حالة السجلات. حدّث الصفحة قبل الاعتماد.</p>}
    {scan&&<>
      {!!scan.errors.length&&<p className="rounded-lg bg-red-50 p-3 text-red-900">الفحص ناقص · تعذرت قراءة {scan.errors.join("، ")}. لا تعتمد على غياب التنبيهات.</p>}
      {s?.total&&<div className="rounded-xl bg-emerald-950 p-4 text-white">
        <div className="grid grid-cols-2 gap-3">
          <div>تحصيل الأنشطة<div className="text-xl font-bold">{format(s.total.total)}</div></div>
          <div>إيراد الأنشطة<div className="text-xl font-bold">{format(s.revenue)}</div></div>
        </div>
        <p className="my-2 text-sm">{s.explanation[0]}</p>
        <div className="flex flex-wrap gap-2 border-t border-white/30 pt-2 text-xs">{Object.entries(labels).map(([key,name])=><span key={key}>{name} {format(s.total?.[key])}</span>)}</div>
        <details className="mt-3"><summary className="cursor-pointer">{s.review?"مطابقة ERPNext تحتاج مراجعة":"تفاصيل الفرق ومطابقة ERPNext"}</summary>
          {[...s.explanation.slice(1),...s.audit].map((x,j)=><p key={j} className="pt-2">{x}</p>)}
        </details>
      </div>}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs"><span>{scan.previous}</span><button className={button} onClick={previous}>فحص يوم العمل السابق</button></div>
      <div className="flex flex-wrap gap-2">
        {["",...new Set(items.map(i=>i.group)), "مستندات"].map(g=><button key={g} className={filter===g?"rounded-lg bg-emerald-900 px-3 py-2 text-xs text-white":button} aria-pressed={filter===g} onClick={()=>{setFilter(g);setLimit(5);setQuery("")}}>{g||"الكل"} · {g==="مستندات"?scan.evidence.length:items.filter(i=>!g||g===i.group).length}</button>)}
      </div>
      {filter==="مستندات"?<div className="max-h-72 overflow-auto">{scan.evidence.map(r=><p key={r.ref} className="border-b py-2">{r.label} · {r.who} · {r.day} · {r.ref} · القيد <bdi>{r.voucher}</bdi></p>)}{!scan.evidence.length&&"لا توجد مستندات استلام أو تصحيح مؤكدة ضمن النطاق."}</div>:<>
      <input className="w-full rounded-lg border px-3 py-2" value={query} onChange={e=>{setQuery(e.target.value);setLimit(5)}} aria-label="بحث في المتابعة" placeholder="ابحث بموظف أو غرفة أو مرجع"/>
      {!rows.length&&<p>لا توجد حالات مطابقة في البيانات المقروءة.</p>}
      {rows.slice(0,limit).map((i,k)=><article key={i.ref+i.title+k} className="flex flex-wrap items-center justify-between gap-2 border-t pt-3">
        <div className="min-w-0 flex-1 basis-64 break-words">
          <strong className={i.rank===0?"text-red-800":"text-zinc-900"}>{i.title}</strong> <bdi className="text-xs text-zinc-600">{i.ref}</bdi>
          <p>{i.why}</p><p className="text-xs text-zinc-600">{i.step}</p>
        </div>
        {i.action==="custody"?<button className={button} onClick={()=>setSession(i.ref)}>فحص الوردية والعهدة</button>:i.action==="close"?<button className={button} onClick={close}>معاينة فقط</button>:links[i.action]&&<Link className={button} to={i.action==="allowances"?"/allowances":"/assistant?view="+i.action}>{links[i.action]}</Link>}
      </article>)}
      {rows.length>limit&&<button className={button} onClick={()=>setLimit(l=>l+10)}>عرض المزيد ({rows.length-limit})</button>}
      </>}
      <p className="text-xs text-zinc-600">تُعاد قراءة الحالات كل دقيقتين هنا من السجلات الأصلية. قد تتعلق عدة تنبيهات بالحركة نفسها. لإثبات استلام العهدة راجع رقم القيد في «مستندات».</p>
    </>}
    {session&&<dialog ref={el=>{if(el&&!el.open)el.showModal()}} onCancel={()=>{setSession("");refresh.current()}} className="m-auto max-h-[88vh] w-[94vw] max-w-4xl overflow-auto rounded-xl p-3 backdrop:bg-black/40" aria-label="مراجعة عهدة الوردية">
      <button type="button" className={button} onClick={()=>{setSession("");refresh.current()}}>العودة وإعادة الفحص</button>
      <OwnerCustody key={session} property={property} focusSession={session}/>
    </dialog>}
  </section>
}
