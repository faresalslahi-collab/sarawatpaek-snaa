import ManagerDesk from "../components/ManagerDesk"
import OwnerTransferAlerts from "../components/OwnerTransferAlerts"
import OwnerShiftInbox from "../components/OwnerShiftInbox"
import SarawatDaily from "./SarawatDaily"
import { useCallback, useEffect, useRef, useState } from "react"
import { call } from "../lib/api"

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
        setMessage("")
      } else void refresh()
    }
    document.addEventListener("visibilitychange", visibility)
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", visibility) }
  }, [refresh])
  const button = "rounded-lg bg-brand-700 px-4 py-2 text-white disabled:opacity-40"
  return <main dir="rtl" className="mx-auto max-w-4xl space-y-5 text-right">
    <header className="flex items-center justify-between gap-3">
      <div><h1 className="text-xl font-semibold">المدير الذكي</h1>
        <p className="text-sm text-zinc-600">للمالك فقط · فحص كل خمس دقائق وتحديث الشاشة كل دقيقة</p></div>
      <button className={button} onClick={refresh}>تحديث</button>
    </header>
    {error ? <p role="alert">تعذرت قراءة البيانات. تحقق من الاتصال وصلاحية المراجع المالي.</p> : !info ? <p>جارٍ التحقق…</p> : <>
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
      <section className="space-y-3 rounded-xl border bg-white p-5">
        <h2 className="font-semibold">دردشة OpenAI</h2>
        {!info.configured ? <p>لم يكتمل إعداد الاتصال. تعمل المراقبة محليًا.</p> :
          <form className="space-y-3" onSubmit={async e => {
            e.preventDefault()
            if (busy || !message.trim()) return
            const current = generation.current
            setBusy(true); setAnswer("")
            try {
              const reply = await call<string>("kamra.sarawat_monitor.question", { property, message })
              if (current === generation.current) setAnswer(reply)
            }
            catch { if (current === generation.current) setAnswer("تعذر الحصول على إجابة. تحقق من صلاحية الدردشة والاتصال بالمزوّد.") }
            finally { setBusy(false) }
          }}>
            <p>يُرسل نص السؤال فقط إلى OpenAI وقد تُحتسب تكلفة. تجنب الأسماء والمراجع والمفاتيح. لا تستطيع الدردشة تنفيذ أي عملية.</p>
            <textarea aria-label="السؤال" className="w-full rounded-lg border p-3" value={message} maxLength={1200} onChange={e => setMessage(e.target.value)} />
            <button className={button} disabled={busy || !message.trim()}>{busy ? "جارٍ الإرسال…" : "إرسال السؤال إلى OpenAI"}</button>
            <p aria-live="polite" className="whitespace-pre-wrap">{answer}</p>
          </form>}
      </section>
    </>}
  </main>
}
