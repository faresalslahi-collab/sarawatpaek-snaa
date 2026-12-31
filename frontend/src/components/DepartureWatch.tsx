import { createPortal } from "react-dom"
import { useEffect, useState, useRef } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"

type Row = {majlis?:boolean; id:string; unit:string; type:string; end:string; state:string; staff:string; gross:number|null; paid:number|null; due:number|null; late?:string; offer?:string; mine?:boolean}
type Board = {reviewShift?:string; blockingRooms?:string[]; emptyShift?:boolean; hallCover?:string; handoverShift?:string; untilNoon?:number; owner:boolean; day:string; phase:string; rows:Row[]; noon?:Row[]; stamp?:string; escalation?:number; shift:boolean}
type Plan = {nightly?:number; digest:string; message:string; action:string; id:string; target:string; fee:number}
const money = (n:number|null) => n==null?"تحتاج مراجعة":Number(n).toLocaleString("en-US")
async function rpc<T>(name:string,property:string,args:object={}) {
  const res=await frappeFetch<{message:T}>("/api/method/kamra.sarawat_departures."+name,
    {method:"POST",body:JSON.stringify({property,...args})})
  return res.message
}
function Decisions({row,board,property,refresh,close}:{row:Row;board:Board;property:string;refresh:()=>void;close:()=>void}) {
  const [nightly,setNightly]=useState("")
  const [date,setDate]=useState("")
  const [time,setTime]=useState("")
  const [fee,setFee]=useState("")
  const [plan,setPlan]=useState<Plan>()
  const [notice,setNotice]=useState("")
  const [busy,setBusy]=useState(false)
  const lock=useRef(false)
  async function run(action:string,target="",cost=0,confirm="",rate?:number){
    if(lock.current)return
    lock.current=true
    setBusy(true)
    setNotice("")
    try {
      const args={id:row.id,action,target,fee:cost,digest:confirm,nightly:rate}
      if (!confirm && ["extend","late"].includes(action)) {
        setPlan(await rpc<Plan>("preview",property,args))
      } else {
        await rpc("decide",property,args)
        setNotice("تم تسجيل القرار")
        refresh()
      }
    } catch(e) {
      setNotice(e instanceof Error ? e.message : "تعذر التحقق. حدّث الصفحة قبل إعادة المحاولة.")
    } finally {setBusy(false);lock.current=false}
  }
  if(row.state!=="مستحق")return null
  return <div className="mt-2 space-y-2">
    {plan ? <div className="rounded bg-amber-50 p-3">
      <p>{plan.message}</p>
      <button disabled={busy} onClick={()=>{void run(plan.action,plan.target,plan.fee,plan.digest,plan.nightly);setPlan(undefined)}}>أوافق وأؤكد التنفيذ</button>
      <button disabled={busy} onClick={()=>setPlan(undefined)}>إلغاء</button>
    </div> : <>
      <Link to="/in-house?tab=in-house" className="underline" onClick={close}>المغادرة وتسوية الفاتورة</Link>
      {row.majlis ? <p>ينتهي حجز المجلس الساعة 4 فجرًا دون تمديد.</p> : <>
      <div>تمديد حتى <input type="date" value={date} min={row.end} onChange={e=>setDate(e.target.value)}/>
        {board.owner && row.type.endsWith("-DBL") && <label className="mx-2">سعر الليلة المضافة بالريال
          <input type="number" min="1" step="1" placeholder="السعر المعتاد" className="mx-1 w-32 rounded border p-1" value={nightly} onChange={e=>setNightly(e.target.value)}/>
        </label>}
        <button disabled={busy||date<=row.end||!!nightly&&(!Number.isSafeInteger(Number(nightly))||Number(nightly)<=0)} onClick={()=>void run("extend",date,0,"",nightly?Number(nightly):undefined)}>عرض سعر التمديد</button></div>
      {board.owner && <>
        <div>المغادرة المتأخرة <input type="time" value={time} onChange={e=>setTime(e.target.value)}/>
          <input type="number" className="w-28" min="0" placeholder="الرسم بالريال" value={fee} onChange={e=>setFee(e.target.value)}/>
          <button disabled={busy||!time||fee===""} onClick={()=>void run("late",time,Number(fee))}>مراجعة التأخير</button></div>
        {row.due != null && row.due > 0 && <p role="status">المتبقي المتوقع {money(row.due)} ريال. راجع الفاتورة قبل المغادرة ولا تكرر التحصيل.</p>}
      </>}
      </>}
      {board.shift && !board.hallCover && !row.late && (row.offer ? (row.mine ? <span>بانتظار قبول التسليم من وردية أخرى</span> :
        <button disabled={busy} onClick={()=>void run("accept",row.offer)}>أستلم متابعة هذه الإقامة</button>) :
        <button disabled={busy} onClick={()=>void run("offer")}>طلب تسليم المتابعة لوردية أخرى</button>)}
    </>}
    <div role="status">{notice}</div>
  </div>
}
export default function DepartureWatch({property,closing}:{property:string;closing?:string}){
  const [board,setBoard]=useState<Board>()
  const [eligible,allow]=useState(false)
  const [open,show]=useState(false)
  const [failed,fail]=useState(false)
  const [tick,reload]=useState(0)
  useEffect(()=>{
    let live=true,busy=false
    let expire:number|undefined
    async function load(){
      if(document.hidden||busy)return
      busy=true
      try{
        const b=await rpc<Board>("board",property)
        if(!Array.isArray(b?.rows)) throw new Error("بيانات المغادرات غير مكتملة")
        if(live){
          setBoard(b);fail(false)
          window.clearTimeout(expire)
          const remind=!!closing && !!b.handoverShift && (closing==="handover"||closing===b.handoverShift) && !!b.untilNoon
          allow(remind)
          if(remind)expire=window.setTimeout(()=>allow(false),b.untilNoon!*1000)
        }
      }catch{if(live){setBoard(undefined);fail(true)}}finally{busy=false}
    }
    void load()
    const t=setInterval(load,60000)
    document.addEventListener("visibilitychange",load)
    return ()=>{live=false;window.clearTimeout(expire);clearInterval(t);document.removeEventListener("visibilitychange",load)}
  },[property,tick,closing])
  const review=!!closing && closing===board?.reviewShift
  const blocked=review ? board?.blockingRooms?.join("، ") : ""
  const cover=board?.hallCover && ((board.emptyShift?"وردية فارغة":"وردية القاعة")+" · يتابع المغادرات "+board.hallCover)
  if(closing&&!open&&!(review&&cover)&&!blocked&&(!eligible||!board?.rows.some(r=>r.state==="مستحق"&&!r.late)))return null
  if(failed)return <button onClick={()=>reload(t=>t+1)}>تعذّر فحص المغادرات</button>
  if(!board)return null
  const count=board.rows.filter(r=>r.state==="مستحق"&&!r.late).length
  return <>
    <button type="button" aria-live="polite" className={closing?"rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm font-semibold text-amber-950":"text-sm"} onClick={()=>show(true)}>
      {review && cover ? cover : blocked ? "مغادرات مستحقة دون تسليم مقبول ("+blocked+")" : closing ? "راجع المغادرات قبل التسليم ("+count+")" : "متابعة المغادرات"}
    </button>
    {open&&createPortal(<div className="fixed inset-0 z-[100] overflow-auto overscroll-contain print:hidden bg-black/40 p-4" dir="rtl" role="dialog" aria-label="متابعة المغادرات">
      <div className="mx-auto max-w-3xl space-y-3 rounded-xl bg-white p-5 text-sm text-zinc-900 [&_button]:m-1 [&_button]:rounded [&_button]:border [&_button]:p-2 [&_button:disabled]:opacity-40 [&_input]:m-1 [&_input]:border">
        <button onClick={()=>show(false)}>إغلاق</button><button onClick={()=>reload(t=>t+1)}>تحديث</button>
        <h2>مغادرات {board.day} · توقيت اليمن · ريال يمني</h2>
        {!!board.blockingRooms?.length && <p className="rounded bg-amber-50 p-2">تمنع هذه المغادرات إقفال ورديتك لعدم وجود تسليم مقبول لوردية مفتوحة ({board.blockingRooms.join("، ")})</p>}
        {board.hallCover && <p className="rounded bg-emerald-50 p-2">{cover}. يُعاد التحقق عند إغلاق صندوقك، وتبقى شروط إقفال اليوم سارية.</p>}
        <p>موعد مغادرة الغرف ظهرًا. المجالس من 12 ظهرًا حتى 4 فجر اليوم التالي دون تمديد. يشمل المستحق رسوم الإقامة المتوقعة. لا تكرر التحصيل.</p>
        {board.owner&&board.noon&&<details><summary>تقرير الظهر · {board.stamp} · {board.noon.length} إقامة</summary>
          <p>غادر {board.noon.filter(r=>r.state==="غادر").length} · مدّد {board.noon.filter(r=>r.state==="مدّد").length} · بانتظار قرار {board.noon.filter(r=>r.state==="مستحق"&&!r.late).length} · تأخير معتمد {board.noon.filter(r=>r.state==="مستحق"&&r.late).length}</p>
          {board.noon.map(r=><p key={r.id}>{r.unit} · {r.type} · {r.id} · {r.state} {r.late} · الإجمالي {money(r.gross)} · المقبوض {money(r.paid)} · المتبقي {money(r.due)} · {r.staff}</p>)}
        </details>}
        {board.owner&&board.escalation!=null&&<p>حالات لم تُحسم عند تنبيه ١٢:٣٠ · {board.escalation}</p>}
        {!board.rows.length&&<p>لا توجد مغادرات للمتابعة.</p>}
        {board.rows.map(r=><article key={r.id+r.end+r.state+(r.late||"")} className="rounded border p-3">
          <strong>{r.unit} · {r.type} · {r.id} · {r.state} {r.late&&"· تأخير حتى "+r.late}</strong>
          <p>المغادرة {r.end} · {r.staff}</p>
          <p>الإجمالي {money(r.gross)} · المقبوض {money(r.paid)} · المتبقي {money(r.due)}</p>
          <Decisions row={r} board={board} property={property} refresh={()=>reload(t=>t+1)} close={()=>show(false)}/>
        </article>)}
      </div>
    </div>, document.body)}
  </>
}
