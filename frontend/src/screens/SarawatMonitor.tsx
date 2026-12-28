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
type Info = { date: string; configured: boolean; counts: Record<keyof typeof labels | "open", number> }
export default function SarawatMonitor({ property }: { property: string }) {
  const [info, setInfo] = useState<Info>()
  const [time, setTime] = useState("")
  const [error, setError] = useState(false)
  const [smart,setSmart] = useState(false)
  const [message, setMessage] = useState("")
  const [answer, setAnswer] = useState("")
  const [busy, setBusy] = useState(false)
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
        setMessage(""); setSmart(false)
      } else void refresh()
    }
    document.addEventListener("visibilitychange", visibility)
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", visibility) }
  }, [refresh])
  async function inquire(text:string, classify=false) {
    if (!text.trim() || busy) return
    const current=generation.current
    setBusy(true); setAnswer(""); setMessage(text)
    try {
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
  return <main dir="rtl" className="mx-auto max-w-4xl space-y-5 text-right">
    <header className="flex items-center justify-between gap-3">
      <div><h1 className="text-xl font-semibold">المدير الذكي</h1>
        <p className="text-sm text-zinc-600">للمالك فقط · فحص كل خمس دقائق وتحديث الشاشة كل دقيقة</p></div>
      <button className={button} onClick={refresh}>تحديث</button>
    </header>
    {error ? <p role="alert">تعذرت قراءة البيانات. تحقق من الاتصال وصلاحية المراجع المالي.</p> : !info ? <p>جارٍ التحقق…</p> : <>
      <section className="space-y-3 rounded-xl border border-emerald-200 bg-white p-4">
        <h2 className="font-semibold">اسأل المدير المالي</h2>
        <p className="text-sm text-zinc-600">قراءة مباشرة ليوم العمل الجاري · لا يُنفّذ تحصيلًا أو ترحيلًا أو إقفالًا.</p>
        <div className="flex flex-wrap gap-2">
          {["أولويات اليوم","فسّر فرق التحصيل والإيراد","ملخص اليوم","التحصيل والمصروفات","تدقيق ERPNext","العهد والحوالات","أرصدة الغرف","الحضور"].map(q=>
            <button key={q} disabled={busy} className="rounded-full border bg-emerald-50 px-3 py-2 text-sm text-emerald-900" onClick={()=>void inquire(q)}>{q}</button>)}
        </div>
        <form className="space-y-3" onSubmit={e=>{e.preventDefault();void inquire(message,smart && info.configured)}}>
          <textarea rows={2} dir="auto" aria-label="سؤال المدير المالي" placeholder="ماذا أراجع الآن؟ لماذا التحصيل أعلى من الإيراد؟" className="w-full rounded-lg border p-3" disabled={busy} maxLength={500} value={message} onChange={e=>{setMessage(e.target.value);setAnswer("")}}/>
          {info.configured && <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" checked={smart} disabled={busy} onChange={e=>setSmart(e.target.checked)}/>
            استخدام OpenAI لاختيار التقرير عند إرسال سؤالي. يُرسل نص السؤال فقط وقد تُحتسب تكلفة. تجنّب البيانات الشخصية والأسرار.
          </label>}
          <button className={button} disabled={busy || !message.trim()}>{busy?"جارٍ فحص السجلات…":smart && info.configured?"اسأل بمساعدة OpenAI":"اسأل داخل كامرا"}</button>
          <div aria-live="polite" className="space-y-3">
            {answer && answer.split("\n\n").map((part,i)=>{
              const [title,...body]=part.split("\n")
              const priority=title==="أولويات المراجعة"
              return <section key={i} className={"min-w-0 break-words rounded-xl p-3 text-sm leading-7 tabular-nums "+(priority?"bg-amber-50 text-amber-950":"bg-zinc-50")}>
                <h3 className="font-semibold">{title}</h3>
                {body.map((line,j)=><p className="mt-1 border-t border-black/5 pt-1" key={j}>{line}</p>)}
              </section>
            })}
          </div>
        </form>
      </section>
      <section className="rounded-xl border bg-white p-5">
        <h2 className="font-semibold">يوم العمل {info.date} · الورديات المفتوحة {info.counts.open}</h2>
        <p className="my-2 text-sm text-zinc-600">آخر تحديث {time} · تشمل الحوالات جميع الأيام. تخص فروقات الورديات والتذاكر يوم العمل الحالي.</p>
        <div aria-live="polite" className="grid gap-3 sm:grid-cols-2">
          {(Object.keys(labels) as (keyof typeof labels)[]).map(k =>
            <div key={k} className={"flex justify-between rounded-lg p-4 " + (info.counts[k] ? "bg-amber-50 text-amber-900" : "bg-zinc-50")}>
              {labels[k]}<strong>{info.counts[k]}</strong>
            </div>)}
        </div>
        <p className="mt-3 text-sm">راجع حالة الترحيل قبل أي إجراء. لا تعِد التحصيل بناءً على التنبيه.</p>
      </section>
      <ManagerDesk property={property} updated={time} />
      <div id="finance-review" />
      <OwnerTransferAlerts key={property} property={property} />
      <OwnerShiftInbox property={property} />
      <SarawatDaily property={property} updated={time} />
    </>}
  </main>
}
