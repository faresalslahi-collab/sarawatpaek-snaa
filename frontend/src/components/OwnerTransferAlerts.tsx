import PriorShift from "./PriorShift"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"

type Hold = { review:string; eligible:number; cashier?: string; source?: string; provider: string; suffix?: string; amount: number; currency: string }
const providers: Record<string,string> = {JIB:"جيب", KURAIMI:"الكريمي", ONE_CASH:"ون كاش"}

export default function OwnerTransferAlerts({property, compact=false}:{property:string; compact?:boolean}) {
  const [rows, setRows] = useState<Hold[]>([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true, busy = false
    async function refresh() {
      if (busy || document.hidden) return
      busy = true
      try {
        const result = await frappeFetch<{message:Hold[]}>("/api/method/kamra.sarawat_shift_reports.transfer_alerts",
          {method:"POST", body:JSON.stringify({property})})
        if (!Array.isArray(result.message)) throw new Error()
        if (live) { setRows(result.message); setFailed(false) }
      } catch {
        if (live) { setRows([]); setFailed(true) }
      } finally { busy = false }
    }
    void refresh()
    const timer = window.setInterval(refresh, 30000)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      live = false
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [property])
  if (!failed && !rows.length) return null
  const title = failed ? "تعذّر فحص الحوالات" : "حوالات معتمدة بلا ترحيل مؤكد (" + rows.length + ")"
  const style = "rounded-lg bg-red-50 px-2 py-1 text-xs text-red-900"
  if (compact) return <Link to="/assistant?view=transfers" role="status" className={style}>{title}</Link>
  return <section role="status" dir="rtl" className={style}>
    <strong>{title}</strong>
    {rows.map(r => <div key={r.review}>
      {r.cashier || "موظف غير محدد"} · <bdi>{r.source || "—"}</bdi> · {providers[r.provider] || r.provider} · {Number(r.amount).toLocaleString("en-US")} {r.currency} · نهاية المرجع {r.suffix || "—"}
      {!!r.eligible && <PriorShift property={property} review={r.review} />}
    </div>)}
    {!!rows.length && <p>يتوقف إقفال وردية الموظف المعني حتى التحقق من الترحيل. لا تكرر التحصيل.</p>}
  </section>
}
