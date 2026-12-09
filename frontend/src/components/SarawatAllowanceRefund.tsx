import { useRef, useState } from "react"
import { postRaw } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { Button } from "./ui/button"
import { cur, fmtAmount } from "../lib/money"

type Preview =
  | { eligible: false; message: string }
  | { eligible: true; folio: string; allowance_request: string; allowance_serial: string;
      amount: number; currency: string; mode: "Cash" | "Bank Transfer"; session: string;
      business_date: string; till_label?: string }

const server = "kamra_erpnext_integration.allowance_refund"

async function onlinePost<T>(action: "preview_allowance_refund" | "refund_allowance_credit", params: object): Promise<T> {
  // A money action and its preview must never use the offline cache/queue.
  const response = await postRaw(`/api/method/${server}.${action}`, params)
  if (!response.ok) throw new Error("The allowance request was not confirmed")
  const result = await response.json() as { message?: T }
  if (!result.message) throw new Error("The allowance response is missing")
  return result.message
}

export default function SarawatAllowanceRefund({ folio, onChanged }: { folio: string; onChanged: () => void }) {
  const busyRef = useRef(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [reason, setReason] = useState("")
  const [confirmed, setConfirmed] = useState(false)
  const [notice, setNotice] = useState("")
  const [uncertain, setUncertain] = useState(false)
  const { status, ensureUnlocked } = useCashierAuth()

  async function review() {
    if (busyRef.current || uncertain) return
    busyRef.current = true
    setBusy(true)
    setPreview(null)
    setNotice("")
    setConfirmed(false)
    setReason("")
    try {
      const result = await onlinePost<Preview>("preview_allowance_refund", { folio_name: folio })
      if (result.eligible && (result.folio !== folio || !result.session || !result.allowance_request
          || !Number.isFinite(result.amount) || result.amount <= 0
          || !["Cash", "Bank Transfer"].includes(result.mode))) throw new Error("Invalid refund preview")
      setPreview(result)
    } catch {
      setNotice("لم تتوفر معاينة مطابقة للمرتجع. راجع الحسابات ولا تصرف من هذه الشاشة.")
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  async function record() {
    if (!preview?.eligible || busyRef.current || !confirmed || !reason.trim() || uncertain) return
    busyRef.current = true
    setBusy(true)
    let sent = false
    try {
      if (status?.required) await ensureUnlocked()
      sent = true
      const result = await onlinePost<{ journal_entry: string; amount: number }>("refund_allowance_credit", {
        folio_name: folio, allowance_request: preview.allowance_request, expected_amount: preview.amount,
        expected_session: preview.session, reason: reason.trim(),
      })
      if (!result.journal_entry || result.amount !== preview.amount) throw new Error("Unconfirmed refund")
      setPreview(null)
      setNotice(`سُجّل المرتجع في القيد ${result.journal_entry}.`)
      setConfirmed(false)
      onChanged()
    } catch {
      if (sent) {
        setUncertain(true)
        setPreview(null)
        setNotice("لم يظهر تأكيد تسجيل المرتجع. راجع الفاتورة والصندوق قبل إعادة المحاولة. لا تُسلّم المبلغ مرة ثانية.")
        onChanged()
      } else {
        setNotice("لم يُرسل طلب التسجيل. افتح الصندوق وأعد التحقق من الرمز.")
      }
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  return (
    <div dir="rtl" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 print:hidden">
      <Button variant="outline" disabled={busy || uncertain} onClick={review}>معاينة رد رصيد الخصم المعتمد</Button>
      {notice && <p role="status" className="mt-2 text-sm">{notice}</p>}
      {preview && !preview.eligible && <p role="status" className="mt-2 text-sm">{preview.message}</p>}
      {preview?.eligible && (
        <div className="mt-3 space-y-2 text-sm">
          <p>المبلغ: <strong>{cur()}{fmtAmount(preview.amount)}</strong> · {preview.mode === "Cash" ? "نقدًا" : "تحويل بنكي مثبت"}</p>
          <p>قسيمة الخصم: <bdi>{preview.allowance_serial}</bdi> · الصندوق: {preview.till_label || preview.session} · {preview.business_date}</p>
          <p>{preview.mode === "Cash"
            ? "سجّل الرد بعد تسليم المبلغ فعليًا. هذا الزر لا يدفع نقدًا."
            : "هذا الزر يقيّد التحويل الذي تم التحقق منه، ولا ينفّذ حوالة."}</p>
          <label className="block">سبب المرتجع
            <input value={reason} maxLength={100} onChange={(e) => setReason(e.target.value)}
              className="ms-2 rounded border border-zinc-300 bg-white p-1" />
          </label>
          <label className="block">
            <input type="checkbox" className="me-2" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            {preview.mode === "Cash" ? "أؤكد أن المبلغ سُلّم للنزيل مرة واحدة" : "أؤكد تسجيل الحوالة المرتجعة المثبتة فقط"}
          </label>
          <Button variant="outline" disabled={busy || !confirmed || !reason.trim()} onClick={record}>تسجيل المرتجع</Button>
        </div>
      )}
    </div>
  )
}
