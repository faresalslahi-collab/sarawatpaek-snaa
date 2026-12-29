import { ExpectedDue } from "../components/ExpectedDue"
import PeriodActions from "../components/PeriodActions"
import { Link } from "react-router-dom"
import { useEffect, useState } from "react"
import { call } from "../lib/api"

import { departments, statuses, tenders, type Period, type Span, type Report, type Sector, type Tender } from "../lib/periodData"
const num = (n: number | null) => n == null ? "—" : Number(n).toLocaleString("en-US", {maximumFractionDigits: 2})
const grid = "w-full whitespace-nowrap text-right text-sm [&_th]:px-3 [&_th]:py-3 [&_th]:bg-zinc-50 [&_td]:p-3 [&_tr]:border-b"
function ActivitySummary({data,span}: {data: Pick<Report,"day"|"activity"|"books">; span?: Span}) {
  const {receipts, hall, revenue} = data.activity
  const modes = (Object.keys(tenders) as Tender[]).filter(m => m !== "other" || receipts.total.other > 0)
  return <section className="space-y-3">
    <h3 className="font-semibold">إيرادات الأنشطة ومقبوضاتها · <bdi>{data.day}</bdi></h3>
    <div className="grid grid-cols-2 gap-2">
      <div className="rounded-lg bg-emerald-50 p-3">إيراد مثبت قبل الضريبة<strong dir="ltr" className="block text-right text-xl">{num(revenue)}</strong></div>
      <div className="rounded-lg bg-sky-50 p-3">{span?"مقبوضات الفترة":"مقبوضات يوم العمل"}<strong dir="ltr" className="block text-right text-xl">{num(receipts.total.total)}</strong></div>
    </div>
    <div className="overflow-x-auto"><table className={grid}>
      <thead><tr><th>النشاط</th><th>الإيراد</th>{!span && <th>تاريخ الإثبات</th>}{modes.map(m=><th key={m}>{tenders[m]}</th>)}<th>المقبوض</th></tr></thead>
      <tbody>{(Object.keys(departments) as Sector[]).map(k=>{
        const group=data.books.groups[k]
        return <tr key={k}><td>{departments[k]}</td><td dir="ltr">{num(group.amount)}</td>
          {!span && <td dir="ltr">{group.state==="equal" ? data.day : group.state==="empty" ? "—" : "راجع المطابقة"}</td>}
          {modes.map(m=><td key={m} dir="ltr">{num(receipts[k][m])}</td>)}<td dir="ltr">{num(receipts[k].total)}</td></tr>
      })}</tbody>
      <tfoot className="bg-zinc-50 font-semibold"><tr><td>الإجمالي</td><td dir="ltr">{num(revenue)}</td>{!span && <td>—</td>}
        {modes.map(m=><td key={m} dir="ltr">{num(receipts.total[m])}</td>)}<td dir="ltr">{num(receipts.total.total)}</td></tr></tfoot>
    </table></div>
    <p className="text-sm text-zinc-600">{span?"كل سند محسوب بتاريخ قبضه.":"تاريخ القبض "+data.day+"."} تشمل المقبوضات العربون قبل الاسترداد. تعرض حسابات الإقامة خدماتها أيضًا. لا تُجمع المقبوضات مع الإيراد.</p>
    {hall.length>0 && <>
      <h4 className="font-semibold">سندات القاعة</h4>
      <div className="overflow-x-auto"><table className={grid}>
        <thead><tr><th>الحجز</th><th>تاريخ القبض</th><th>الطريقة</th><th>المبلغ</th><th>تاريخ إثبات الإيراد</th></tr></thead>
        <tbody>{hall.map((h,i)=><tr key={i}><td dir="ltr">{h.event}</td>
          <td><bdi>{h.collected}</bdi>{(span ? h.collected<span.start || h.collected>span.end : h.collected!==data.day) && <small className="block text-zinc-600">خارج الإجمالي</small>}</td>
          <td>{tenders[h.mode]}</td><td dir="ltr">{num(h.amount)}</td><td><bdi>{h.earned || "لم يُثبت بعد"}</bdi></td></tr>)}</tbody>
      </table></div>
      <p className="text-sm text-zinc-600">يشمل التفصيل سندات الفواتير المعروضة حتى لو قُبضت سابقًا. يدخل كل سند في إجمالي يوم قبضه مرة واحدة.</p>
    </>}
  </section>
}

