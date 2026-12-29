import OwnerTransferAlerts from "./OwnerTransferAlerts"
import OwnerShiftInbox from "./OwnerShiftInbox"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { call } from "../lib/api"

export default function OwnerAuditAlert({property}: {property: string}) {
  const [report,setReport] = useState<{holds:string[];differences:number;pending:number;custody?:number;manager?:number}>()
  const [failed,fail] = useState(false)
  useEffect(() => {
    let live = true, busy = false
    async function refresh() {
      if (document.hidden || busy) return
      busy = true
      try {
        const report = await call<{holds: string[]; differences:number; pending:number; custody?:number; manager?:number}>("kamra.sarawat_daily.alerts", {property})
        if (!Array.isArray(report?.holds)) throw new Error("بيانات التدقيق غير مكتملة")
        if (live) { setReport(report); fail(false) }
      } catch {
        if (live) { setReport(undefined); fail(true) }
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
  return <>
    {failed && <Link to="/assistant" className="bg-red-50 text-red-900">تعذر تحديث التنبيهات</Link>}
    {!!report?.differences && <Link to="/assistant?view=audit" className="bg-red-50 text-red-900">فروقات التدقيق ({report.differences})</Link>}
    {!!report?.manager && <Link to="/assistant?view=manager" className="bg-amber-50 text-amber-950">تنبيهات المدير ({report.manager})</Link>}
    {!!report?.custody && <Link className="bg-amber-50 text-amber-950" to="/cashier/custody">طلبات العهدة ({report.custody})</Link>}
    <OwnerTransferAlerts compact property={property} />
    <OwnerShiftInbox compact property={property} />
    {report?.holds.map(h=><Link className={h.startsWith("ورديات مفتوحة")?"bg-white":"bg-amber-50"} key={h} to="/assistant?view=shifts">{h}</Link>)}
    {!!report?.pending && <Link to="/assistant?view=advances" className="bg-white">مقدمات قائمة ({report.pending})</Link>}
  </>
}
