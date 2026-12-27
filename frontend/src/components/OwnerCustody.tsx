import { useEffect, useRef, useState } from "react"
import { frappeFetch } from "../lib/api"

type WalletRow = {
  id:string; room:string|null; source:string; provider:string; reference:string
  amount:number; currency:string; phase:"pending"|"approved"|"posted"|"rejected"|"review"
}
type Row = {
  collection?:Collection
  transfers?:WalletRow[]
  session: string; cashier: string; day: string; account: string | null; closed: string
  expected: number; counted: number; variance: number; received: number; remaining: number | null
  requested?:string; received_at?:string; needs_request?:boolean
  state: "empty" | "open" | "review" | "conflict" | "pending" | "received" | "corrected"; voucher: string
}
type Report = { rows: Row[]; main: string; pin: boolean }
const labels = { empty: "لا توجد عهدة نقدية", corrected: "عُكس قبض غير مستلم · لا تسليم نقدي", open: "وردية مفتوحة", pending: "بانتظار التسليم", review: "تحتاج مطابقة", conflict: "راجع قيد التسليم", received: "تم الاستلام" }
const money = (value: number | null) => value == null ? "—" : value.toLocaleString("en-US", {maximumFractionDigits: 2})
async function live<T>(method: "overview" | "receive" | "mine" | "request_handover" | "statement", data: Record<string,string>) {
  const res = await frappeFetch<{message: T}>("/api/method/kamra.sarawat_custody." + method,
    {method: "POST", body: JSON.stringify(data)})
  return res.message
}
export default function OwnerCustody({property,employee=false}: {property: string; employee?:boolean}) {
  const [report, setReport] = useState<Report>()
  const [selected, setSelected] = useState<Row>()
  const [value, setValue] = useState("")
  const [pin, setPin] = useState("")
  const [checked, setChecked] = useState(false)
  const [notice, setNotice] = useState("")
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [version, setVersion] = useState(0)
  const [failed, setFailed] = useState(false)
  function choose(row?: Row) {
    setSelected(row); setChecked(false); setValue(""); setPin("")
  }
  function refresh() {
    choose(); setReport(undefined); setFailed(false); setVersion(v => v + 1)
  }
  useEffect(() => {
    let current = true, loading = false
    async function load() {
      if (loading || !current) return
      loading = true
      try {
        const next = await live<Report>(employee ? "mine" : "overview", {property})
        if (current) { setReport(next); setFailed(false) }
      } catch { if (current) setFailed(true) }
      finally { loading = false }
    }
    void load()
    if (typeof window === "undefined") return () => { current = false }
    function update() { if (!document.hidden && !lock.current) void load() }
    const timer = window.setInterval(update, 15000)
    document.addEventListener("visibilitychange", update)
    return () => {
      current = false
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", update)
    }
  }, [property, employee, version])
  const digits = value.trim().replace(/[٠-٩]/g, x => String(x.charCodeAt(0)-1632)).replace("٫",".")
  const normalized = /^\d{1,3}([,٬]\d{3})+(\.\d{1,2})?$/.test(digits)
    ? digits.replace(/[,٬]/g, "") : digits
  const validAmount = selected && selected.remaining !== null && selected.remaining > 0 &&
    /^\d+(\.\d{1,2})?$/.test(normalized) && Number(normalized) === selected.remaining
  const ready = validAmount && selected?.account && checked && (!report?.pin || pin.trim().length > 0)
  async function request(row:Row) {
    if (!employee || lock.current || row.requested || row.state !== "pending") return
    lock.current = true; setBusy(true)
    try {
      await live("request_handover", {property,session:row.session})
      setNotice("أُرسل الطلب إلى فارس. يبقى النقد في عهدتك حتى تأكيد الاستلام.")
    } catch {
      setNotice("تعذّر تأكيد الطلب. راجع حالة الوردية ومطابقة السندات.")
    } finally {
      refresh(); lock.current = false; setBusy(false)
    }
  }
  const [printData,setPrintData] = useState<Statement | SummaryRow[]>()
  const printRequest = useRef(0)
  useEffect(()=>{
    if (typeof window === "undefined") return
    function clearPrint() { setPrintData(undefined) }
    window.addEventListener("afterprint",clearPrint)
    return ()=>window.removeEventListener("afterprint",clearPrint)
  },[])
  async function printShift(session:string) {
    const request=++printRequest.current
    setPrintData(undefined)
    try {
      const data=await live<Statement>("statement",{property,session})
      if (request !== printRequest.current) return
      if (data?.name !== session || (data.custody && (data.custody.session !== session || data.custody.cashier !== data.cashier))) throw new Error()
      setPrintData(data)
    } catch { setNotice("تعذر تحميل تقرير الوردية للطباعة. حدّث الصفحة وحاول مجددًا.") }
  }
  async function receive() {
    if (employee || !ready || !selected?.account || lock.current) return
    lock.current = true; setBusy(true); setNotice("")
    try {
      const r = await live<{voucher:string}>("receive", {property, session:selected.session,
        account:selected.account, confirmed:"received:"+selected.session, amount:normalized, pin})
      setNotice("تم التحويل إلى الخزينة بالقيد " + r.voucher)
      await printShift(selected.session)
    } catch {
      setNotice("لم يتأكد التحويل. راجع حالة الوردية والقيد قبل أي محاولة أخرى.")
    } finally {
      refresh(); lock.current = false; setBusy(false)
    }
  }
  return <section dir="rtl" className="mx-auto max-w-5xl rounded-xl border bg-white p-5 text-sm">
    {printData && (!employee || !Array.isArray(printData)) && <PrintShift data={printData} property={property} employee={employee} />}
    <h1 className="text-xl font-semibold">تسليم العهدة</h1>
    <div className="mt-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <p>التسليم للنقد فقط بالريال اليمني بعد الإقفال. تُعرض الحوالات للمتابعة وتتحدّث كل ١٥ ثانية.</p>
        <button type="button" className="rounded-lg border px-3 py-2" disabled={busy} onClick={refresh}>تحديث</button>
      </div>
      {notice && <p role="status" className="rounded-lg bg-amber-50 p-3">{notice}</p>}
      {failed ? <p role="alert">تعذرت قراءة العهد. تحقق من الاتصال والصلاحية.</p> : !report ? <p>جارٍ التحقق…</p> : <>
        {employee ? <p>عهدتي · أرسل طلب التسليم بعد إغلاق ورديتك. يؤكد فارس استلام النقد بعد تسلّمه فعليًا.</p> : <p>وجهة التحويل · {report.main}</p>}
        {Array.from(new Set(report.rows.map(r=>r.day))).sort().reverse().map(day=>{
          const rows=report.rows.filter(r=>r.day===day)
          return <DaySummary key={day} rows={rows} employee={employee} onPrint={employee ? undefined : ()=>{ printRequest.current++; setPrintData([...rows]) }}/>
        })}
        {!report.rows.length && <p>لا توجد عهد نقدية.</p>}
        {report.rows.map(r => <article key={r.session} className="space-y-3 rounded-xl border p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong>{r.cashier} · <bdi>{r.day}</bdi> · <bdi>{r.session}</bdi></strong>
            <span className={r.state === "received" ? "text-emerald-800" : "text-amber-800"}>{r.state === "pending" && r.requested ? "بانتظار تأكيد فارس" : labels[r.state]}</span>
          </div>
          <p>{r.account || "تحقق من ربط الصندوق"} {r.voucher && <bdi> · {r.voucher}</bdi>}</p>
          {r.state === "corrected" && <p>العدّ أدناه كما سُجّل عند الإقفال. أُلغي أثر القبض بالقيد الموضح أعلاه دون صرف نقدي.</p>}
          <h3 className="font-semibold">العهدة النقدية</h3>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {([["المتوقع", r.expected], ["المعدود",r.closed ? r.counted : null], ["الفرق",r.closed ? r.variance : null], ["المستلم", r.state==="conflict"?null:r.received], ["المتبقي", r.remaining]] as const).map(([key,v]) =>
              <div key={key}><dt className="text-zinc-600">{key}</dt><dd dir="ltr" className="text-right font-semibold">{money(v)}</dd></div>)}
          </dl>
          {r.collection && <ShiftSummary value={r.collection} />}
          <WalletList items={r.transfers} />
          {["review","conflict"].includes(r.state) && <p>راجع الربط والعد وسندات الصندوق. التحويل متوقف لحين المطابقة.</p>}
          {r.requested && <p>طلب التسليم · <bdi>{r.requested}</bdi></p>}
          {r.received_at && <p>تاريخ الاستلام · <bdi>{r.received_at}</bdi></p>}
          {r.closed && <button type="button" disabled={busy} className="me-3 rounded-lg border px-4 py-2" onClick={()=>void printShift(r.session)}>طباعة تقرير الوردية</button>}
          {employee && r.state === "pending" && !r.requested &&
            <button type="button" disabled={busy} className="rounded-lg bg-emerald-900 px-4 py-2 text-white" onClick={()=>request(r)}>إرسال طلب التسليم إلى فارس</button>}
          {!employee && r.state === "pending" && r.needs_request && !r.requested && <p>بانتظار طلب الموظف</p>}
          {!employee && r.state === "pending" && (!r.needs_request || r.requested) && (selected?.session !== r.session ?
            <button type="button" disabled={busy} className="rounded-lg border px-4 py-2" onClick={()=>choose(r)}>مراجعة الاستلام</button> :
            <div className="space-y-3 rounded-lg bg-zinc-50 p-4">
              <p>سيُنقل {money(r.remaining)} من {r.account} إلى {report.main} بقيد داخلي واحد. لا تُعِد قبض المبلغ من النزيل.</p>
              <label className="block">المبلغ المستلم فعليًا
                <input disabled={busy} className="mt-1 block w-full rounded-lg border bg-white p-2" dir="ltr" inputMode="decimal" value={value} onChange={e=>setValue(e.target.value)} />
              </label>
              {value.trim() && !validAmount && <p role="alert" className="text-red-700">اكتب المبلغ بالأرقام مطابقًا للمتبقي، مثل {money(r.remaining)}.</p>}
              {report.pin && <label>رمز الصندوق<input type="password" autoComplete="off" value={pin} onChange={e=>setPin(e.target.value)} /></label>}
              <label className="block"><input type="checkbox" disabled={busy} checked={checked} onChange={e=>setChecked(e.target.checked)} /> أؤكد أنني استلمت كامل النقد من {r.cashier} لهذه الوردية وأنه لم يُسلّم سابقًا.</label>
              <button type="button" className="rounded-lg bg-emerald-900 px-4 py-2 text-white disabled:opacity-40" disabled={!ready || busy} onClick={receive}>تأكيد الاستلام والتحويل للخزينة</button>
              <button type="button" className="mx-4" disabled={busy} onClick={()=>choose()}>إلغاء</button>
            </div>)}
        </article>)}
      </>}
    </div>
  </section>
}