function PeriodPanel({property, dates, back}: {property:string; dates:string[]; back:()=>void}) {
  const [start,setStart]=useState(dates.filter(d=>d.slice(0,7)===dates[0].slice(0,7)).at(-1) || dates[0])
  const [end,setEnd]=useState(dates[0])
  const [result,setResult]=useState<Period>()
  const [loading,setLoading]=useState(false)
  const [failed,setFailed]=useState(false)
  const invalid=!start || !end || start>end || end>dates[0]
  async function load() {
    if (loading || invalid) return
    setLoading(true); setResult(undefined); setFailed(false)
    try {
      setResult(await call<Period>("kamra.sarawat_daily.period",{property, start, end}))
    } catch {setFailed(true)} finally {setLoading(false)}
  }
  return <div className="space-y-4">
    <div className="flex flex-wrap items-end gap-3">
      <label>من تاريخ<input type="date" className="mt-1 block rounded-lg border p-2" max={dates[0]} disabled={loading}
        value={start} onChange={e=>{setStart(e.target.value);setResult(undefined);setFailed(false)}} /></label>
      <label>إلى تاريخ<input type="date" className="mt-1 block rounded-lg border p-2" max={dates[0]} disabled={loading}
        value={end} onChange={e=>{setEnd(e.target.value);setResult(undefined);setFailed(false)}} /></label>
      <button className="rounded-lg bg-emerald-900 px-4 py-2 text-white disabled:opacity-50" disabled={invalid||loading} onClick={load}>{loading?"جارٍ المطابقة…":"عرض الفترة"}</button>
      <button className="p-2 underline" onClick={back}>العودة للتقرير اليومي</button>
    </div>
    <p className="text-sm">تشمل الفترة يوم البداية ويوم النهاية. المبالغ بالريال اليمني.</p>
    {invalid && <p role="alert">اختر تاريخين بالترتيب حتى يوم العمل الجاري.</p>}
    {failed && <p role="alert">تعذّر تحميل الفترة. لم تُحتسب أي أرقام.</p>}
    {result && <>
      <PeriodActions report={result} property={property} />
      {end===result.current && <p className="rounded-lg bg-amber-50 p-2">تشمل الفترة يوم العمل المفتوح وقد تتغير أرقامه.</p>}
      <ActivitySummary data={{...result, day:start+" – "+end}} span={result}/>
      <h3 className="font-semibold">مطابقة الفترة مع دفتر أستاذ ERPNext</h3>
      <p className="text-sm">الفرق يساوي الأستاذ ناقص Kamra. تُطابق المقبوضات بقيود القبض المرتبطة فقط، وتُستبعد قيود تسوية الدفعات.</p>
      {(["groups","payments"] as const).map(type=><div key={type}>
        <h4 className="mb-2 font-medium">{type==="groups"?"الإيرادات":"المقبوضات"}</h4>
        <div className="overflow-x-auto"><table className={grid}>
          <thead><tr>{["النشاط","Kamra","الأستاذ","الفرق","النتيجة"].map(h=><th key={h}>{h}</th>)}</tr></thead>
          <tbody>{(Object.keys(departments) as Sector[]).map(k=>{
            const g=type==="groups"?result.books.groups[k]:result.payments[k]
            return <tr key={k}><td>{departments[k]}</td>
              {[g.amount,g.ledger,g.delta].map((a,i)=><td dir="ltr" key={i}>{num(a)}</td>)}
              <td className={g.state==="equal"?"text-emerald-700":g.state==="empty"?"":"text-amber-800"}>{statuses[g.state]}</td></tr>
          })}</tbody>
        </table></div>
      </div>)}
      <p className="text-sm">حركات تحتاج مراجعة {result.books.pending} · رسوم غير مصنفة {result.books.unknown} · إيرادات أخرى في الأستاذ {num(result.books.other)}</p>
    </>}
  </div>
}

