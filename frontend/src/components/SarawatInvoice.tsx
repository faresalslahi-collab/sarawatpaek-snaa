import { createPortal } from "react-dom"
import { useState, type ReactNode } from "react"
import { call } from "../lib/api"
import { officialSite } from "../lib/officialWallets"
import { HallBrand, publicField as safe } from "../screens/banquet/SarawatReceipt"
import { receiptMoney, SlipButton } from "./SarawatPaymentSlip"
import type { InvoiceData } from "../screens/FolioView"
import { t } from "../lib/i18n"
import "./sarawatInvoice.css"

type Pair = [string, unknown]
type Item = {name:string; controls?:ReactNode; date?:string; qty:number; rate:number; total:number}
type Payment = {serial?:string; date:string; mode:string; amount:number; action?:ReactNode}
type Collection = {collectButton?:ReactNode; collection?:ReactNode}
type Sheet = Collection & {
  title:string; number:string; date:string; facts:Pair[]; items:Item[]; payments:Payment[]
  total:number; discount:number; paid?:number; balance?:number; words?:string
  movePanel?:ReactNode; notes?:Pair[]; provisional?:boolean; footer?:string|null
}
const digits=(v:unknown)=>safe(v).replace(/[٠-٩]/g,c=>String(c.charCodeAt(0)-1632))
const amount=(v:number)=><bdi dir="ltr">{Number(v).toLocaleString("en-US",{maximumFractionDigits:2})}</bdi>
const method=(m:string)=>({Cash:"نقداً","Bank Transfer":"حوالة",JIB:"جيب",KURAIMI:"الكريمي",ONE_CASH:"ون كاش"}[m] || t(m || "Other"))
function details(pairs:Pair[]) {
  return pairs.filter(([,v])=>v!=null && v!=="" && !/[@＠]/.test(String(v))).map(([k,v],i)=>
    <div key={i}><dt>{k}</dt><dd><bdi>{digits(v)}</bdi></dd></div>)
}

export function InvoiceSheet({title,number,date,facts,items,payments,total,discount,paid,balance,words,notes,provisional,footer,movePanel,collectButton,collection}:Sheet) {
  const status=provisional?"أولية":balance==null?"":balance<0?"رصيد دائن":balance>0?"مستحق":total>0?"مسدد بالكامل":"لا يوجد رصيد"
  const metrics:[string, number|undefined][]=[[collection?"المسجّل بعد الخصم":"صافي الفاتورة",total],[collection?"الخصم المسجّل":"الخصم",discount],[collection?"المدفوع":"صافي المدفوع",paid],
    [balance!=null&&balance<0?"لصالح العميل":collection?"المتبقي الآن":"المتبقي",balance==null?undefined:Math.abs(balance)]]
  return <article className="sv-sheet" dir="rtl" lang="ar" data-hall-print="invoice">
    <HallBrand/>
    <div className="sv-head"><h1>{title}</h1><bdi dir="ltr">{digits(number).split("-").map((part,i)=><span key={i}>{i>0&&"-"}<bdi>{part}</bdi></span>)}</bdi><bdi>{digits(date)}</bdi>
      {status && <strong className={balance===0&&!provisional?"sv-clear":""}>{status}</strong>}</div>
    <dl className="sv-facts">{details(facts)}</dl>
    <div className="sv-metrics">{metrics.map(([k,v],i)=>v!=null&&<div key={k}>{k}<strong>{amount(v)} <small>ريال</small></strong>{i===3&&collectButton}</div>)}</div>
    {collection}
    {!!notes?.length && <dl className="sv-notes">{details(notes)}</dl>}
    <h2>تفاصيل الخدمات <small>بالريال اليمني</small></h2>
    {movePanel}
    {items.length?<table><thead><tr><th>البند</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr></thead>
      <tbody>{items.map((v,i)=><tr key={i}><td>{digits(v.name)}{v.date&&<small><bdi>{digits(v.date)}</bdi></small>}{v.controls}</td>
      <td>{amount(v.qty)}</td><td>{amount(v.rate)}</td><td>{amount(v.total)}</td></tr>)}</tbody></table>:<p>لم تُسجّل رسوم بعد.</p>}
    <h2>المدفوعات <small>بالريال اليمني</small></h2>
    {payments.length?<table><thead><tr><th>رقم السند</th><th>التاريخ</th><th>طريقة الدفع</th><th>المبلغ</th></tr></thead>
      <tbody>{payments.map((v,i)=><tr key={i}><td><bdi>{digits(v.serial)}</bdi>{v.action}</td><td><bdi>{digits(v.date)}</bdi></td>
      <td>{digits(v.mode)}</td><td>{amount(v.amount)}</td></tr>)}</tbody></table>:<p>لا توجد دفعات مسجّلة في هذا المستند.</p>}
    <div className="sv-end"><div><strong>صافي الفاتورة</strong> {words&&<span>{digits(words)}</span>}</div><strong>{receiptMoney(total)}</strong></div>
    <footer>{footer&&!footer.includes("@")&&digits(footer)}<span>فندق ومنتجع السروات بارك</span></footer>
  </article>
}

