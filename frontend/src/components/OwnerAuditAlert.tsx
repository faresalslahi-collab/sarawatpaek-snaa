import OwnerTransferAlerts from "./OwnerTransferAlerts"
import OwnerShiftInbox from "./OwnerShiftInbox"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call } from "../lib/api"

export default function OwnerAuditAlert({property}: {property: string}) {
  const [issues, setIssues] = useState<string[]>([])
  useEffect(() => {
    let live = true, busy = false
    async function refresh() {
      if (document.hidden || busy) return
      busy = true
      try {
        const report = await call<{holds: string[]}>("kamra.sarawat_daily.alerts", {property})
        if (live) setIssues(report.holds)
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
  return <><OwnerTransferAlerts compact property={property} /><OwnerShiftInbox compact property={property} /><Link to="/assistant" role="status" title={issues.join(" · ") || "تقرير المدير المالي"}
    className={issues.length ? "rounded-lg bg-amber-100 px-2 py-1 text-xs text-amber-950" : "text-xs"}>
    {issues.length ? "تنبيهات التدقيق " + issues.length : "تقرير اليوم"}
  </Link></>
}
