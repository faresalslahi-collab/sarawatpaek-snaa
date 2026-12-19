import { useState } from "react"
import { Printer, FileText, FileSpreadsheet } from "lucide-react"
import type { Period } from "../lib/periodData"

const actions = [
  ["print", "طباعة", Printer],
  ["pdf", "تصدير PDF", FileText],
  ["xlsx", "تصدير Excel", FileSpreadsheet],
] as const

export default function PeriodActions({report,property}:{report:Period;property:string}) {
  const [busy,setBusy]=useState(false)
  const [failed,setFailed]=useState(false)
  async function run(kind: typeof actions[number][0]) {
    if (busy) return
    setBusy(true)
    setFailed(false)
    try {
      const {exportPeriod} = await import("../lib/periodExport")
      await exportPeriod(kind, report, property)
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  return <div className="flex flex-wrap items-center gap-2 print:hidden">
    {actions.map(([kind,label,Icon])=><button key={kind} type="button" disabled={busy}
      className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium text-emerald-900 hover:bg-emerald-50 disabled:opacity-50"
      onClick={()=>run(kind)}><Icon size={16} aria-hidden />{label}</button>)}
    {busy && <span role="status" className="text-sm">جارٍ تجهيز التقرير…</span>}
    {failed && <span role="alert" className="text-sm text-red-700">تعذّر تجهيز التقرير. حاول مجددًا.</span>}
  </div>
}
