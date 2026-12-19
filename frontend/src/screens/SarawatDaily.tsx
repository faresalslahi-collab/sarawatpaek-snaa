import { Link } from "react-router-dom"
import { useEffect, useState } from "react"
import { call } from "../lib/api"

const departments = { rooms: "الغرف والأجنحة", majlis: "إيجار المجالس", tickets: "التذاكر", hall: "إيجار القاعة" }
const statuses = { equal: "متطابق", review: "يحتاج مراجعة", empty: "صافي صفر", unavailable: "تعذرت المطابقة" }
type Group = { amount: number; ledger: number | null; delta: number | null; state: keyof typeof statuses; unlinked: number | null }
type Amounts = { received: number; refund: number; discount: number; allowance: number; due: number; credit: number }
type Stay = Amounts & { stay: string; unit: string; code: string; nightly: number | null; offered: number | null; rental: number; folios: number; discrepancies: number; occupied: number }
type Report = { activity: Activity; holds: string[]; day: string; dates: string[]; auto: boolean; occupied: number; totals: Amounts; rows: Stay[]
  books: { groups: Record<keyof typeof departments, Group>; verified: boolean; pending: number; unknown: number; other: number | null } }
const num = (n: number | null) => n == null ? "—" : Number(n).toLocaleString("en-US", {maximumFractionDigits: 2})
const grid = "w-full whitespace-nowrap text-right text-sm [&_th]:px-3 [&_th]:py-3 [&_th]:bg-zinc-50 [&_td]:p-3 [&_tr]:border-b"
const tenders = {Cash:"نقد", JIB:"جيب", KURAIMI:"الكريمي", ONE_CASH:"ون كاش", other:"أخرى / مراجعة"}
type Tender = keyof typeof tenders
type Sector = keyof typeof departments
type Activity = {
  revenue: number
  receipts: Record<Sector | "total", Record<Tender | "total", number>>
  hall: {event: string; collected: string; earned: string | null; mode: Tender; amount: number}[]
}
function ActivitySummary({data}: {data: Report}) {
  const {receipts, hall, revenue} = data.activity
  const modes = (Object.keys(tenders) as Tender[]).filter(m => m !== "other" || receipts.total.other > 0)
  return <section className="space-y-3">
    <h3 className="font-semibold">إيرادات الأنشطة ومقبوضاتها · <bdi>{data.day}</bdi></h3>
    <div className="grid grid-cols-2 gap-2">
      <div className="rounded-lg bg-emerald-50 p-3">إيراد مثبت قبل الضريبة<strong dir="ltr" className="block text-right text-xl">{num(revenue)}</strong></div>
      <div className="rounded-lg bg-sky-50 p-3">مقبوضات يوم العمل<strong dir="ltr" className="block text-right text-xl">{num(receipts.total.total)}</strong></div>
    </div>
    <div className="overflow-x-auto"><table className={grid}>
      <thead><tr><th>النشاط</th><th>الإيراد</th><th>تاريخ الإثبات</th>{modes.map(m=><th key={m}>{tenders[m]}</th>)}<th>المقبوض</th></tr></thead>
      <tbody>{(Object.keys(departments) as Sector[]).map(k=>{
        const group=data.books.groups[k]
        return <tr key={k}><td>{departments[k]}</td><td dir="ltr">{num(group.amount)}</td>
          <td dir="ltr">{group.state==="equal" ? data.day : group.state==="empty" ? "—" : "راجع المطابقة"}</td>
          {modes.map(m=><td key={m} dir="ltr">{num(receipts[k][m])}</td>)}<td dir="ltr">{num(receipts[k].total)}</td></tr>
      })}</tbody>
      <tfoot className="bg-zinc-50 font-semibold"><tr><td>الإجمالي</td><td dir="ltr">{num(revenue)}</td><td>—</td>
        {modes.map(m=><td key={m} dir="ltr">{num(receipts.total[m])}</td>)}<td dir="ltr">{num(receipts.total.total)}</td></tr></tfoot>
    </table></div>
    <p className="text-sm text-zinc-600">تاريخ القبض في الجدول هو <bdi>{data.day}</bdi>. تشمل المقبوضات العربون قبل الاسترداد وتستثني التأمينات. تعرض حسابات الإقامة خدماتها أيضًا. لا تُجمع المقبوضات مع الإيراد.</p>
    {hall.length>0 && <>
      <h4 className="font-semibold">سندات القاعة المرتبطة باليوم</h4>
      <div className="overflow-x-auto"><table className={grid}>
        <thead><tr><th>الحجز</th><th>تاريخ القبض</th><th>الطريقة</th><th>المبلغ</th><th>تاريخ إثبات الإيراد</th></tr></thead>
        <tbody>{hall.map((h,i)=><tr key={i}><td dir="ltr">{h.event}</td>
          <td><bdi>{h.collected}</bdi>{h.collected!==data.day && <small className="block text-zinc-600">خارج مقبوضات اليوم</small>}</td>
          <td>{tenders[h.mode]}</td><td dir="ltr">{num(h.amount)}</td><td><bdi>{h.earned || "لم يُثبت بعد"}</bdi></td></tr>)}</tbody>
      </table></div>
      <p className="text-sm text-zinc-600">يشمل التفصيل سندات فواتير اليوم حتى لو قُبضت سابقًا. يدخل كل سند في إجمالي يوم قبضه مرة واحدة.</p>
    </>}
  </section>
}

