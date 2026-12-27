import { useEffect, useRef, useState } from "react"
import { frappeFetch } from "../lib/api"

type Row = {
  session: string; cashier: string; day: string; account: string | null; closed: string
  expected: number; counted: number; variance: number; received: number; remaining: number | null
  state: "open" | "review" | "conflict" | "pending" | "received" | "corrected"; voucher: string
}
type Report = { rows: Row[]; main: string; pin: boolean }
const labels = { corrected: "عُكس قبض غير مستلم · لا تسليم نقدي", open: "وردية مفتوحة", pending: "بانتظار التسليم", review: "تحتاج مطابقة", conflict: "راجع قيد التسليم", received: "تم الاستلام" }
const money = (value: number | null) => value === null ? "—" : value.toLocaleString("en-US", {maximumFractionDigits: 2})
async function live<T>(method: "overview" | "receive", data: Record<string,string>) {
  const res = await frappeFetch<{message: T}>("/api/method/kamra.sarawat_custody." + method,
    {method: "POST", body: JSON.stringify(data)})
  return res.message
}
export default function OwnerCustody({property}: {property: string}) {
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
    let current = true
    live<Report>("overview", {property}).then(v => { if (current) setReport(v) })
      .catch(() => { if (current) setFailed(true) })
    return () => { current = false }
  }, [property, version])
  const digits = value.trim().replace(/[٠-٩]/g, x => String(x.charCodeAt(0)-1632)).replace("٫",".")
  const normalized = /^\d{1,3}([,٬]\d{3})+(\.\d{1,2})?$/.test(digits)
    ? digits.replace(/[,٬]/g, "") : digits
  const validAmount = selected && selected.remaining !== null && selected.remaining > 0 &&
    /^\d+(\.\d{1,2})?$/.test(normalized) && Number(normalized) === selected.remaining
  const ready = validAmount && selected?.account && checked && (!report?.pin || pin.trim().length > 0)
  async function receive() {
    if (!ready || !selected?.account || lock.current) return
    lock.current = true; setBusy(true); setNotice("")
    try {
      const r = await live<{voucher:string}>("receive", {property, session:selected.session,
        account:selected.account, confirmed:"received:"+selected.session, amount:normalized, pin})
      setNotice("تم التحويل إلى الخزينة بالقيد " + r.voucher)
    } catch {
      setNotice("لم يتأكد التحويل. راجع حالة الوردية والقيد قبل أي محاولة أخرى.")
    } finally {
      refresh(); lock.current = false; setBusy(false)
    }
  }
  return <section dir="rtl" className="mx-auto max-w-5xl rounded-xl border bg-white p-5 text-sm">
    <h1 className="text-xl font-semibold">تسليم العهدة</h1>
    <div className="mt-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <p>النقد فقط · المبالغ بالريال اليمني · كل وردية تُسلّم كاملة بعد الإقفال</p>
        <button type="button" className="rounded-lg border px-3 py-2" disabled={busy} onClick={refresh}>تحديث</button>
      </div>
      {notice && <p role="status" className="rounded-lg bg-amber-50 p-3">{notice}</p>}
      {failed ? <p role="alert">تعذرت قراءة العهد. تحقق من الاتصال والصلاحية.</p> : !report ? <p>جارٍ التحقق…</p> : <>
        <p>وجهة التحويل · {report.main}</p>
        {!report.rows.length && <p>لا توجد عهد نقدية.</p>}
        {report.rows.map(r => <article key={r.session} className="space-y-3 rounded-xl border p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong>{r.cashier} · <bdi>{r.day}</bdi> · <bdi>{r.session}</bdi></strong>
            <span className={r.state === "received" ? "text-emerald-800" : "text-amber-800"}>{labels[r.state]}</span>
          </div>
          <p>{r.account || "تحقق من ربط الصندوق"} {r.voucher && <bdi> · {r.voucher}</bdi>}</p>
          {r.state === "corrected" && <p>العدّ أدناه كما سُجّل عند الإقفال. أُلغي أثر القبض بالقيد الموضح أعلاه دون صرف نقدي.</p>}
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {([["المتوقع", r.expected], ["المعدود",r.closed ? r.counted : null], ["الفرق",r.closed ? r.variance : null], ["المستلم", r.state==="conflict"?null:r.received], ["المتبقي", r.remaining]] as const).map(([key,v]) =>
              <div key={key}><dt className="text-zinc-600">{key}</dt><dd dir="ltr" className="text-right font-semibold">{money(v)}</dd></div>)}
          </dl>
          {["review","conflict"].includes(r.state) && <p>راجع الربط والعد وسندات الصندوق. التحويل متوقف لحين المطابقة.</p>}
          {r.state === "pending" && (selected?.session !== r.session ?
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
