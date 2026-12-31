import {OwnerBrief} from "../components/RentalSales"
import RentalSales from "../components/RentalSales"
import {ProviderPanel,RoleChecks,financeAI,type Advice} from "../components/FinanceAI"
import FinanceDesk from "../components/FinanceDesk"
import LateInvoices from "../components/LateInvoices"
import { Link, useLocation, useNavigate } from "react-router-dom"
import OwnerClose, { type Proposal } from "../components/OwnerClose"
import ManagerDesk from "../components/ManagerDesk"
import OwnerTransferAlerts from "../components/OwnerTransferAlerts"
import OwnerShiftInbox from "../components/OwnerShiftInbox"
import SarawatDaily from "./SarawatDaily"
import { useCallback, useEffect, useRef, useState } from "react"
import { call, frappeFetch } from "../lib/api"

const labels = {
  pending: "حوالات بانتظار المراجعة",
  approved: "حوالات معتمدة بلا ترحيل مؤكد",
  variance: "فروقات صندوق بانتظار المعالجة",
  tickets: "ورديات بإجمالي تذاكر غير مطابق",
}
type CarriedShift = { session: string; day: string; cashier: string | null; expected: number | null }
type Info = { carried?: CarriedShift[]; date: string; configured: boolean; counts: Record<keyof typeof labels | "open", number> }
export default function SarawatMonitor({ property }: { property: string }) {
  const location = useLocation()
  const navigate = useNavigate()
  const views = [["today","أولوياتي"],["brief","تقرير المدير اليومي"],["rentals","مبيعات الغرف"],["ask","اسأل المدير المالي"],["shifts","الورديات"],["transfers","الحوالات"],["invoices","المغادرات والفواتير"],["audit","التدقيق"],["advances","المقدمات"],["report","التقارير"],["manager","تنبيهات المدير"]]
  const requested = new URLSearchParams(location.search).get("view")
  const view = views.find(([key])=>key===requested)?.[0] || (location.hash==="#finance-review"?"audit":"today")
  const [info, setInfo] = useState<Info>()
  const [time, setTime] = useState("")
  const [error, setError] = useState(false)
  const [linked,setLinked] = useState(false)
  const [advice,setAdvice] = useState<Advice>()
  const [smart,setSmart] = useState(false)
  const [message, setMessage] = useState("")
  const [answer, setAnswer] = useState("")
  const [plan,setPlan]=useState<Proposal>()
  const [busy, setBusy] = useState(false)
  const [copyState, copied] = useState("")
  useEffect(()=>{setAdvice(undefined);setPlan(undefined);copied("");setAnswer("");setMessage("");setSmart(false)},[view,property])
  const lock = useRef(false)
  const generation = useRef(0)
  const refresh = useCallback(async () => {
    if (lock.current || document.hidden) return
    const current = generation.current
    lock.current = true
    try {
      const data = await call<Info>("kamra.sarawat_monitor.overview", { property })
      if (current !== generation.current) return
      setInfo(data)
      setTime(new Date().toLocaleTimeString("ar"))
      setError(false)
    } catch {
      if (current !== generation.current) return
      setInfo(undefined)
      setAnswer("")
      setError(true)
    } finally { if (current === generation.current) lock.current = false }
  }, [property])
  useEffect(() => {
    void refresh()
    const id = window.setInterval(refresh, 60000)
    const visibility = () => {
      if (document.hidden) {
        generation.current++
        lock.current = false
        setInfo(undefined)
        setAnswer("")
        setPlan(undefined); setMessage(""); setSmart(false)
      } else void refresh()
    }
    document.addEventListener("visibilitychange", visibility)
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", visibility) }
  }, [refresh])
  const [contextDay,setContextDay]=useState("")
  const [tracking,setTracking]=useState("")
  const [expanded,setExpanded]=useState(false)
  useEffect(()=>{setContextDay("");setTracking("");setExpanded(false)},[property,view,info?.date])
  const discountDay=answer.match(/^خصومات (\d{4}-\d{2}-\d{2}) ·/)?.[1]
  const [lastDiscount,rememberDiscount]=useState("")
  useEffect(()=>{rememberDiscount("")},[property,view,info?.date])
  const gapDay=answer.match(/^التحصيل .* في (\d{4}-\d{2}-\d{2})\./)?.[1]
  useEffect(()=>{
    if(discountDay){setContextDay(discountDay);return}
    if(!gapDay || !info || document.hidden) return
    setContextDay(gapDay)
    let cancelled=false, pending=false
    const timer=window.setInterval(async()=>{
      if(document.hidden || pending) return
      pending=true
      try {
        const result=await frappeFetch<{message:string}>("/api/method/kamra.sarawat_advisor.inquiry",{
          method:"POST",body:JSON.stringify({property,message:"فسر فرق التحصيل والإيراد من السندات بتاريخ "+gapDay,smart:0})
        })
        if(cancelled || document.hidden) return
        if(!result.message?.startsWith("التحصيل ")) throw new Error()
        if(result.message!==answer){setAdvice(undefined);setAnswer(result.message)}
        setTracking((result.message===answer?"آخر فحص محلي ":"تغيّرت النتيجة ") + new Date().toLocaleTimeString("ar"))
      } catch {if(!cancelled)setTracking("تعذر التحديث، المعروض آخر نتيجة سابقة")}
      finally {pending=false}
    },60000)
    return ()=>{cancelled=true;window.clearInterval(timer)}
  },[gapDay,discountDay,property,answer,info?.date])
  async function inquire(text:string, classify=false) {
    if (!text.trim() || busy) return
    const phrase=text.replace(/[٠-٩]/g,d=>String(d.charCodeAt(0)-1632)).replace(/[أإآ]/g,"ا")
    if(info && /غرف/.test(phrase) && /تاجر|اجرنا|اجرت|تاجير|اسعار|مبيعات|المؤجر/.test(phrase) && !/اعتمد|سجل|نفذ|احجز|اقفل|اغلق/.test(phrase)){
      const currentDay=new Date(info.date+"T00:00:00Z")
      const full=phrase.match(/\d{4}-\d{2}-\d{2}/)?.[0]
      const num=phrase.match(/يوم\s*(\d{1,2})(?!\d)/)?.[1]
      if(num && +num>currentDay.getUTCDate()){currentDay.setUTCDate(1);currentDay.setUTCMonth(currentDay.getUTCMonth()-1)}
      if(num)currentDay.setUTCDate(+num)
      else if(/امس|البارح/.test(phrase))currentDay.setUTCDate(currentDay.getUTCDate()-(/قبل امس/.test(phrase)?2:1))
      const date=full||currentDay.toISOString().slice(0,10)
      if((num&&!full&&currentDay.getUTCDate()!==+num)||date>info.date||(!full&&!num&&/\d|شهر|اسبوع/.test(phrase))){setAnswer("حدّد يومًا واحدًا بصيغة سنة-شهر-يوم.");return}
      setAnswer("");setMessage("");navigate("/assistant?view=rentals&day="+date);return
    }
    const follow=text.trim().replace(/[؟?]+$/,"")
    const details=/^(?:هات|وريني|اعرض|أرني|وين|طلع لي|اريد|أريد)?\s*(?:السندات|التفاصيل|الفواتير|المراجع|سنداتها)$/.test(follow)
    const repeat=/^(?:ليش|كيف حسبتها|من وين جاء الفرق|ايش السبب|وش السبب|وضح أكثر|اختصر|راجعها)$/.test(follow)
    const local=phrase.replace(/[ـً-ْ]/g,"").replace(/[؟?]+$/,"").trim()
    const dated=/امس|البارح|اليوم|يوم\s*\d|شهر|اسبوع|\d[/-]\d/.test(local)
    const more=!!contextDay && !!lastDiscount && (details || repeat || /^(?:طيب\s*)?(?:مين|من|ليش|ايش|وش|وين|هات|كم|ومن|وليش|ومين|وايش|والسبب|السبب|لماذا)/.test(local) && /اعتمد|طلب|سبب|وافق|السند|المبلغ|ليش/.test(local))
    const discountQuery=/خصم|خصومات|تخفيض/.test(local) && /مين|من |ليش|سبب|خصمها|اعتمدها|تفاصيل الخصومات|راجع الخصومات/.test(local)
    if(discountQuery || more){
      const query=discountQuery?text:"تفاصيل الخصومات"
      const base=more && !discountQuery && !dated?lastDiscount:query
      text=base+(contextDay&&!dated&&!/\d{4}-\d{2}-\d{2}|امس|أمس|اليوم|يوم\s*\d/.test(base)?" بتاريخ "+contextDay:"")
      rememberDiscount(text)
      classify=false
    }else rememberDiscount("")
    if(!more && !discountQuery && contextDay && (details || repeat)) text="فسر فرق التحصيل والإيراد من السندات بتاريخ "+contextDay
    else if(contextDay && /^و\s*(?:أمس|امس|اليوم|يوم \d{1,2})$/.test(follow)) text="فسر فرق التحصيل والإيراد من السندات "+follow.slice(1)
    setExpanded(!!contextDay && details)
    setContextDay("");setTracking("")
    const current=generation.current
    setAdvice(undefined); copied(""); setPlan(undefined); setBusy(true); setAnswer(""); setMessage(discountQuery || more ? follow : text)
    try {
      const command=text.trim().replace(/[٠-٩]/g,d=>String(d.charCodeAt(0)-1632))
      const routes:Record<string,string> = {
        "العهدة":"/cashier/custody", "العهد":"/cashier/custody", "تسليم العهدة":"/cashier/custody",
        "المغادرات":"/assistant?view=invoices","الفواتير المتأخرة":"/assistant?view=invoices",
        "الحوالات":"/assistant?view=transfers","الورديات":"/assistant?view=shifts",
        "المقدمات":"/assistant?view=advances","التدقيق":"/assistant?view=audit",
        "الخصومات":"/allowances","الأولويات":"/assistant?view=today"
      }
      const target=command.match(/^(?:افتح|أفتح|اعرض|عرض) (.+)$/)?.[1]
      if(target && Object.prototype.hasOwnProperty.call(routes,target)){ navigate(routes[target]); return }
      // A copied hint is neither a dated report request nor approval.
      if (/^لم يُنفّذ أي إقفال\. للمعاينة اكتب/.test(command)) {
        setMessage("")
        setAnswer("هذه رسالة إرشادية. اضغط «معاينة إقفال اليوم» لعرض الموانع دون إقفال.")
        return
      }
      if (/^(?:اعتمد|أعتمد|وافق|صحح|صحّح|نفذ|نفّذ|سجل|سجّل|استلم|رحل|رحّل|احذف|حوّل|حول|خصم لي)/.test(command) && !/إقفال|اقفال/.test(command)) {
        setAnswer("لم تُسجّل أي حركة. اختر المستند من قائمة المتابعة وراجعه قبل الاعتماد.\nالعهدة والحوالات · راجع الوردية والسند.\nالخصم · راجع الفاتورة والسبب.")
        return
      }
      if (/^اعتمد/.test(command)) {
        setAnswer("لم يُنفّذ الإقفال. اضغط معاينة إقفال اليوم ثم اكتب عبارة الاعتماد في خانة التأكيد داخل المعاينة.")
        return
      }
      if (/^(?:أقفل|اقفل|أغلق|اغلق|إقفال|اقفال|إغلاق|اغلاق)/.test(command) || /وأقفل|واقفل|وأغلق|واغلق/.test(command)) {
        const day=info?.date
        const match=command.match(/^(?:أقفل|اقفل|أغلق|اغلق|إقفال|اقفال|إغلاق|اغلاق)(?: (?:اليوم|يوم العمل|يوم))?(?: (\d{1,2}|\d{2}-\d{2}-\d{4}|\d{4}-\d{2}-\d{2}))?$/)
        if (!day || !match || (match[1] && match[1]!==day && match[1]!==day.split("-").reverse().join("-") && Number(match[1])!==Number(day.slice(-2)))) {
          setAnswer("تعذرت مطابقة الطلب مع يوم العمل الحالي. اضغط «معاينة إقفال اليوم» لعرض الموانع دون إقفال.")
          return
        }
        const {message:p}=await frappeFetch<{message:Proposal}>("/api/method/kamra.sarawat_owner_command.preview",{
          method:"POST",body:JSON.stringify({property,day})
        })
        if (current===generation.current && p.day===day) setPlan(p)
        return
      }
      if(classify){
        const advice=await financeAI<Advice>("assist",{property,message:text})
        if(current===generation.current){setAdvice(advice);setAnswer(advice.answer)}
        return
      }
      const result=await frappeFetch<{message:string}>("/api/method/kamra.sarawat_advisor.inquiry", {
        method:"POST",body:JSON.stringify({property,message:text,smart:classify?1:0})
      })
      if (!result.message || typeof result.message!=="string") throw new Error()
      if (current===generation.current) setAnswer(result.message)
    } catch {
      if (current===generation.current) setAnswer("تعذرت قراءة التقرير المباشر. تحقّق من الاتصال وصلاحية الحساب ثم حاول مجددًا.")
    } finally { setBusy(false) }
  }
  const button = "rounded-lg bg-brand-700 px-4 py-2 text-white disabled:opacity-40"
  return <main dir="rtl" className="mx-auto max-w-5xl space-y-3 text-right">
    <header className="flex items-center justify-between gap-3">
      <div><h1 className="text-xl font-semibold">المدير المالي</h1>
        <p className="text-sm text-zinc-600">يوم العمل {info?.date || "—"} · آخر تحديث {time || "—"}</p></div>
      <button className={button} onClick={refresh}>تحديث</button>
    </header>
    <nav aria-label="أقسام المدير المالي" className="flex gap-1 overflow-x-auto pb-1 whitespace-nowrap">
      {views.map(([key,label])=><Link key={key} aria-current={view===key?"page":undefined} to={"/assistant?view="+key}
        className={"rounded-lg border px-3 py-2 text-sm "+(view===key?"bg-emerald-950 text-white":"bg-white hover:border-emerald-800")}>{label}</Link>)}
    </nav>
    {error ? <p role="alert">تعذرت قراءة البيانات. تحقق من الاتصال وصلاحية المراجع المالي.</p> : !info ? <p>جارٍ التحقق…</p> : <>
      {view==="brief" && <OwnerBrief key={location.search+info.date+time} property={property} initial={new URLSearchParams(location.search).get("day")||""} current={info.date}/>}
      {view==="rentals" && <RentalSales key={location.search+info.date} current={info.date} property={property} initial={new URLSearchParams(location.search).get("day")||""}/>}
      {view==="today" && !answer && !plan && <RentalSales key={info.date} current={info.date} property={property} initial="" mini/>}
      <section className="space-y-3 rounded-xl border border-emerald-200 bg-white p-4">
        <h2 className="font-semibold">اسأل المدير المالي</h2>
        <p className="text-xs text-zinc-600">الأرقام من سجلات الفندق. الاعتماد المالي لك وحدك. أزرار التقارير تعمل محليًا.</p>
        <ProviderPanel key={property} property={property} ready={setLinked}/>
        <details><summary className="cursor-pointer text-sm">أين أراجع الفواتير والعهد والخصومات؟</summary><p className="text-sm text-zinc-600">اختر سؤالًا لقراءة السجلات أو افتح إجراءً للمراجعة. لا يُنفّذ الإقفال بمجرد السؤال.</p>
        <div className="flex flex-wrap gap-3 text-sm font-medium text-emerald-900 underline">
          <Link to="/assistant?view=invoices">مراجعة الفواتير المتأخرة</Link>
          <Link to="/cashier/custody">مراجعة العهد</Link>
          <Link to="/allowances">طلبات الخصم</Link>
        </div></details>
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy || !!plan} className="rounded-full border bg-amber-50 px-3 py-2" onClick={()=>void inquire("أقفل يوم "+info.date)}>معاينة إقفال اليوم</button>
          <button type="button" disabled={busy || !!plan} className="rounded-lg border border-emerald-700 px-3 py-2 text-sm" onClick={()=>void inquire("راجع إقفال أمس")}>راجع يوم العمل السابق</button>
          {["أولويات اليوم","فسّر فرق التحصيل والإيراد","فسّر فرق أمس من السندات","أداء الاستقبال اليوم","أداء الاستقبال أمس","العهد لكل الأيام"].map(q=>
            <button type="button" key={q} disabled={busy || !!plan} className="rounded-lg border px-2 py-1 text-sm" onClick={()=>void inquire(q)}>{q}</button>)}
          <details><summary className="cursor-pointer p-2 text-sm font-semibold">أسئلة أخرى</summary>
          {["تحصيل أمس","مقارنة الأسبوع","مقارنة الشهر","حالة واتساب","ملخص اليوم","التحصيل والمصروفات","تدقيق ERPNext","العهد والحوالات","أرصدة الغرف","الحضور"].map(q=>
            <button key={q} disabled={busy || !!plan} className="rounded-full border bg-emerald-50 px-3 py-2 text-sm text-emerald-900" onClick={()=>void inquire(q)}>{q}</button>)}
          </details>
        </div>
        {plan && plan.day===info.date ? <OwnerClose plan={plan} property={property} dismiss={()=>{setPlan(undefined);setMessage("")}} done={msg=>{setAdvice(undefined);setPlan(undefined);setAnswer(msg);setMessage("");void refresh()}}/> :
        <form className="space-y-3" onSubmit={e=>{e.preventDefault();void inquire(message,smart && linked)}}>
          <textarea rows={1} dir="auto" aria-label="سؤال المدير المالي" placeholder="اسأل مثلًا «ليش فرق أيمن؟» أو «كم حصلنا أمس؟» أو «هل عبدالواحد سلّم؟»" className="w-full rounded-lg border p-3" disabled={busy} maxLength={500} value={message} onChange={e=>{setMessage(e.target.value)}}/>
          {linked && <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" checked={smart} disabled={busy} onChange={e=>setSmart(e.target.checked)}/>
            تحليل سؤالي مع OpenAI ثم التدقيق والتجهيز داخل كامرا. يُرسل نص السؤال بعد حجب الأرقام وأسماء الموظفين المعروفة، دون إرسال السجلات. قد تُحتسب تكلفة. لا تكتب أسماء النزلاء أو الأسرار.
          </label>}
          <button className={button} disabled={busy || !message.trim()}>{busy?"جارٍ فحص السجلات…":smart && linked?"اسأل بمساعدة OpenAI":"اسأل داخل كامرا"}</button>
          <div aria-live="polite" className="space-y-3">
            {answer && <div className="flex items-center justify-between gap-2">
              <strong>نتيجة المراجعة</strong><button className="underline" type="button" onClick={()=>{setAnswer("");setMessage("");setContextDay("")}}>إغلاق النتيجة</button>
              <button type="button" className="rounded-lg border px-3 py-2 text-sm" onClick={async()=>{
                try {await navigator.clipboard.writeText(answer);copied("تم النسخ")} catch {copied("تعذر النسخ. حدد النص يدويًا")}
              }}>{copyState || "نسخ النتيجة"}</button></div>}
            {answer && <Answer key={answer} text={answer} expanded={expanded}/>}
            {contextDay && <p className="text-xs">متابعة {contextDay} · اسأل «من خصمها وليش؟» أو «هات السندات» {gapDay && (tracking || "· تُراجع السندات محليًا كل دقيقة أثناء عرض النتيجة")}</p>}
            {answer && <details key={answer}><summary className="cursor-pointer text-sm">متابعة المراجعة</summary><nav aria-label="متابعة النتيجة" className="flex flex-wrap gap-3 text-sm text-emerald-900 underline">
              <Link to="/assistant?view=today" onClick={()=>{setAnswer("");setMessage("")}}>قائمة المتابعة</Link>
              {/عهد|وردي|صندوق|التسليم|المعدود/.test(answer) && <Link to="/cashier/custody">تفاصيل العهدة</Link>}
              {/سند|مطابق|فرق/.test(answer) && <Link to="/assistant?view=shifts">سندات الورديات</Link>}
              {/مقدم|تسوية|تدقيق/.test(answer) && <Link to="/assistant?view=audit">فحص التسوية</Link>}
              {/غرفة|فاتورة|مغادرة/.test(answer) && <Link to="/assistant?view=invoices">متابعة المغادرات</Link>}
              {/حوال|تحويل/.test(answer) && <Link to="/assistant?view=transfers">مراجعة الحوالات</Link>}
              {/خصم/.test(answer) && <Link to="/allowances">مراجعة الخصم</Link>}
              {/الفترة|إيراد|تحصيل/.test(answer) && <Link to="/assistant?view=report">تفاصيل التقرير</Link>}
            </nav></details>}
            {answer && advice && <RoleChecks result={advice} preview={()=>void inquire("أقفل يوم "+info.date)}/>}

          </div>
        </form>}
      </section>
      {view==="today" && !plan && !answer && !busy && <FinanceDesk key={property+info.date} day={info.date} property={property} close={()=>void inquire("أقفل يوم "+info.date)} previous={()=>void inquire("راجع إقفال أمس")}/>}
      {view==="invoices" && <LateInvoices key={property} property={property} updated={time} />}
      {view==="shifts" && <>
      <section className="rounded-xl border bg-white p-5">
        <h2 className="font-semibold">يوم العمل {info.date} · الورديات المفتوحة اليوم {info.counts.open}</h2>
        <section aria-label="الورديات المرحلة" className="my-3 rounded-lg border p-3 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">ورديات مفتوحة من أيام سابقة {info.carried?.length ?? "—"}</h3>
            <Link className="text-brand-700 underline" to="/cashier/custody">مراجعة العهد</Link>
          </div>
          {!info.carried ? <p role="alert">تعذرت قراءة الورديات السابقة. راجع العهد.</p> :
            info.carried.length > 0 && <>
              <ul className="my-2 space-y-2">
                {info.carried.map(row => <li key={row.session} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 p-3">
                  <div>
                    <strong><bdi>{row.cashier || "صندوق غير محدد"}</bdi></strong> · <bdi>{row.day}</bdi>
                    <div className="text-xs text-zinc-600">الوردية <bdi>{row.session}</bdi></div>
                  </div>
                  <span>العهدة المتوقعة <strong>{row.expected == null ? "غير متاحة" : row.expected.toLocaleString("en-US")+" ريال"}</strong></span>
                </li>)}
              </ul>
              <p className="text-zinc-600">المبالغ تقديرية بعد استبعاد الرصيد الافتتاحي. لا تُضاف إلى تحصيل اليوم ولا تثبت استلام العهدة.</p>
            </>}
        </section>
        <p className="my-2 text-sm text-zinc-600">آخر تحديث {time} · تشمل الحوالات جميع الأيام. تخص فروقات الورديات والتذاكر يوم العمل الحالي.</p>
        <div aria-live="polite" className="grid gap-3 sm:grid-cols-2">
          {(Object.keys(labels) as (keyof typeof labels)[]).map(k =>
            <Link to={k==="pending"||k==="approved"?"/assistant?view=transfers":"/cashier/sessions"} key={k} className={"flex justify-between rounded-lg p-4 " + (info.counts[k] ? "bg-amber-50 text-amber-900" : "bg-zinc-50")}>
              {labels[k]}<strong>{info.counts[k]}</strong>
            </Link>)}
        </div>
        <p className="mt-3 text-sm">راجع حالة الترحيل قبل أي إجراء. لا تعِد التحصيل بناءً على التنبيه.</p>
      </section>
      <OwnerShiftInbox property={property} />
      </>}
      {view==="manager" && <ManagerDesk property={property} updated={time} />}
      {view==="transfers" && <section className="space-y-3 rounded-xl border bg-white p-4">
        <h2>حوالات بانتظار المراجعة ({info.counts.pending}) · معتمدة دون ترحيل مؤكد ({info.counts.approved})</h2>
        <OwnerTransferAlerts key={property} property={property} />
        <Link to="/cashier/custody" className="underline">مراجعة العهد والحوالات</Link>
      </section>}
      {["today","audit","advances","report","shifts"].includes(view) &&
        <SarawatDaily key={view} view={view} property={property} updated={time} carried={info.carried} businessDate={info.date}/>}
    </>}
  </main>
}

