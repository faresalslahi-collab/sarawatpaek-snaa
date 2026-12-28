import { useEffect, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import { call } from "../lib/api"
import type { TillState } from "./TillCard"

export default function PreviousTillAlert({ property }: { property: string }) {
  const [state, setState] = useState<TillState | null>(null)
  const { pathname } = useLocation()
  // The invoice owns a single warning and checks the same state before collection.
  const invoice = /^\/billing\/[^/]+\/?$/.test(pathname)
  useEffect(() => {
    if (invoice) return
    let active = true
    let pending = false
    async function check() {
      if (pending || document.hidden) return
      pending = true
      try {
        const result = await call<TillState>("kamra.cashier.my_till", { property })
        if (active && result.property === property) setState(result)
      } catch {
        // Keep the last warning visible. Payments are checked on the server.
      } finally {
        pending = false
      }
    }
    void check()
    const timer = window.setInterval(check, 60000)
    document.addEventListener("visibilitychange", check)
    window.addEventListener("kamra-till-changed", check)
    return () => {
      active = false
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", check)
      window.removeEventListener("kamra-till-changed", check)
    }
  }, [property, pathname, invoice])
  if (invoice || !state?.previous_dates?.length) return null
  return <div role="alert" dir="rtl" className="mb-2 rounded border border-amber-500 bg-amber-50 p-2 text-sm text-amber-950">
    التحصيل ممنوع على وردياتك السابقة ({state.previous_dates.join("، ")}). طابق العهدة وأقفل الوردية السابقة، ثم {state.session ? "استخدم" : "افتح"} وردية يوم العمل {state.business_date} للتحصيل.{" "}
    {pathname !== "/cashier" && <Link className="font-bold underline" to="/cashier">مراجعة ورديتي</Link>}
  </div>
}