export function FolioSheet({data,discount,before,extra,actionsFor,movePanel,managing,collectButton,collection}:Collection & {
  data:InvoiceData;discount:number;before:number;extra:number
  actionsFor?:(id:string)=>ReactNode;movePanel?:ReactNode;managing?:boolean
}) {
  const {folio:f,stay:s,document:d}=data
  const room=s?.room?.split("-").pop()?.trim()
  const majlis=f.payments.some(p=>p.receipt_activity==="إيجار مجلس")||/(PMJ|VMJ)-/.test(s?.room_type||"")
  const unit=majlis?"المجلس":"الغرفة"
  const who=data.bill_to?.name||data.guest?.name||f.guest_name
  const charges = new Map(f.charges.map(c=>[c.name,c]))
  const items=(data.lines??f.charges.map(c=>({...c,row:c.name,qty:1,rate:c.amount}))).map(c=>{
    const row = charges.get(c.row)
    const off = Number(row?.reception_discount_amount || 0)
    const posted = c.charge_type==="Room" && !!row?.auto_posted && !row.reversal_of && !row.voided_by
    return {
      name:c.charge_type==="Room"&&room?(majlis?"إيجار مجلس ":"إقامة • غرفة ")+room:
        [c.charge_type==="Allowance"?"خصم":t(c.charge_type),c.description && !c.description.includes("@")?c.description:null].filter(Boolean).join(" · "),
      controls:<>{posted && <>
        <small className="sv-posted">مرحّلة</small>
        {off>0 && <small>قبل الخصم {receiptMoney(Number(row.amount)+off)} · خصم {receiptMoney(off)}</small>}
      </>}{actionsFor?.(c.row)}</>,
      date:row?.stay_date||c.posting_date,qty:c.qty,rate:c.rate,total:c.total
    }
  })
  const payments=f.payments.map(p=>({serial:p.serial_no,date:p.posting_date,amount:p.amount,
    mode:method(p.mode)+(p.payment_kind==="Advance"?" · مقدّم":p.payment_kind==="Security Deposit"?" · تأمين":p.amount<0?" · استرداد":""),
    action:<>{f.correction && String(p.serial_no)===f.correction.serial ? <small className="print:hidden">عُكس بالقيد التصحيحي</small> : p.serial_no&&<SlipButton slip={{number:p.serial_no,day:p.posting_date,amount:p.amount,who:data.guest?.name||f.guest_name,
      method:p.mode,words:p.receipt_words,kind:p.payment_kind||"",title:p.receipt_activity||"إقامة",source:s?.reservation||f.name,unit:p.receipt_unit}}/>}
      {managing && p.reference && !/[@＠]/.test(p.reference) && <small className="sv-private">مرجع · <bdi>{p.reference}</bdi></small>}
      {managing && !!p.fx_amount && <small className="sv-private"><bdi>{p.currency} {p.fx_amount} × {p.exchange_rate}</bdi></small>}
    </>}))
  const notes:Pair[]=[]
  if(discount && !data.departureEstimate) notes.push(["الإيجار قبل خصم الاستقبال",receiptMoney(before)],["خصم الاستقبال",receiptMoney(discount)])
  if(extra) notes.push(["خصم إضافي",receiptMoney(extra)])
  if(f.tax_total) notes.push(["الضريبة",receiptMoney(f.tax_total)])
  return <InvoiceSheet title={f.invoice_number?"فاتورة":"فاتورة أولية"} provisional={!f.invoice_number||f.status==="Open"}
    number={f.invoice_number||f.name} date={d?.date} words={d?.amount_in_words} footer={d?.invoice_footer}
    facts={[["العميل",who],[unit,room],["الحجز",s?.reservation],["الدخول",(s?.arrival||s?.check_in)?.slice(0,16).replace("T"," ")],
      ["الخروج",(s?.departure||s?.check_out)?.slice(0,16).replace("T"," ")],["الليالي",s?.nights],["الضيوف",s?.pax],["الرقم الضريبي",data.bill_to?.gstin]]}
    movePanel={movePanel} collectButton={collectButton} collection={collection} notes={notes} items={items} payments={payments} total={f.grand_total} paid={f.payments_total} balance={f.balance} discount={discount+extra}/>
}

