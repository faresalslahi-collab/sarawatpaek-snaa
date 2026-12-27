import { useRef, useState } from "react"
import { frappeFetch } from "../lib/api"

type Preview = {
  source:string; stay:string; folio:string; target:string; day:string; reference:string
  amount:number; provider:string; advance:boolean; charge:boolean; digest:string; pin_required:boolean
}
export default function PriorShift({property,review}:{property:string;review:string}) {
  const [plan,show] = useState<Preview>()
  const [notice,say] = useState("")
  const [busy,setBusy] = useState(false)
  const [done,finish] = useState(false)
  const [checked,check] = useState(false)
  const pin = useRef<HTMLInputElement>(null)
  const lock = useRef(false)
  async function run(confirm=false) {
    if (lock.current || done || (confirm && (!plan || !checked))) return
    lock.current=true
    setBusy(true)
    say("")
    try {
      const body = {property,review,...(confirm ? {digest:plan?.digest,matched:1,pin:pin.current?.value} : {})}
      const url="/api/method/kamra.sarawat_prior_shift."
      if (!confirm) {
        const r=await frappeFetch<{message:Preview}>(url+"preview",{method:"POST",body:JSON.stringify(body)})
        show(r.message)
      } else {
        const r=await frappeFetch<{message:{voucher:string}}>(url+"settle",{method:"POST",body:JSON.stringify(body)})
        if (!r.message?.voucher) throw new Error()
        finish(true)
        show(undefined)
        say("تمت التسوية بالسند "+r.message.voucher+" دون إعادة فتح الوردية السابقة.")
      }
    } catch (err) {
      show(undefined)
      say((err instanceof Error ? err.message : "")+" تعذّر تأكيد التسوية. راجع السندات قبل أي محاولة أخرى.")
    } finally {
      check(false)
      if (pin.current) pin.current.value=""
      lock.current=false
      setBusy(false)
    }
  }
  return <div className="my-2 rounded border bg-white p-2 text-zinc-900">
    {!plan && !done && <button type="button" className="underline" disabled={busy} onClick={()=>void run()}>تسوية حوالة وردية سابقة</button>}
    {plan && <div className="space-y-2">
      <strong>معاينة فقط · {plan.stay} · {plan.folio}</strong>
      <p>الوردية المغلقة {plan.source} · {plan.advance ? "دون فتح وردية" : "ورديتك الحالية "+plan.target} · {plan.day}</p>
      <p>{plan.provider} · المرجع <bdi>{plan.reference}</bdi> · {Number(plan.amount).toLocaleString("en-US")} ريال يمني</p>
      <p>{plan.advance ? "سيُسجّل المبلغ دفعة مقدمة دون إثبات رسم الليلة أو تعديل النقد." : plan.charge ? "سيُثبت رسم الإقامة الموضح أعلاه مرة واحدة ثم تُسوّى الحوالة." : "الرسم مثبت. ستُسوّى الحوالة فقط."} لا تستلم مبلغًا جديدًا.</p>
      <label className="block"><input type="checkbox" checked={checked} disabled={busy} onChange={e=>check(e.target.checked)} /> طابقت المرجع والمبلغ مع كشف المحفظة وتحققت من عدم تسجيل السداد سابقًا</label>
      {plan.pin_required && <input type="password" autoComplete="off" ref={pin} aria-label="رمز الصندوق" placeholder="رمز الصندوق" />}
      <button type="button" className="rounded bg-green-900 p-2 text-white disabled:opacity-40" disabled={busy||!checked} onClick={()=>void run(true)}>تأكيد التسوية والترحيل</button>
      <button type="button" disabled={busy} className="mx-3" onClick={()=>{show(undefined);check(false)}}>إلغاء</button>
    </div>}
    <span role="status">{busy ? "جارٍ التحقق…" : notice}</span>
  </div>
}