import { createPortal } from "react-dom"
import ShiftAttribution, { type Attribution } from "./ShiftAttribution"

type Statement = {
  name:string; day:string; cashier:string; opened:string; closed:string; opening:number
  drops:number; paid_outs:number; petty_cash:number; expected:number; counted:number; variance:number
  total:number; totals:Record<string,number>; custody:Row|null; attribution?:Attribution
  activity:{action:string;stay:string;unit:string;at_time:string}[]
  stays:{stay:string;unit:string;created_here:number;price:number;discount:number;due:number|null;expected_due?:number}[]
  receipts:{id:string;source:string;mode:string;amount:number;voucher:string;state:string}[]
  reviews:{source:string;provider:string;reference:string;amount:number;status:string;posting:string}[]
  exceptions:{kind:string;amount:number}[]
}
const modes:Record<string,string>={Cash:"نقد",JIB:"جيب",KURAIMI:"الكريمي",ONE_CASH:"ون كاش",other:"أخرى"}
function PrintShift({data:d,property,employee}:{data:Statement|SummaryRow[];property:string;employee:boolean}) {
  useEffect(()=>{
    const id=window.requestAnimationFrame(()=>window.print())
    return ()=>window.cancelAnimationFrame(id)
  },[d])
  function table(title:string,cols:string[],rows:(string|number)[][]) {
    return <><h3>{title}</h3>{rows.length ? <table>
      <thead><tr>{cols.map(c=><th key={c}>{c}</th>)}</tr></thead>
      <tbody>{rows.map((row,i)=><tr key={i}>{row.map((v,j)=><td key={j}><bdi>{v}</bdi></td>)}</tr>)}</tbody>
    </table> : <p>لا توجد حركات</p>}</>
  }
  const r=Array.isArray(d)?null:d.custody
  return createPortal(<section id="shift-print" dir="rtl" lang="ar">
    <style>{`
      #shift-print{display:none}
      @media print {
        @page {size:A4;margin:13mm}
        body:has(#shift-print)>*:not(#shift-print){display:none!important}
        html:has(#shift-print),body:has(#shift-print){overflow:visible!important;height:auto!important;background:white}
        #shift-print{display:block!important;color:#172c26;font:10pt/1.65 Arial,sans-serif}
        #shift-print h2{font-size:16pt;font-weight:bold}
        #shift-print h3{break-after:avoid;margin-top:4mm;font-size:12pt;font-weight:bold}
        #shift-print table{border-collapse:collapse;width:100%;font-size:9pt}
        #shift-print tr{break-inside:avoid}
        #shift-print td,#shift-print th{border:1px solid #bbb;padding:1mm;text-align:right;overflow-wrap:anywhere}
        #shift-print th{background:#eef5ef}
      }`}</style>
    {Array.isArray(d)?<><h2>{property} · ملخص التحصيل اليومي</h2><DaySummary rows={d} employee={employee}/></>:<>
    <h2>{property} · تقرير الوردية</h2>
    <p>{d.cashier} · يوم العمل <bdi>{d.day}</bdi> · رقم الوردية <bdi>{d.name}</bdi> · ريال يمني</p>
    <p>من <bdi>{d.opened}</bdi> إلى <bdi>{d.closed}</bdi></p>
    <strong>{r?.state==="received" ? <>تم استلام النقد وتحويله للخزينة · قيد <bdi>{r.voucher}</bdi> · <bdi>{r.received_at}</bdi></> :
      r?.state==="empty" ? "لا توجد عهدة نقدية" : <>لم يُؤكد استلام النقد · {r && labels[r.state]}</>}</strong>
    {table("الصندوق",["الافتتاحي","الإيداعات","المدفوعات","النثرية","المتوقع","المعدود","الفرق","المسلّم","المتبقي"],
      [[d.opening,d.drops,d.paid_outs,d.petty_cash,d.expected,d.counted,d.variance,r?.received??0,r?.remaining??null].map(v=>money(v??null))])}
    {table("المقبوضات حسب طريقة الدفع", [...Object.values(modes),"الإجمالي"],
      [[...Object.keys(modes).map(k=>money(d.totals[k]??0)),money(d.total)]])}
    {r?.collection && <ShiftSummary value={r.collection}/>}
    <ShiftAttribution data={d.attribution}/>
    {table("التسكين والمغادرة",["الوقت","العملية","الوحدة","الحجز"],d.activity.map(a=>[a.at_time,a.action==="check_in"?"وصول":"مغادرة",a.unit||"—",a.stay]))}
    {table("الحجوزات والأرصدة عند الطباعة",["الحجز","الوحدة","العلاقة بالوردية","السعر","خصم الاستقبال","المتبقي المثبت","المتبقي المتوقع"],
      d.stays.map(s=>[s.stay,s.unit,s.created_here?"حجز جديد":"حركة مرتبطة",money(s.price??null),money(s.discount??0),money(s.due),money(s.expected_due??null)]))}
    {table("تفصيل المقبوضات ومطابقة ERPNext",["الحركة","المصدر","الطريقة","المبلغ","السند","المطابقة"],d.receipts.map(t=>[t.id,t.source,modes[t.mode]||t.mode,money(t.amount),t.voucher,t.state]))}
    {table("متابعة الحوالات دون جمعها مرة أخرى",["المصدر","المحفظة","المرجع","المبلغ","الحالة","الترحيل"],d.reviews.map(t=>[t.source,modes[t.provider]||t.provider,t.reference,money(t.amount),t.status,t.posting]))}
    {table("حركات أخرى تحتاج مراجعة",["النوع","المبلغ"],d.exceptions.map(t=>[t.kind,money(t.amount)]))}
    <p style={{marginTop:"10mm"}}>توقيع الموظف ......................................　　　　 توقيع المستلم ......................................</p>
    </>}
  </section>,document.body)
}