function Answer({text,expanded}:{text:string,expanded?:boolean}){
  const parts=text.split("\n\n")
  const first=parts.find(p=>p.startsWith("أولويات المراجعة\n"))
  const lines=(part:string)=>part.split("\n").filter(Boolean)
  const primary=lines(first||parts[0])
  const rest=parts.filter(p=>p!==(first||parts[0]))
  return <div className="space-y-2 break-words text-sm leading-6">
    <section className="rounded-lg bg-emerald-50 p-3">
      <strong>{primary[0]}</strong>
      {primary.slice(1,6).map((x,i)=><p key={i} className="border-t border-black/5 py-1">{x}</p>)}
      {primary.length>6&&<details><summary className="cursor-pointer">عرض الباقي</summary>{primary.slice(6).map((x,j)=><p key={j}>{x}</p>)}</details>}
    </section>
    {rest.length>0 && <details open={!!expanded}><summary className="cursor-pointer rounded-lg border p-3 font-semibold text-emerald-900">عرض التفاصيل والسندات</summary>
    {rest.map((p,i)=>{
      const [label,...body]=lines(p)
      if(!body.length)return label?<p key={i}>{label}</p>:null
      const compact=first||body.length>6||label==="العهد والحوالات"||primary.length>1
      return <details key={i} open={!!expanded || !compact || rest.length===1} className="rounded-lg border px-3 py-2">
        <summary className="cursor-pointer font-semibold">{label}</summary>
        {body.map((x,j)=><p key={j} className="border-t border-black/5 py-1">{x}</p>)}
      </details>
    })}</details>}
  </div>
}
