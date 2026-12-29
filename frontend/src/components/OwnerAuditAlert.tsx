import OwnerTransferAlerts from "./OwnerTransferAlerts"
import OwnerShiftInbox from "./OwnerShiftInbox"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call } from "../lib/api"

export default function OwnerAuditAlert({property}: {property: string}) {
  const [custody, setCustody] = useState(0)
  const [hasDifferences, setHasDifferences] = useState(false)
  const [after, setAfter] = useState("")
  const [issues, setIssues] = useState<string[]>([])
  useEffect(() => {
    let live = true, busy = false
    async function refresh() {
      if (document.hidden || busy) return
      busy = true
      try {
        const report = await call<{holds: string[]; differences:number; pending:number; custody?:number; manager?:number}>("kamra.sarawat_daily.alerts", {property})
        if (!Array.isArray(report?.holds)) throw new Error("بيانات التدقيق غير مكتملة")
        if (live) {
          setCustody(report.custody || 0)
          setIssues(report.manager ? [...report.holds, "تنبيهات المدير ("+report.manager+")"] : report.holds)
          setHasDifferences(report.differences > 0)
          setAfter([report.differences ? "فروقات للمراجعة بعد التدقيق ("+report.differences+")" : "",report.pending ? "مقدمات لحجوزات قائمة ("+report.pending+")" : ""].filter(Boolean).join(" · "))
        }
      } catch {
        if (live) setIssues(["تعذّر تحديث التدقيق"])
      } finally { busy = false }
    }
    void refresh()
    const timer = window.setInterval(refresh, 60000)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      live = false
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [property])
  return <>{custody > 0 && <Link className="rounded-lg bg-amber-100 px-2 py-1 text-xs text-amber-950" to="/cashier/custody">طلبات تسليم العهدة ({custody})</Link>}<OwnerTransferAlerts compact property={property} /><OwnerShiftInbox compact property={property} /><Link to="/assistant" role="status" title={issues.join(" · ") || "تقرير المدير المالي"}
    className={hasDifferences ? "rounded-lg bg-red-50 px-2 py-1 text-xs text-red-900" : issues.length ? "rounded-lg bg-amber-100 px-2 py-1 text-xs text-amber-950" : "text-xs"}>
    {after}{issues.length ? (after ? " · " : "")+"فئات تنبيهات المدير (" + issues.length + ")" : after ? "" : "تقرير اليوم"}
  </Link></>
}
