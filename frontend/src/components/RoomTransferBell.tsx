import { ApprovedWallet } from "../components/WalletCheck"
import { useCallback, useEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { BellRing, X } from "lucide-react"
import { call } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { serverError } from "../lib/resource"
import { playAlert } from "../lib/sound"

const labels = { Pending: "بانتظار المراجعة", Approved: "معتمدة", Posted: "تم الترحيل", Rejected: "مرفوضة", Blocked: "تحتاج مراجعة مالية" }
const providers: Record<string, string> = { JIB: "جيب", KURAIMI: "الكريمي", ONE_CASH: "ون كاش" }
type Row = {
  name: string; status: keyof typeof labels; collector: string; provider: string
  source_folio: string | null; source_reservation: string; reference: string
  amount: number; currency: string
}
type Preview = { stage: "idle" | "pending" | "approved"; token: string }
type Inbox = { pair?: (Preview & { shown?: boolean }) | null; preview?: Preview; mode: "reviewer" | "collector" | "none"; rows: Row[] }
const endpoint = "kamra.sarawat_room_alerts."
const actionable = (data: Inbox) => data.rows.filter(r =>
  r.status === (data.mode === "reviewer" ? "Pending" : "Approved"))

export default function RoomTransferBell({ property }: { property: string }) {
  const [data, setData] = useState<Inbox>({ mode: "none", rows: [] })
  const [open, setOpen] = useState(false)
  const [confirm, setConfirm] = useState("")
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")
  const [stale, setStale] = useState(false)
  const { ensureUnlocked } = useCashierAuth()
  const seenPreview = useRef("")
  const [previewNotice, setPreviewNotice] = useState("")
  const [previewBusy, setPreviewBusy] = useState(false)
  const prior = useRef(new Set<string>())
  const posted = useRef(new Set<string>())
  const version = useRef(0)
  const submitting = useRef(false)

  const refresh = useCallback(async () => {
    if (document.hidden || submitting.current) return
    const id = ++version.current
    try {
      const result = await call<Inbox>(endpoint + "inbox", { property })
      if (id !== version.current) return
      if (result.mode === "collector") result.rows = result.rows.filter(r => r.status === "Approved")
      for (const r of result.rows) {
        if (posted.current.has(r.name)) r.status = "Posted"
        if (r.status === "Posted") posted.current.add(r.name)
      }
      const test = result.preview
      const event = test && test.stage !== "idle" ? test.token + test.stage : ""
      if (event !== seenPreview.current) {
        seenPreview.current = event
        setPreviewNotice(!event ? "" : test?.stage === "pending"
          ? "اختبار جيب · حوالة تجريبية بانتظار مراجعتك"
          : "اختبار جيب · تم اعتماد الحوالة التجريبية للموظف")
        if (event) playAlert("general")
      }
      const pending = actionable(result)
      if (pending.some(r => !prior.current.has(r.name))) {
        setNotice(result.mode === "reviewer" ? "حوالات جديدة بانتظار مراجعتك" : "تم اعتماد حوالة لك. افتح الحوالات لتسجيل السداد.")
        playAlert("general")
      }
      if (!pending.length) setNotice("")
      prior.current = new Set(pending.map(r => r.name))
      setData(result)
      setStale(false)
    } catch {
      if (id === version.current) {
        setData({ mode: "none", rows: [] })
        setNotice("")
        setStale(true)
      }
    }
  }, [property])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(refresh, 20000)
    window.addEventListener("focus", refresh)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      version.current++
      clearInterval(timer)
      window.removeEventListener("focus", refresh)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [refresh])
  useEffect(() => {
    const timer = window.setTimeout(() => setNotice(""), 10000)
    return () => clearTimeout(timer)
  }, [notice])

  const [pairBusy, setPairBusy] = useState(false)
  const [pairToast, setPairToast] = useState("")
  const pair = data.pair
  const receiving = data.mode === "collector" && pair?.stage === "approved"
  const card = useRef<HTMLDivElement>(null)
  const ack = useRef("")
  useEffect(() => {
    if (!pair) { setPairToast(""); return }
    if (pair.stage === "pending" || receiving) {
      setPairToast(receiving ? "اختبار جيب · وصل اعتماد المراجع إلى حسابك" : "اختبار جيب مع أيمن · بانتظار مراجعتك")
      playAlert("general")
    } else setPairToast("")
  }, [pair?.stage, pair?.token, receiving])

  useEffect(() => {
    if (!receiving || !pair || stale || !card.current || ack.current === pair.token) return
    const node = card.current
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(e => e.isIntersecting && e.intersectionRatio >= 0.95) || document.hidden || !node.querySelector("button:disabled")) return
      observer.disconnect()
      void call(endpoint + "pair_preview", { property, action: "shown", token: pair.token })
        .then(() => { ack.current = pair.token }).catch(() => { /* retry after polling */ })
    }, { threshold: 0.95 })
    observer.observe(node)
    return () => observer.disconnect()
  }, [receiving, pair, pairToast, open, stale, property])

  async function pairAction(action: "start" | "approve" | "end") {
    if (pairBusy || stale || !data.preview || data.mode !== "reviewer") return
    setPairBusy(true)
    setError("")
    try {
      await call(endpoint + "pair_preview", { property, action, token: pair?.token ?? "" })
      if (action === "start") setOpen(false)
      setPairToast("")
    } catch (e) {
      setError(serverError(e))
    } finally {
      await refresh()
      setPairBusy(false)
    }
  }

  const employeeCard = receiving && <div ref={card} role="status"
    className="space-y-2 rounded-xl border border-amber-400 bg-amber-50 p-4 text-amber-950 shadow-md">
    <strong>اختبار جيب · وصل اعتماد المراجع إلى حسابك</strong>
    <p>تجربة فقط، لا تستلم أي مبلغ. لا يوجد قيد مالي.</p>
    <button type="button" disabled className="rounded-lg bg-zinc-200 px-3 py-2 text-zinc-600">تسجيل السداد المعتمد</button>
    {!open && <button className="mx-2 underline" onClick={() => setPairToast("")}>إخفاء</button>}
  </div>

  async function rehearse(action: "start" | "approve" | "end") {
    if (previewBusy || stale || !data.preview || data.mode !== "reviewer") return
    setPreviewBusy(true)
    setError("")
    try {
      await call(endpoint + "jib_preview", { property, action, token: data.preview.token })
      setPreviewNotice("")
      if (action !== "end") setOpen(false)
    } catch (e) {
      setError(serverError(e))
    } finally {
      await refresh()
      setPreviewBusy(false)
    }
  }

  async function settle(row: Row) {
    if (submitting.current || stale || confirm !== row.name || row.status !== "Approved"
        || posted.current.has(row.name) || data.mode !== "collector") return
    submitting.current = true
    version.current++
    setBusy(true)
    setError("")
    try {
      await ensureUnlocked()
      const res = await call<{status: string}>(endpoint + "settle", {property, review_name: row.name})
      if (res.status !== "Posted") throw new Error("تعذر تأكيد الترحيل")
      posted.current.add(row.name)
      setData(d => ({ ...d, rows: d.rows.map(r => r.name === row.name ? {...r, status: "Posted"} : r) }))
      window.dispatchEvent(new Event("kamra:transfer-posted"))
    } catch (e) {
      setStale(true)
      setError("تحقق من حالة الحوالة قبل أي محاولة أخرى. " + serverError(e))
    } finally {
      setConfirm("")
      submitting.current = false
      setBusy(false)
      void refresh()
    }
  }

  if (data.mode === "none" && !stale) return null
  const count = actionable(data).length
  const reviewer = data.mode === "reviewer"
  const show = () => { setPairToast(""); setPreviewNotice(""); setOpen(true); setNotice(""); void refresh() }
  const close = () => { if (!busy) { setConfirm(""); setOpen(false) } }
  const primary = "rounded-lg bg-emerald-800 px-4 py-2 text-white disabled:bg-zinc-200 disabled:text-zinc-600"
  return <>
    <button className="relative grid size-9 place-items-center rounded-lg hover:bg-zinc-100"
      onClick={show} title="حوالات الاستقبال" aria-label={"حوالات الاستقبال " + count}>
      <BellRing className="size-5 text-emerald-800" />
      {(stale || count > 0) && <span className="absolute -top-1 end-0 rounded-full bg-red-700 px-1 text-xs text-white">{stale ? "!" : count}</span>}
    </button>
    {createPortal(<div dir="rtl">
      {!open && pairToast && <div className="fixed bottom-4 start-4 z-40 max-w-xs text-sm">
        {receiving ? employeeCard : reviewer && pair?.stage === "pending" &&
          <button role="status" className="rounded-xl bg-amber-100 p-4 text-amber-950 shadow-lg" onClick={show}>{pairToast}</button>}
      </div>}
      {previewNotice && !open && <button role="status" onClick={show}
        className="fixed bottom-16 end-4 z-40 max-w-xs rounded-xl bg-amber-100 p-4 text-amber-950 shadow-lg">{previewNotice}</button>}
      {notice && !open && <button role="status" onClick={show}
        className="fixed top-16 end-4 z-40 max-w-xs rounded-xl bg-emerald-900 p-4 text-white shadow-lg">{notice}</button>}
      {open && <div className="fixed inset-0 z-40 flex items-start justify-center bg-black/30 px-3 pt-14" onClick={close}>
        <section role="dialog" aria-label="حوالات الاستقبال" onClick={e => e.stopPropagation()}
          className="max-h-[85dvh] w-full max-w-lg overflow-auto rounded-xl bg-white p-4 text-sm text-zinc-900 shadow-xl">
          <div className="mb-3 flex items-center gap-3">
            <strong className="grow">{reviewer ? "حوالات بانتظار مراجعتك" : "حوالات الاستقبال"}</strong>
            <button disabled={busy} onClick={() => void refresh()}>تحديث</button>
            <button aria-label="إغلاق" disabled={busy} onClick={close}><X className="size-5" /></button>
          </div>
          {stale && <p role="alert">تعذر تحديث الحوالات. تحقق من الاتصال واضغط تحديث.</p>}
          {error && <p role="alert" className="text-red-800">{error}</p>}
          {reviewer && <a className="mb-3 block text-emerald-800 underline" target="_blank" rel="noopener noreferrer"
            href="/desk/kamra-erpnext-integration/sarawat-room-transfer">فتح المراجعة المالية للاعتماد أو الرفض</a>}
          {!stale && !data.rows.length && <p>لا توجد حوالات لعرضها حاليًا.</p>}
          {employeeCard}
          {reviewer && data.preview && <aside className="my-3 space-y-2 rounded-xl border border-sky-300 bg-sky-50 p-3 text-sky-950">
            {!pair ? <button className="underline" disabled={pairBusy || stale || data.preview.stage !== "idle"}
              onClick={() => void pairAction("start")}>اختبار إشعارات جيب مع أيمن</button> :
              <>
                <strong>اختبار جيب مع أيمن · بلا تحصيل أو قيد · ٣٠ دقيقة</strong>
                {pair.stage === "pending" ?
                  <button disabled={pairBusy || stale} className="block rounded-lg border px-3 py-2"
                    onClick={() => void pairAction("approve")}>محاكاة الاعتماد وإشعار أيمن فقط</button> :
                  <p role="status">{pair.shown ? "أكد متصفح أيمن عرض التنبيه وزر السداد المعطّل" :
                    "بانتظار تأكيد عرض التنبيه والزر في متصفح أيمن"}</p>}
                <button disabled={pairBusy || stale} className="underline" onClick={() => void pairAction("end")}>إنهاء اختبار أيمن</button>
              </>}
          </aside>}
          {reviewer && data.preview && (!pair || data.preview.stage !== "idle") && <aside className="my-3 space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-amber-950">
            {data.preview.stage === "idle" ?
              <button className="underline" disabled={previewBusy || stale} onClick={() => void rehearse("start")}>اختبار إشعارات جيب لحسابي فقط</button> :
              <>
                <strong>جيب · اختبار معزول بلا تحصيل أو قيد محاسبي</strong>
                <p>ينتهي تلقائيًا بعد ١٠ دقائق من آخر خطوة.</p>
                {data.preview.stage === "pending" ?
                  <button className="rounded-lg border px-3 py-2" disabled={previewBusy || stale}
                    onClick={() => void rehearse("approve")}>محاكاة الاعتماد وإشعار الموظف</button> :
                  <div className="space-y-2">
                    <p>عرض الموظف التجريبي · معتمدة · السداد معطّل</p>
                    <button type="button" className={primary} disabled>تسجيل السداد المعتمد</button>
                  </div>}
                <button disabled={previewBusy || stale} className="mx-2 underline" onClick={() => void rehearse("end")}>إنهاء الاختبار</button>
              </>}
          </aside>}
          {data.rows.map(r => <article key={r.name} className="space-y-2 border-t py-4 break-words">
            <div className="flex flex-wrap justify-between gap-2"><strong>{providers[r.provider] || r.provider} · {Number(r.amount).toLocaleString("en-US")} {r.currency}</strong>
              <span>{labels[r.status]}</span></div>
            <p>رقم العملية <bdi>{r.reference}</bdi></p>
            <p>الحجز <bdi>{r.source_reservation}</bdi> · حساب النزيل <bdi>{r.source_folio || "—"}</bdi></p>
            {reviewer && <p>الموظف <bdi>{r.collector}</bdi></p>}
            {!reviewer && r.status === "Posted" && <button disabled className={primary}>تم تسجيل السداد وترحيله</button>}
            {!reviewer && r.status === "Approved" && <ApprovedWallet id={r.name} reference={r.reference}>{blocked => confirm === r.name ?
              <div className="space-y-2">
                <p>تأكيد تسجيل الحوالة أعلاه على حساب النزيل؟ لا تستلم المبلغ مرة أخرى.</p>
                <button disabled={blocked || busy || stale} className={primary} onClick={() => void settle(r)}>{busy ? "جارٍ التحقق…" : "تأكيد الترحيل"}</button>
                <button disabled={busy} className="mx-4" onClick={() => setConfirm("")}>إلغاء</button>
              </div> :
              <button className={primary} disabled={blocked || busy || stale || !r.source_folio}
                onClick={() => { setError(""); setConfirm(r.name) }}>تسجيل السداد المعتمد</button>}</ApprovedWallet>}
          </article>)}
        </section>
      </div>}
    </div>, document.body)}
  </>
}
