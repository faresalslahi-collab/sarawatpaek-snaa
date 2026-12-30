import {useEffect, useState} from "react"
import {frappeFetch} from "../lib/api"

export const account801 = "FOLIO-2026-00691"
const reason = "تصحيح سعر مجلس 801 بعد المغادرة إلى 9000 ريال"
type Plan = {ready: boolean, note: string}

export function Majlis801({balance, desk, reload}: {balance:number, desk:boolean, reload:()=>void}) {
  const [plan,setPlan] = useState<Plan>()
  const [pin,setPin] = useState("")
  const [confirm,setConfirm] = useState(false)
  const [busy,setBusy] = useState(false)
  useEffect(()=>{
    let active=true
    setPlan(undefined)
    setConfirm(false)
    setPin("")
    if (!desk) frappeFetch<{message:Plan}>("/api/method/kamra.sarawat_801.preview", {
      method:"POST",body:JSON.stringify({folio:account801})
    }).then(r=>{if(active)setPlan(r.message)}).catch(()=>{
      if(active)setPlan({ready:false,note:"تعذر فحص المقدم. راجع الربط قبل أي إجراء."})
    })
    return ()=>{active=false}
  },[balance,desk])
  async function approve(){
    if(busy || !confirm || !pin || !plan?.ready || balance!==7250)return
    setBusy(true)
    try {
      const r=await frappeFetch<{message:{serial:string}}>("/api/method/kamra.api.post_allowance", {
        method:"POST",body:JSON.stringify({folio:account801,amount:2250,gst_rate:0,reason,pin})
      })
      if(!r.message.serial)throw Error()
      setPlan({ready:false,note:"اعتمد الخصم. جارٍ تحديث الفاتورة."})
    }catch{
      setPlan({ready:false,note:"لم يتأكد الاعتماد. حدّث الصفحة وراجع سجل الخصم قبل أي محاولة أخرى."})
    }finally{ setPin(""); setConfirm(false); setBusy(false); reload() }
  }
  return <section dir="rtl" className="mb-3 rounded-xl border bg-white p-4 print:hidden">
    <h2 className="font-semibold">مجلس 801 · مراجعة بعد المغادرة</h2>
    {!desk && <p role="status" className="my-2">{plan?.note || "جارٍ فحص المقدم في ERPNext…"}</p>}
    {balance===7250 && (desk ? <p>انتظر اعتماد فارس للخصم. لا تسجل أي دفعة الآن.</p> :
      plan?.ready && <div className="space-y-3">
        <p>بعد الخصم يصبح الإجمالي 9,000 ريال. يتبقى تسجيل 5,000 ريال لدى أيمن.</p>
        <label className="block"><input type="checkbox" checked={confirm} disabled={busy}
          onChange={e=>setConfirm(e.target.checked)}/> أوافق على خصم 2,250 ريال مرة واحدة</label>
        <input type="password" autoComplete="off" inputMode="numeric" className="rounded border p-2" placeholder="رمز اعتماد فارس"
          value={pin} disabled={busy} onChange={e=>setPin(e.target.value)}/>
        <button type="button" className="mx-2 rounded bg-green-950 p-2 text-white disabled:opacity-50"
          disabled={busy||!confirm||!pin} onClick={()=>void approve()}>اعتماد خصم 2,250 ريال</button>
      </div>)}
    {balance===5000 && <p>أيمن فقط · راجع السندات ثم سجّل المبلغ المستلم 5,000 ريال مرة واحدة من «تحصيل» في وردية اليوم. لا تعد قبض المقدم.</p>}
    {balance===0 && <p>الرصيد صفر. لا تكرر التحصيل.</p>}
  </section>
}