type OrderView={title:string;source:string;number:string;day:string;amount:number;method:string;
  items:Item[];total:number;discount:number;refunded:number;words?:string;tax:number;levy:number}
export function SaleInvoice({order,thermal=false}:{order:string;thermal?:boolean}){
  const [value,setValue]=useState<OrderView>()
  const [error,setError]=useState(false)
  if(!officialSite)return null
  return <>
    <button type="button" className="sv-button print:hidden" onClick={async()=>{
      setError(false)
      try{setValue(await call<OrderView>("kamra.sarawat_receipts.order_slip",{order,invoice:1}))}
      catch{setError(true)}
    }}>عرض الفاتورة</button>
    {error&&<span role="alert">تعذّر عرض الفاتورة. لا تُعد التحصيل.</span>}
    {value&&value.source===order&&createPortal(<div role="dialog" aria-label="فاتورة البيع" dir="rtl" className="sp-modal fixed inset-0 z-[9999] overflow-auto bg-black/50 p-3">
      <div className="sv-bar"><button onClick={()=>window.print()}>{thermal?"طباعة حرارية 80 مم":"طباعة / حفظ PDF"}</button><button autoFocus onClick={()=>setValue(undefined)}>إغلاق</button></div>
      {thermal&&<><style>{`@media print {
        @page {size:auto;margin:0}
        body:has(.retail-roll) > *:not(.sp-modal) {display:none!important}
        body:has(.retail-roll) .sp-modal {position:static!important;overflow:visible!important;background:white!important;padding:0!important}
        .sp-modal:has(.retail-roll) .sv-bar,.sp-modal:has(.retail-roll) .sv-sheet {display:none!important}
        .sp-modal .retail-roll {display:block!important;visibility:visible!important;width:72mm;margin:2mm auto;font-size:11pt;color:black}
      }`}</style>
      <article className="retail-roll hidden" dir="rtl">
        <h2>السروات بارك · {value.title}</h2>
        <p>فاتورة {value.number} · {value.day}</p><p dir="ltr">{order}</p>
        {value.items.map((i,k)=><div key={k} className="break-inside-avoid border-b py-1">{i.name}<div>{i.qty} × {i.rate} = {i.total}</div></div>)}
        <strong>الإجمالي {value.total} ريال يمني</strong><p>{value.method}</p>
        {!!value.refunded&&<p>مرتجع {value.refunded}</p>}
      </article></>}
      <InvoiceSheet title={"فاتورة • "+value.title} number={order} date={value.day} facts={[["رقم السند",value.number]]}
        items={value.items} total={value.total} discount={value.discount}
        words={value.words} notes={[
          ["ضريبة",value.tax],["رسوم خدمة",value.levy],["مردودات لاحقة",value.refunded]
        ].filter(([,v])=>!!v).map(([k,v])=>[String(k),receiptMoney(Number(v))])}
        payments={[{serial:value.number,date:value.day,amount:value.amount,mode:method(value.method)}]}/>
    </div>,document.body)}
  </>
}