type Carried = {cashier:string|null; day:string; session:string}
function Priorities({data,carried}:{data:Report;carried?:Carried[]}) {
  const [copied,setCopied]=useState("")
  const actions:{title:string; detail:string; to:string; label:string}[]=[]
  for(const m of data.majlisPreview?.rows||[]) {
    if(m.timing==="scheduled")continue
    actions.push({title:"مجلس "+m.unit+" · "+(m.timing==="overdue"?"فات موعد المغادرة":"راجع المغادرة"),
      detail:(m.end?m.end+" · 04:00 بتوقيت اليمن. ":"")+"تحقق من الإخلاء والفاتورة. "+(m.timing==="overdue"?"لن يُسجل النظام المغادرة تلقائيًا.":""),
      to:"/reservations?open="+encodeURIComponent(m.stay),label:"فتح الحجز"})
  }
  for(const r of data.postAudit||[]) for(const issue of r.issues)
    actions.push({title:issue,detail:"تدقيق "+r.day+" · طابق المستند مع ERPNext ولا تكرر التحصيل.",to:"/assistant?view=audit",label:"مراجعة التدقيق"})
  for(const row of carried||[])actions.push({title:"وردية سابقة · "+(row.cashier||row.session),detail:row.day+" · راجع تسليم العهدة قبل أي تحصيل جديد.",to:"/cashier/custody",label:"مراجعة العهدة"})
  for(const h of data.holds.filter(x=>!x.startsWith("ورديات مفتوحة")))actions.push({title:h,detail:"راجع سبب التعليق قبل إقفال اليوم.",to:"/assistant?view=shifts",label:"عرض التفاصيل"})
  const figures=[["المقبوض اليوم",num(data.activity.receipts.total.total)],["الإيراد المثبت قبل الضريبة",num(data.activity.revenue)],["المتبقي على حسابات الغرف",num(data.totals.due)]]
  const balances=data.rows.filter(r=>r.due>0)
  const text=["ملخص السروات · "+data.day+" · ريال يمني", ...figures.map(([l,v])=>l+" "+v),
    ...balances.map(r=>"غرفة "+r.unit+" · المتبقي "+num(r.due)),...actions.map(a=>a.title+" — "+a.detail)].join("\n")
  return <div className="space-y-4">
    <section className="rounded-2xl bg-emerald-950 p-5 text-white">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">ملخص يوم العمل · {data.day} · ريال يمني</h2>
        <button className="rounded-lg border border-white/50 px-3 py-1.5 text-sm" onClick={async()=>{
          try{await navigator.clipboard.writeText(text);setCopied("تم نسخ الملخص")}catch{setCopied("تعذر النسخ")}
        }}>{copied||"نسخ الملخص"}</button>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">{figures.map(([l,v])=><Link key={l} className="rounded-xl bg-white/10 p-3 hover:bg-white/20" to="/assistant?view=report">
        <span className="text-sm">{l}</span><strong className="mt-1 block text-2xl"><bdi>{v}</bdi></strong></Link>)}</div>
      <p className="mt-3 text-sm text-emerald-100">المقبوض يشمل العربون. الإيراد يظهر عند إثبات الرسوم. المتبقي يشمل أرصدة سابقة.</p>
    </section>
    <section className="rounded-xl border bg-white p-4">
      <h2 className="mb-2 font-semibold">ما يحتاج متابعتك الآن</h2>
      {!carried && <p role="alert">تعذّر فحص الورديات السابقة.</p>}
      {!actions.length && <p>لم تظهر حالات عاجلة في البيانات المتاحة.</p>}
      {actions.map((a,i)=><div key={i} className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-100 py-3">
        <div className="min-w-0"><strong className="text-amber-950">{a.title}</strong><p className="mt-1 text-sm text-zinc-600">{a.detail}</p></div>
        <Link className="rounded-lg border border-emerald-800 px-3 py-2 text-sm text-emerald-900" to={a.to}>{a.label}</Link></div>)}
    </section>
    <section className="rounded-xl border bg-white p-4">
      <h2 className="font-semibold">على من المتبقي؟</h2>
      {!balances.length && <p className="text-sm">لا تظهر أرصدة موجبة على حسابات الغرف المعروضة.</p>}
      {balances.map(r=><Link key={r.stay} className="mt-2 flex flex-wrap justify-between gap-2 rounded-lg bg-stone-50 p-3" to={"/reservations?open="+encodeURIComponent(r.stay)}>
        <span>غرفة {r.unit} · {r.discrepancies?"راجع الرصيد":"فتح الحجز"}</span><strong>{num(r.due)} ريال</strong></Link>)}
    </section>
    <Link className="block rounded-lg border bg-white p-3 text-emerald-900" to="/assistant?view=shifts">ورديات يوم العمل · {data.openShifts?.map(s=>s.cashier).join("، ")||"راجع الورديات"}</Link>
  </div>
}

