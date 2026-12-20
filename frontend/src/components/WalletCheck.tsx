import { useEffect, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { frappeFetch } from "../lib/api"
import { officialSite } from "../lib/officialWallets"

const messages = {
  waiting: "أدخل رقم الحوالة كاملًا للفحص.",
  invalid: "راجع رقم الحوالة كما يظهر لدى المزود.",
  checking: "جارٍ فحص رقم الحوالة…",
  duplicate: "رقم الحوالة مكرر. سبق تسجيله، ولا يمكن تحصيله مرة أخرى.",
  clear: "الرقم غير مكرر. يلزم التحقق من وصول المبلغ قبل الاعتماد.",
  evidence_required: "يلزم إثبات تحويل مستقل ومطابق لهذا البيع.",
  approval_required: "يلزم اعتماد مطابق لهذا الحساب والمحفظة قبل التحصيل.",
  error: "تعذّر فحص الرقم. التحصيل متوقف حتى ينجح الفحص.",
}
type State = keyof typeof messages
type Scope = {approval_id?: string; folio?: string; provider?: string; pos_order?: string}

export function useWalletCheck(active: boolean, input: string, scope: Scope = {}) {
  const reference = input.trim()
  const enabled = officialSite && active
  const valid = /^[A-Za-z0-9][A-Za-z0-9._/-]{3,95}$/.test(reference) && !/^(TEST|UAT|DEMO)-/i.test(reference)
  const key = enabled && valid ? JSON.stringify({reference, ...scope}) : ""
  const [result, setResult] = useState<{key: string; state: State}>()
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    setResult(undefined)
    if (!key) return
    let current = true
    const timeout = window.setTimeout(async () => {
      try {
        const {message} = await frappeFetch<{message: State}>("/api/method/kamra_erpnext_integration.wallet_guard.check_reference",
          {method: "POST", body: key, cache: "no-store"})
        if (current) setResult({key, state: Object.hasOwn(messages, message) ? message : "error"})
      } catch {
        if (current) setResult({key, state: "error"})
      }
    }, 300)
    return () => { current = false; window.clearTimeout(timeout) }
  }, [key, retry])
  const state = !reference ? "waiting" : !valid ? "invalid" : result?.key === key ? result.state : "checking"
  const ok = state === "clear"
  const feedback = enabled && <div dir="rtl" role="status" aria-live="polite"
    className={"w-full rounded-lg px-3 py-2 text-sm " + (ok ? "bg-emerald-50 text-emerald-900" :
      state === "waiting" || state === "checking" ? "bg-zinc-50 text-zinc-700" : "bg-red-50 text-red-900")}>
    {ok && (scope.approval_id || scope.folio || scope.pos_order) ? "لم يُسجّل تحصيل سابق لهذا المرجع." : messages[state]}
    {state === "error" && <button type="button" className="mx-2 underline" onClick={() => setRetry(v => v + 1)}>إعادة الفحص</button>}
  </div>
  return {blocked: enabled && !ok, feedback, state}
}

export function ApprovedWallet({id, reference, children}: {
  id: string; reference: string; children: (blocked: boolean) => ReactNode
}) {
  const check = useWalletCheck(true, reference, {approval_id:id})
  return <>{check.feedback}{children(check.blocked)}</>
}

export function ReferenceLookup({title}: {title: string}) {
  const [ref, setRef] = useState("")
  const check = useWalletCheck(true, ref)
  return <section dir="rtl" className="max-w-xl space-y-3 rounded-xl border bg-white p-4">
    <h2 className="font-bold">{title} · فحص حوالة</h2>
    <p className="text-sm text-zinc-600">للاستعلام فقط. لا يُحفظ طلب ولا يُسجّل سداد أو قيد محاسبي.</p>
    <label className="block text-sm">رقم الحوالة
      <input className="mt-1 w-full rounded-lg border p-2" dir="ltr" autoComplete="off" value={ref}
        onChange={e => setRef(e.target.value)} placeholder="رقم العملية كما يظهر لدى المزود" />
    </label>
    {check.feedback}
    {ref && <button type="button" className="text-sm underline" onClick={() => setRef("")}>مسح الرقم</button>}
  </section>
}

export function OutletLookup({title}: {title: string}) {
  return <main dir="rtl" className="mx-auto max-w-xl space-y-4 py-6">
    <ReferenceLookup title={title} />
    <p className="text-sm">البيع والتحصيل غير متاحين في صفحة الفحص. لا تفتح وردية لإجراء الاستعلام.</p>
    <Link className="block underline" to="/pos">العودة إلى نقاط البيع</Link>
  </main>
}