export default function SarawatDaily({ property, updated }: {property: string; updated: string}) {
  const [day, setDay] = useState("")
  const [data, setData] = useState<Report>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    call<Report>("kamra.sarawat_daily.daily", {property, day: day || null}).then(res => {
      if (active) { setData(res); setFailed(false) }
    }).catch(() => { if (active) { setData(undefined); setFailed(true) } })
    return () => { active = false }
  }, [property, day, updated])
  return <section className="space-y-4 rounded-xl border bg-white p-5">
    <header className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">تقرير المدير المالي اليومي</h2>
      {data && <select className="rounded-lg border p-2" aria-label="يوم التقرير" value={day} onChange={e=>{setDay(e.target.value); setData(undefined)}}>
        {data.dates.map((d,i)=><option key={d} value={i ? d : ""}>{d} · {i ? "مقفل" : "يوم العمل الجاري"}</option>)}
      </select>}
    </header>
    {!data ? failed ? <p role="alert">تعذر تحميل التقرير. لم تُحتسب أي أرقام. <button className="underline" onClick={()=>setDay("")}>العودة لليوم الجاري</button></p> : <p>جارٍ مطابقة الحسابات…</p> : <>
      <p className="text-sm text-zinc-600">{data.day} · ريال يمني · {day ? "يوم مقفل" : "تقرير مبدئي قبل الإقفال"} · للقراءة فقط · واتساب مؤجل</p>
      {!day && !data.auto && <div className={data.holds.length ? "rounded-lg bg-amber-50 p-3" : "rounded-lg bg-green-50 p-3"}>
        <strong>الإقفال التلقائي متوقف · الاعتماد من حساب فارس فقط</strong>
        <div role="alert">{data.holds.length ? "الإقفال معلّق حتى معالجة ما يلي" : "لا توجد فروقات مالية مانعة في التقرير. أكمل قائمة التدقيق قبل الاعتماد."}</div>
        {data.holds.map(h=><div key={h}>• {h}</div>)}
        <Link className="underline" to={`/end-of-day/${encodeURIComponent(property)}`}>مراجعة التدقيق الليلي</Link>
      </div>}
      {data.auto && <p role="alert" className="rounded-lg bg-amber-50 p-3">إعداد التدقيق التلقائي في نظام الفندق مفعّل. لا ينفّذ المدير المالي إقفالًا أو ترحيلًا.</p>}
      <ActivitySummary data={data} />
      <h3 className="font-semibold">الغرف والأجنحة · {data.occupied} وحدات مؤجرة</h3>
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-3">
        {([["received","مقبوضات اليوم مع العربون"],["refund","المسترد اليوم"],["discount","خصم الاستقبال المسجل"],["allowance","خصومات وتسويات أخرى"],["due","المتبقي حاليًا"],["credit","أرصدة دائنة حاليًا"]] as const).map(([k,label])=>
          <div key={k} className="rounded-lg bg-zinc-50 p-3"><div className="text-xs text-zinc-600">{label}</div><strong dir="ltr">{num(data.totals[k])}</strong></div>)}
      </div>
      <p className="text-sm text-zinc-600">تخص الأرصدة حسابات الإقامات المعروضة وقت القراءة، بما فيها الخدمات. تُستثنى التأمينات من المقبوضات. سعر الليلة بعد خصم الاستقبال. لا يُطرح الخصم مجددًا.</p>
      {data.rows.length ? <div className="overflow-x-auto"><table className={grid}>
        <thead><tr>{["الوحدة","الحجز","سعر الليلة","خصم الليلة","إيراد مسجل","المقبوض","المسترد","المتبقي الآن","دائن الآن","ملاحظة"].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{data.rows.map(r=><tr key={r.stay}><td>{r.unit} · {r.code}</td><td dir="ltr">{r.stay}</td>
          {[r.nightly,r.offered,r.rental,r.received,r.refund,r.due,r.credit].map((x,i)=><td dir="ltr" key={i}>{num(x)}</td>)}
          <td>{!r.folios ? "حساب غير متاح" : r.discrepancies ? "فرق في الرصيد" : !r.occupied ? "حركة أو مغادرة" : !r.rental ? "راجع رسم الليلة" : "إقامة"}</td></tr>)}</tbody>
      </table></div> : <p>لا توجد إقامات أو حركات غرف ضمن نطاق اليوم.</p>}
      <h3 className="font-semibold">مطابقة إيراد اليوم مع دفتر أستاذ ERPNext</h3>
      {!data.books.verified && <p className="bg-amber-50 p-3">لم يثبت تخصيص دفتر الشركة لهذا الفندق. أُوقفت المقارنة.</p>}
      <div className="overflow-x-auto"><table className={grid}><thead><tr>
        {["النشاط","Kamra","الأستاذ","الأستاذ ناقص Kamra","النتيجة"].map(x=><th key={x}>{x}</th>)}
      </tr></thead><tbody>{(Object.keys(departments) as (keyof typeof departments)[]).map(k=>{
        const g=data.books.groups[k]
        return <tr key={k}><td>{departments[k]}</td><td dir="ltr">{num(g.amount)}</td><td dir="ltr">{num(g.ledger)}</td><td dir="ltr">{num(g.delta)}</td>
        <td className={g.state==="equal"?"text-emerald-700":g.state==="empty"?"":"text-amber-800"}>{statuses[g.state]}{g.unlinked ? " · مستندات تحتاج مراجعة "+g.unlinked : ""}</td></tr>
      })}</tbody></table></div>
      <p className="text-sm">حركات تكامل تحتاج مراجعة {data.books.pending} · رسوم إقامة غير مصنفة {data.books.unknown} · صافي حسابات إيراد أخرى في الأستاذ {num(data.books.other)}</p>
      <p className="text-xs leading-6 text-zinc-600">تُطابق الرسوم حسب تاريخ الترحيل قبل الضريبة. تُحتسب القاعة بتاريخ فاتورة الإيجار المرتبطة، والتذاكر من التذاكر الصادرة. لا تُضاف المقبوضات إلى الإيراد. الشرطة تعني أن البيانات غير متاحة.</p>
    </>}
  </section>
}