export default function SarawatDaily({ property, updated, view, carried, businessDate }: {property: string; updated: string; view:string; carried?:Carried[]; businessDate:string}) {
  const [periodDates,setPeriodDates]=useState<string[]>()
  const [day, setDay] = useState("")
  const [data, setData] = useState<Report>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    call<Report>("kamra.sarawat_daily.daily", {property, day: day || null, include_review: 1}).then(res => {
      if (active) { setData(res); setFailed(false) }
    }).catch(() => { if (active) { setData(undefined); setFailed(true) } })
    return () => { active = false }
  }, [property, day, updated])
  if(!day && data && data.day!==businessDate)return <p role="alert">تغيّر يوم العمل. حدّث التقرير قبل المراجعة.</p>
  if(data && view==="today")return <Priorities key={updated} data={data} carried={carried}/>
  if(periodDates) return <section className="space-y-4 rounded-xl border bg-white p-5">
    <h2 className="text-lg font-semibold">تقرير المدير المالي لفترة</h2>
    <PeriodPanel property={property} dates={periodDates} back={()=>setPeriodDates(undefined)} />
  </section>
  return <section className="space-y-4 rounded-xl border bg-white p-5">
    {view==="report" && <header className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">تقرير المدير المالي اليومي</h2>
      {data && <button className="rounded-lg border border-emerald-900 px-3 py-2 text-emerald-900" onClick={()=>setPeriodDates(data.dates)}>من تاريخ إلى تاريخ</button>}
      {data && <select className="rounded-lg border p-2" aria-label="يوم التقرير" value={day} onChange={e=>{setDay(e.target.value); setData(undefined)}}>
        {data.dates.map((d,i)=><option key={d} value={i ? d : ""}>{d} · {i ? "مقفل" : "يوم العمل الجاري"}</option>)}
      </select>}
    </header>}
    {!data ? failed ? <p role="alert">تعذر تحميل التقرير. لم تُحتسب أي أرقام. <button className="underline" onClick={()=>setDay("")}>العودة لليوم الجاري</button></p> : <p>جارٍ مطابقة الحسابات…</p> : <>
      <p className="text-sm text-zinc-600">{data.day} · ريال يمني · {day ? "يوم مقفل" : "تقرير مبدئي قبل الإقفال"} · للقراءة فقط</p>
      {["audit","advances","report"].includes(view)&&<section className="space-y-2" dir="rtl">
        <h3 className="font-semibold">مراجعة ما بعد التدقيق الليلي · ERPNext</h3>
        <p className="text-xs">يُفحص اليوم بعد إقفاله فقط. المقدمات مرتبطة بالإقامة وقد تظهر لأكثر من ليلة. لا تجمعها ولا تُعد التحصيل.</p>
        {!data.postAudit?.length && <p>بانتظار أول تدقيق مكتمل.</p>}
        {data.postAudit?.map(r=><div key={r.day} className="space-y-2 rounded-lg border p-3">
          <strong>{r.day} · {r.issues.length?"تحتاج مراجعة":r.pending.length?"مقدمات لحجوزات قائمة":"مطابق"}</strong>
          {r.checked && <><p>إيراد كَمرا {num(r.revenue ?? null)} · الدفعات المقدمة {num(r.advances ?? null)} · ثبتت تسويتها {num(r.settled ?? null)} ريال</p>
            <p className="text-xs">وقت الفحص {r.checked}</p></>}
          {r.issues.length > 0 && <div role="alert" className="rounded-lg bg-red-50 p-3 text-red-950">
            <strong>تحتاج مراجعة ({r.issues.length})</strong>
            {r.issues.map((s,i)=><p key={i}>{s}</p>)}
            <p>طابق السند والفاتورة مع قيد التسوية في ERPNext قبل أي إجراء. لا تكرر التحصيل.</p>
          </div>}
          {r.pending.length > 0 && <details open={view==="advances"} className="rounded-lg bg-zinc-50 p-3">
            <summary className="cursor-pointer">مقدمات لحجوزات قائمة ({r.pending.length}) · للمتابعة عند المغادرة</summary>
            <p>هذه دفعات مسجلة. لا تطلبها من النزيل مرة أخرى.</p>
            {r.pending.map((s,i)=><p key={i}>{s}</p>)}
          </details>}
        </div>)}
      </section>}
      {view==="shifts" && !day && !data.auto && <div className={data.holds.length ? "rounded-lg bg-amber-50 p-3" : "rounded-lg bg-green-50 p-3"}>
        <strong>إقفال يوم أمس الساعة 11 صباحًا بتوقيت اليمن · الاعتماد اليدوي لفارس فقط</strong>
        <p>تستمر الورديات المفتوحة بتاريخها وعهدتها بعد مطابقة الحركات دون جرد أو استلام نقدي. يتوقف التحصيل عليها بعد انتقال يوم العمل.</p>
        <div role="alert">{data.holds.some(h=>!/^ورديات مفتوحة [(][0-9]+[)]$/.test(h)) ? "الإقفال معلّق حتى معالجة الموانع المالية" : data.holds.length ? "الورديات التالية تخضع للمطابقة عند الإقفال التلقائي." : "لا توجد فروقات مالية مانعة في التقرير. أكمل قائمة التدقيق قبل الاعتماد."}</div>
        {data.holds.map(h=><div key={h}>• {h}</div>)}
        {data.openShifts?.map(s=><p key={s.session}>أمين الصندوق · <bdi>{s.cashier}</bdi> · الوردية <bdi>{s.session}</bdi></p>)}
        <Link className="underline" to={`/end-of-day/${encodeURIComponent(property)}`}>مراجعة التدقيق الليلي</Link>
      </div>}
      {view==="shifts" && data.auto && <p role="alert" className="rounded-lg bg-amber-50 p-3">إعداد التدقيق التلقائي في نظام الفندق مفعّل. لا ينفّذ المدير المالي إقفالًا أو ترحيلًا.</p>}
      {view==="report" && data.majlisPreview && <section dir="rtl" className="rounded-xl border bg-white p-4 text-sm">
        <div className="flex flex-wrap justify-between gap-2 font-semibold">
          <h3>المجالس المشغولة · {data.majlisPreview.rows.length}</h3>
          <span>الإجمالي · <ExpectedDue value={data.majlisPreview.total} /></span>
        </div>
        {data.majlisPreview.rows.map(m=><p key={m.stay} className="mt-2 border-t pt-2">
          مجلس {m.unit} · <bdi>{m.stay}</bdi> · <ExpectedDue value={m.due} />
          {m.end && <span className="block">موعد المغادرة بتوقيت اليمن · <bdi>{m.end} 04:00</bdi></span>}
          {m.timing === "overdue" && <strong className="block text-red-800">تجاوز موعده في يوم سابق. لن يغادر تلقائيًا. تحقّق من الإخلاء وطابق الفاتورة والسند قبل اعتماد المغادرة.</strong>}
          {m.timing === "review" && <strong className="block text-amber-900">حل موعد المغادرة وما زال المجلس مشغولًا في النظام. راجع تنبيهات المغادرة والرسوم قبل أي إجراء.</strong>}
          {(!m.timing || m.timing === "unknown") && <span className="block">موعد المغادرة غير متاح. راجع الحجز.</span>}
        </p>)}
        <p className="mt-2 text-xs text-zinc-600">تقدير وقت العرض بعد خصم الدفعات المسجلة، يشمل الرسوم غير المثبتة ولا يضاف إلى الإيراد أو المقبوضات.</p>
      </section>}
      {view==="report" && <>
      <ActivitySummary data={data} />
      <h3 className="font-semibold">الغرف والأجنحة · {data.occupied} وحدات مؤجرة</h3>
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-3">
        {([["received","مقبوضات اليوم مع العربون"],["refund","المسترد اليوم"],["discount","خصم الاستقبال المسجل"],["allowance","خصومات وتسويات أخرى"],["due","المتبقي حاليًا"],["credit","أرصدة دائنة حاليًا"]] as const).map(([k,label])=>
          <div key={k} className="rounded-lg bg-zinc-50 p-3"><div className="text-xs text-zinc-600">{label}</div><strong dir="ltr">{num(data.totals[k])}</strong></div>)}
      </div>
      <p className="text-sm text-zinc-600">تخص الأرصدة حسابات الإقامات المعروضة وقت القراءة، بما فيها الخدمات. سعر الليلة بعد خصم الاستقبال. لا يُطرح الخصم مجددًا.</p>
      {data.rows.length ? <div className="overflow-x-auto"><table className={grid}>
        <thead><tr>{["الوحدة","الحجز","سعر الليلة","خصم الليلة","إيراد مسجل","المقبوض","المسترد","المتبقي الآن","دائن الآن","ملاحظة"].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{data.rows.map(r=><tr key={r.stay}><td>{r.unit} · {r.code}</td><td dir="ltr">{r.stay}</td>
          {[r.nightly,r.offered,r.rental,r.received,r.refund,r.due,r.credit].map((x,i)=><td dir="ltr" key={i}>{num(x)}</td>)}
          <td>{!r.folios ? "حساب غير متاح" : r.discrepancies ? "فرق في الرصيد" : !r.occupied ? "حركة أو مغادرة" : !r.rental ? "راجع رسم الليلة" : "إقامة"}</td></tr>)}</tbody>
      </table></div> : <p>لا توجد إقامات أو حركات غرف ضمن نطاق اليوم.</p>}
      </>}
      {["report","audit"].includes(view) && <details className="rounded-xl border p-3"><summary className="cursor-pointer font-semibold">تفاصيل مطابقة ERPNext</summary>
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
      <p className="text-xs leading-6 text-zinc-600">تُطابق الرسوم حسب تاريخ الترحيل قبل الضريبة. تُحتسب القاعة بتاريخ فاتورة الإيجار المرتبطة، والتذاكر من التذاكر الصادرة. لا تُضاف المقبوضات إلى الإيراد. الشرطة تعني أن البيانات غير متاحة.</p></details>}
    </>}
  </section>
}