const phases = {
  pending:"بانتظار اعتماد فارس", approved:"معتمدة بانتظار الترحيل",
  posted:"مرحّلة", rejected:"مرفوضة", review:"تحتاج مطابقة"
}
function WalletList({items}:{items?:WalletRow[]}) {
  if (!items) return <p>بيانات الحوالات غير متاحة</p>
  if (!items.length) return <p className="text-zinc-600">لا توجد حوالات مسجّلة لهذه الوردية</p>
  const totals = new Map<string,number>()
  for (const item of items) {
    const key = phases[item.phase]+" · "+item.currency
    totals.set(key,(totals.get(key) ?? 0)+Number(item.amount))
  }
  return <section className="rounded-lg border border-sky-200 bg-sky-50 p-3 text-zinc-900">
    <h3 className="font-semibold">حوالات الوردية ({items.length}) · خارج العهدة النقدية</h3>
    <ul className="divide-y divide-sky-200">
      {items.map(t=><li key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
        <div className="min-w-0">
          <strong>{t.room && <>غرفة <bdi>{t.room}</bdi> · </>}{modes[t.provider] || t.provider}</strong>
          <div className="break-all text-xs text-zinc-600"><bdi>{t.source}</bdi></div>
        </div>
        <span className="break-all">المرجع <bdi>{t.reference}</bdi></span>
        <strong className="ms-auto"><bdi>{money(Number(t.amount))} {t.currency}</bdi></strong>
        <span className={t.phase==="posted"?"text-emerald-800":t.phase==="rejected"?"text-red-800":"text-amber-900"}>{phases[t.phase]}</span>
      </li>)}
    </ul>
    <div className="flex flex-wrap gap-3 border-t border-sky-200 pt-2 text-xs">
      {Array.from(totals,([label,total])=><span key={label}>إجمالي {label} <bdi className="font-bold">{money(total)}</bdi></span>)}
    </div>
  </section>
}

