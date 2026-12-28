import { useCallback, useEffect, useRef, useState } from "react"
import type { TillState } from "../components/TillCard"
import { call } from "./api"

// my_till resolves the logged-in employee's session against the hotel's business day.
// Never use the calendar date, reservation date or posting date to unlock payment.
export function useCollectionTill(property: string, folio: string) {
  const key = JSON.stringify([property,folio])
  const [result, setResult] = useState<{key:string; till:TillState|null}>()
  const serial = useRef(0)
  const check = useCallback(async () => {
    const token = ++serial.current
    let till: TillState | null = null
    try {
      const value = await call<TillState>("kamra.cashier.my_till", {property})
      if (value.property === property && /^\d{4}-\d{2}-\d{2}$/.test(value.business_date)) till = value
    } catch {
      // No cached authorisation after an error.
    }
    if (token !== serial.current) return null
    setResult({key,till})
    return till
  }, [key,property])

  useEffect(() => {
    if (!folio || !property) return
    const refresh = () => {
      ++serial.current
      setResult(undefined)
      if (!document.hidden) void check()
    }
    refresh()
    const timer = window.setInterval(() => { if (!document.hidden) void check() }, 30000)
    document.addEventListener("visibilitychange",refresh)
    window.addEventListener("kamra-till-changed",refresh)
    window.addEventListener("focus",refresh)
    return () => {
      ++serial.current
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange",refresh)
      window.removeEventListener("kamra-till-changed",refresh)
      window.removeEventListener("focus",refresh)
    }
  },[check,folio,property])

  const till = result?.key===key ? result.till : undefined
  const reason = !folio ? "" : till===undefined && property ? "جارٍ التحقق من وردية الاستقبال…"
    : !till ? "تعذّر التحقق من الوردية. التحصيل متوقف مؤقتًا."
    : till.previous_dates?.length ? "التحصيل متوقف. طابق العهدة وأقفل ورديتك السابقة ("+till.previous_dates.join("، ")+")، ثم "+(till.session?"استخدم":"افتح")+" وردية يوم العمل "+till.business_date+"."
    : !till.open || !till.session ? "افتح وردية الاستقبال ليوم العمل "+till.business_date+" قبل التحصيل." : ""
  async function verify() {
    if (!folio) return
    if (reason || !till) throw new Error(reason || "تحقق من الوردية.")
    const current = await check()
    if (!current?.open || !current.session || current.previous_dates?.length ||
        current.session !== till.session || current.business_date !== till.business_date)
      throw new Error("تعذّر تأكيد الوردية نفسها. لم يتم التحصيل. راجع ورديتك أولاً.")
  }
  return {reason, verify, check, till}
}
