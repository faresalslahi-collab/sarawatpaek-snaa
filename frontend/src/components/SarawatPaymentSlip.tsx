import { useState } from "react"
import { createPortal } from "react-dom"
import { call } from "../lib/api"
import { officialSite } from "../lib/officialWallets"
import { HallBrand, publicField } from "../screens/banquet/SarawatReceipt"
import "../screens/banquet/hallRentalPrint.css"

type Slip = {
  number: string; day: string; title: string; method: string; amount: number
  source: string; words?:string; who?: string; unit?: string; kind?: string
}

const tender: Record<string,string> = {
  Cash:"نقداً", "Bank Transfer":"حوالة", Card:"بطاقة", "Payment Link":"رابط دفع",
  JIB:"جيب", KURAIMI:"الكريمي", ONE_CASH:"ون كاش", "Foreign Cash":"نقد أجنبي",
}
export const receiptMoney=(amount:number)=>Number(amount).toLocaleString("en-US",{maximumFractionDigits:2})+" ريال"

export function PaymentSlip({slip:s}:{slip:Slip}) {
  const fields = [["رقم السند",s.number],["تاريخ القبض",s.day],["العميل",s.who],
    ["رقم الحجز أو العملية",s.source],["الوحدة",s.unit],["طريقة الدفع",tender[s.method] || s.method]]
  return <article dir="rtl" lang="ar" className="sp-paper" data-hall-print="receipt">
    <HallBrand />
    <div className="sp-title"><h1>سند قبض · {publicField(s.title)}</h1></div>
    <dl className="sp-data">{fields.map(([k,v])=>v && <div key={k}><dt>{k}</dt>
      <dd><bdi>{publicField(v)}</bdi></dd></div>)}</dl>
    <section className="sp-sum sp-row">
      <span>{s.kind==="Advance"?"دفعة مقدمة":s.kind==="Security Deposit"?"تأمين مسترد":"المبلغ المقبوض"}</span>
      <strong><bdi>{receiptMoney(s.amount)}</bdi></strong>
    </section>
    {s.words&&<p>{publicField(s.words)}</p>}
    <p>هذا السند يخص الدفعة الموضحة فقط.</p>
    <footer><span>توقيع العميل</span><span>توقيع أمين الصندوق</span></footer>
  </article>
}

export function SlipButton({slip,order}:{slip?:Slip;order?:string}) {
  const [open,setOpen]=useState<Slip>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState(false)
  if (!officialSite || (!slip && !order)) return null
  async function preview(){
    setError(false);setBusy(true)
    try{
      const data=slip || await call<Slip>("kamra.sarawat_receipts.order_slip",{order})
      if(!/^\d{9}$/.test(data.number) || !(Number(data.amount)>0)) throw new Error()
      setOpen(data)
    }catch{setError(true)}finally{setBusy(false)}
  }
  return <>
    <button type="button" disabled={busy} className="mx-2 rounded border border-emerald-800 bg-white px-2 py-1 text-sm text-emerald-900 print:hidden" onClick={preview}>عرض سند القبض</button>
    {error && <span role="alert" className="print:hidden">تعذّر عرض السند. لا تُعد التحصيل.</span>}
    {open && createPortal(<div className="sp-modal fixed inset-0 z-[9999] overflow-auto bg-black/50 p-3" dir="rtl" role="dialog" aria-modal="true" aria-label="معاينة سند القبض" onKeyDown={e=>{if(e.key==="Escape")setOpen(undefined)}}>
      <div className="mx-auto max-w-[620px] bg-white p-3 print:hidden">
        <button type="button" className="rounded bg-emerald-900 px-4 py-2 text-white" onClick={()=>window.print()}>طباعة السند</button>
        <button type="button" autoFocus className="mx-4" onClick={()=>setOpen(undefined)}>إغلاق</button>
      </div>
      <PaymentSlip slip={open}/>
    </div>,document.body)}
  </>
}