type Collection = {
  cash:number; JIB:number; KURAIMI:number; ONE_CASH:number; total:number
  due:number|null; pending:number; approved:number; review:boolean
}
type SummaryRow = Pick<Row,"day"|"cashier"|"collection">
const columns = [
  ["cash","نقد محصّل"],["JIB","جيب"],["KURAIMI","الكريمي"],["ONE_CASH","ون كاش"],
  ["total","إجمالي التحصيل"],["due","نقد مطلوب تسليمه"],["pending","بانتظار الاعتماد"],["approved","بانتظار الترحيل"]
] as const
function DaySummary({rows,employee,onPrint}:{rows:SummaryRow[];employee:boolean;onPrint?:()=>void}) {
  if (!rows.length || rows.some(r=>!r.collection)) return null
  const staff=Array.from(new Set(rows.map(r=>r.cashier)))
  function line(label:string,group:SummaryRow[],grand=false) {
    return <tr key={label} className={grand?"bg-emerald-50 font-bold":"border-b"}>
      <th className="p-2">{label}</th>
      {columns.map(([k])=>{
        const values=group.map(r=>r.collection![k])
        const sum=values.includes(null)?null:values.reduce<number>((n,v)=>n+Math.round((v??0)*100),0)/100
        return <td key={k} className={"p-2 "+(k==="total"?"font-bold text-emerald-900":k==="pending"||k==="approved"?"text-amber-900":"")}>
          <bdi>{sum===null?"تحتاج مطابقة":money(sum)}</bdi>
        </td>
      })}
    </tr>
  }
  return <div className="space-y-2 rounded-xl border p-3 print:border-0 print:p-0" style={{breakInside:"avoid"}}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-bold">تحصيل {employee?"وردياتي":"الموظفين"} · <bdi>{rows[0].day}</bdi> · ريال يمني</h3>
      {onPrint && <button type="button" className="rounded-lg border px-3 py-2 print:hidden" onClick={onPrint}>طباعة ملخص اليوم</button>}
    </div>
    <div className="overflow-x-auto print:overflow-visible">
      <table className="w-full text-right text-xs">
        <thead className="bg-zinc-50"><tr><th className="p-2">الصندوق</th>{columns.map(([k,title])=><th className="p-2" key={k}>{title}</th>)}</tr></thead>
        <tbody>{staff.map(name=>line(name,rows.filter(r=>r.cashier===name)))}</tbody>
        <tfoot>{line(employee?"إجمالي وردياتي":"الإجمالي العام",rows,true)}</tfoot>
      </table>
    </div>
    <p className="text-xs text-zinc-600">التحصيل يشمل النقد والحوالات المرحّلة فقط. الحوالات المعلّقة خارج الإجمالي. المطلوب تسليمه نقدًا للوردية المفتوحة تقديري حتى الإقفال.</p>
    {rows.some(r=>r.collection?.review)&&<p className="text-amber-900">توجد حوالات تحتاج مطابقة ولم تُحتسب.</p>}
  </div>
}
function ShiftSummary({value}:{value:Collection}) {
  return <div className="grid grid-cols-2 gap-2 rounded-lg bg-emerald-50 p-3 sm:grid-cols-3" style={{breakInside:"avoid"}}>
    {([["إجمالي التحصيل",value.total],["النقد المطلوب تسليمه",value.due],["حوالات معلّقة خارج الإجمالي",Math.round((value.pending+value.approved)*100)/100]] as const)
      .map(([title,amount])=><div key={title}>{title}<strong className="block"><bdi>{amount===null?"تحتاج مطابقة":money(amount)}</bdi></strong></div>)}
  </div>
}
