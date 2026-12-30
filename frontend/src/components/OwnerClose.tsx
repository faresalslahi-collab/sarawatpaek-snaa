import { useRef, useState } from "react"
import { frappeFetch } from "../lib/api"

export type Proposal = {
  day:string; tomorrow:string; occupied:number; token?:string
  phrase?:string; carry:{date:string; opening:number; session:string; cashier:string; cash:number; expected:number; transactions:number}[]
  reasons:string[]; alerts:string[]
}
type Receipt = { audit:string; business_date:string; next_business_date:string; amount_posted:number; already_ran?:boolean }

const guidance:Record<string,string> = {
  open_tills:"صناديق مفتوحة. راجع مطابقة الورديات وشروط ترحيلها.",
  departures_due:"مغادرات معلّقة. تحقق من الإخلاء والفاتورة قبل أي إجراء.",
  arrivals_pending:"وصول معلّق. راجع حالة الحجز.",
  open_pos_bills:"فواتير نقاط بيع مفتوحة. طابقها مع المسؤول.",
  "Balances on departed stays":"أرصدة بعد المغادرة. طابق المقدم والسند والفاتورة قبل طلب أي مبلغ.",
  "Vacant rooms":"غرف شاغرة. راجع حالة الغرف مع الاستقبال.",
  "Departures still in house":"مغادرات مستحقة ما زالت مسجلة داخل الفندق."
}

export default function OwnerClose({plan,property,dismiss,done}:{
  plan:Proposal;property:string;dismiss:()=>void;done:(text:string)=>void
}) {
  const [typed,setTyped]=useState("")
  const [sending,setSending]=useState(false)
  const locked=useRef(false)
  const tills=Array.isArray(plan.carry)?plan.carry:[]
  const phrase=plan.phrase
  async function execute(){
    if(locked.current || !plan.token || !phrase || plan.reasons.length || typed.trim()!==phrase)return
    locked.current=true
    setSending(true)
    try {
      const {message:r}=await frappeFetch<{message:Receipt}>("/api/method/kamra.api.run_night_audit",{
        method:"POST",body:JSON.stringify({property,business_date:plan.day,approve_day:typed.trim(),owner_token:plan.token})
      })
      if(!r.audit || r.already_ran || r.business_date!==plan.day || r.next_business_date!==plan.tomorrow)throw new Error()
      done("تم إقفال "+plan.day+" وفتح "+r.next_business_date+" · مرجع التدقيق "+r.audit+" · المبلغ المرحّل "+r.amount_posted+" ريال")
    } catch {
      done("لم يتأكد الإقفال. راجع سجل التدقيق الليلي وتاريخ العمل قبل أي محاولة جديدة. قد تكون البيانات تغيّرت أو انتهت صلاحية المعاينة.")
    }
  }
  return <section className="space-y-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm leading-7 text-zinc-900">
    <h3 className="font-bold">معاينة إقفال {plan.day} وفتح {plan.tomorrow}</h3>
    <p>الغرف المشغولة {plan.occupied} · لم يُنفذ الإقفال بعد. قد يرحّل التدقيق رسوم الإقامة ويعالج عدم الحضور.</p>
    {tills.map(till=><p key={till.session} className="rounded border bg-white p-2">الصندوق {till.cashier} · الوردية <bdi>{till.session}</bdi> · يوم {till.date} · الافتتاحي {till.opening.toLocaleString("en-US")} ريال · الحركات {till.transactions} · النقد المحصّل {till.cash.toLocaleString("en-US")} ريال · المتوقع {till.expected.toLocaleString("en-US")} ريال</p>)}
    {plan.alerts.map(a=><p key={a}>للمراجعة · {guidance[a] || a}</p>)}
    {plan.reasons.map(r=><p className="text-red-800" key={r}>مانع الإقفال · {guidance[r] || r}</p>)}
    {plan.token && phrase && !plan.reasons.length && <>
      {tills.length>0 && <p>ستبقى الورديات المعروضة ({tills.length}) مفتوحة بأرصدتها ومتحصلاتها وتواريخها الأصلية دون جرد أو تأكيد استلام العهدة. يُوثّق الاستثناء باسمك.</p>}
      <label className="block">للتأكيد خلال ثلاث دقائق اكتب <strong className="block select-all break-words" dir="rtl">{phrase}</strong>
        <input className="mt-2 block w-full rounded border p-2" autoComplete="off" disabled={sending} value={typed} onChange={e=>setTyped(e.target.value)} />
      </label>
      <button type="button" className="rounded bg-brand-700 px-4 py-2 text-white disabled:opacity-40" disabled={sending || typed.trim()!==phrase} onClick={execute}>{sending?"جارٍ التحقق…":"تأكيد نهائي وإقفال "+plan.day}</button>
    </>}
    <button type="button" className="mx-3 underline" disabled={sending} onClick={dismiss}>إلغاء المعاينة</button>
    <a className="underline" href="/kamra/end-of-day">سجل التدقيق الليلي</a>
  </section>
}
