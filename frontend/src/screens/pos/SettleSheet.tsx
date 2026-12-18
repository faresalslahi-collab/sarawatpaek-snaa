import { useWalletCheck } from "../../components/WalletCheck"
/**
 * Hotel-aware settle overlay: amount-first, large tender buttons, room
 * charge and complimentary close. Opens over the till (POSNext-style pay
 * dialog) so the bill column stays readable.
 */
import { useEffect, useState } from "react"
import { BedDouble, Gift, X } from "lucide-react"
import { Button } from "../../components/ui/button"
import { cn } from "../../lib/utils"
import { useT, t as translate } from "../../lib/i18n"
import { CardNetworkPicker } from "../../components/CardNetworkPicker"
import { frappeFetch } from "../../lib/api"
import { cardProblem, isCard } from "../../lib/cardNetwork"


export interface SettleRoom {
  room: string
  room_number: string
  guest_name: string | null
  reservation: string
  room_charges_allowed?: 0 | 1
}

const inputCls =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

export default function SettleSheet({
  order,
  subtitle,
  grandLabel,
  zeroLabel,
  modes,
  busy,
  nc,
  room,
  rooms,
  postRoom,
  onPostRoom,
  onLoadRooms,
  allowComplimentary = true,
  sheetNc,
  ncBy,
  ncNote,
  onNcBy,
  onNcNote,
  onSheetNc,
  onSettle,
  onSettleDeliver,
  onChargeToRoom,
  onSettleNc,
  onClose,
}: {
  order: string
  subtitle: string
  grandLabel: string
  zeroLabel: string
  modes: string[]
  busy: boolean
  nc: boolean
  room: string | null
  rooms: SettleRoom[]
  postRoom: string
  onPostRoom: (room: string) => void
  onLoadRooms: () => void
  allowComplimentary?: boolean
  sheetNc: boolean
  ncBy: string
  ncNote: string
  onNcBy: (v: string) => void
  onNcNote: (v: string) => void
  onSheetNc: (v: boolean) => void
  onSettle: (mode: string, card?: { network?: string; last4?: string }) => void
  onSettleDeliver: () => void
  onChargeToRoom: () => void
  onSettleNc: () => void
  onClose: () => void
}) {
  const { t } = useT()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        onClose()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [onClose])

  const [pendingMode, setPendingMode] = useState<string | null>(null) // tender picked, not yet confirmed
  const [card, setCard] = useState<{ network?: string; last4?: string }>({})
  const [transfer, setTransfer] = useState<{ enabled: boolean; status: string | null; owned: boolean } | null>(null)
  const [provider, setProvider] = useState("KURAIMI")
  const [reference, setReference] = useState("")
  const [reviewBusy, setReviewBusy] = useState(false)
  const [reviewError, setReviewError] = useState("")
  const uat = window.location.hostname === "sarawatpark-test.nvi.frappe.cloud"
  async function refreshTransfer() {
    setReviewBusy(true)
    setReviewError("")
    try {
      const { message } = await frappeFetch<{ message: NonNullable<typeof transfer> }>(
        `/api/method/kamra.pos.transfer_review_status?order=${encodeURIComponent(order)}`)
      setTransfer(message)
    } catch {
      setReviewError("تعذر قراءة حالة المراجعة. حدّث الحالة قبل المتابعة.")
    } finally { setReviewBusy(false) }
  }
  async function sendTransfer() {
    setReviewBusy(true)
    setReviewError("")
    try {
      await frappeFetch("/api/method/kamra_erpnext_integration.uat_transfer_review.submit_transfer", {
        method: "POST", body: JSON.stringify({ order_id: order, provider, reference }),
      })
      await refreshTransfer()
    } catch (e) {
      setReviewError(e instanceof Error ? e.message : "تعذر إرسال التحويل.")
    } finally { setReviewBusy(false) }
  }
  const [mixed, setMixed] = useState<{ total_minor: number; paid_minor: number; remaining_minor: number; reserved_minor: number; available_minor: number; tenders: Array<{ name: string; method: string; amount: number; status: string }> } | null>(null)
  const [mixedMethod, setMixedMethod] = useState("Cash")
  const [mixedAmount, setMixedAmount] = useState("")
  const [mixedReference, setMixedReference] = useState("")
  const [mixedBusy, setMixedBusy] = useState(false)
  const [mixedError, setMixedError] = useState("")
  const mixedApi = "/api/method/kamra_erpnext_integration.uat_pos_tenders."
  const mixedKey = `kamra-uat-tender-pending:${order}`

  async function loadMixed() {
    setMixedBusy(true)
    setMixedError("")
    try {
      const { message } = await frappeFetch<{ message: NonNullable<typeof mixed> }>(
        mixedApi + `tender_state?order_id=${encodeURIComponent(order)}`)
      setMixed(message)
    } catch (e) {
      setMixedError(e instanceof Error ? e.message : "تعذرت قراءة الدفعات.")
    } finally { setMixedBusy(false) }
  }

  async function stageMixed() {
    setMixedBusy(true)
    setMixedError("")
    try {
      const previous = localStorage.getItem(mixedKey)
      const payload = previous ? JSON.parse(previous) : {
        order_id: order, request_id: crypto.randomUUID(), method: mixedMethod,
        amount: mixedAmount, reference: mixedMethod === "Cash" ? "" : mixedReference,
      }
      if (payload.order_id !== order) throw new Error("الدفعة المحفوظة لا تخص هذا الطلب.")
      localStorage.setItem(mixedKey, JSON.stringify(payload))
      const { message } = await frappeFetch<{ message: NonNullable<typeof mixed> }>(
        mixedApi + "stage_tender", { method: "POST", body: JSON.stringify(payload) })
      setMixed(message)
      localStorage.removeItem(mixedKey)
      setMixedAmount("")
      setMixedReference("")
    } catch (e) {
      setMixedError((e instanceof Error ? e.message : "تعذر حفظ الدفعة.") +
        " إذا انقطع الاتصال، أعد إرسال الدفعة المحفوظة بالمعرّف نفسه.")
    } finally { setMixedBusy(false) }
  }
  async function postMixed() {
    setMixedBusy(true)
    setMixedError("")
    try {
      const { message } = await frappeFetch<{ message: NonNullable<typeof mixed> }>(
        mixedApi + "post_ready_tenders",
        { method: "POST", body: JSON.stringify({ order_id: order }) })
      setMixed(message)
    } catch (e) {
      setMixedError(e instanceof Error ? e.message : "تعذر ترحيل الدفعات. حدّث الحالة قبل المتابعة.")
    } finally { setMixedBusy(false) }
  }
  const checkRef = useWalletCheck(pendingMode === "Bank Transfer", reference, {pos_order: order})
  const bankPicked = pendingMode === "Bank Transfer" && uat
  const cardIssue = pendingMode ? cardProblem(pendingMode, card.network, card.last4) : ""
  const roomNo = room?.split("-").pop() || ""
  const roomBlocked =
    !!room &&
    Number(rooms.find((r) => r.room === room)?.room_charges_allowed ?? 1) === 0

  return (
    <div
      className="fixed inset-0 z-[60] flex items-end justify-center p-3 sm:items-center"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settle-title"
    >
      <div className="absolute inset-0 bg-black/40 animate-fade-in" onClick={onClose} aria-hidden />
      <div className="relative z-10 flex max-h-[95dvh] w-full max-w-md flex-col overflow-y-auto rounded-2xl border border-zinc-200 bg-white shadow-2xl animate-sheet-in">
        <div className="flex items-start justify-between gap-3 border-b border-zinc-100 px-5 py-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-zinc-400">{t("Settle")}</p>
            <h2
              id="settle-title"
              className="mt-0.5 text-3xl font-semibold tracking-tight tabular-nums text-zinc-900"
            >
              {grandLabel}
            </h2>
            <p className="mt-1 text-sm text-zinc-500">{translate(subtitle)}</p>
          </div>
          <button
            type="button"
            className="rounded-lg p-2 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
            aria-label={t("Close")}
            onClick={onClose}
          >
            <X className="size-5" />
          </button>
        </div>

        <div className="space-y-3 p-5">
          {nc ? (
            <Button className="h-14 w-full text-base" disabled={busy} onClick={onSettleDeliver}>
              <Gift className="size-5" />
              {t("Close complimentary bill")} · {zeroLabel}
            </Button>
          ) : allowComplimentary && sheetNc ? (
            <div className="space-y-3">
              <p className="text-sm font-medium text-amber-800">
                {t("Complimentary (no charge) - who authorized?")}
              </p>
              <div className="flex gap-2">
                <select
                  className={inputCls + " !w-28"}
                  value={ncBy}
                  onChange={(e) => onNcBy(e.target.value)}
                >
                  {["Captain", "Chef", "Manager", "GM", "Management", "Owner"].map((w) => (
                    <option key={w} value={w}>{translate(w)}</option>
                  ))}
                </select>
                <input
                  autoFocus
                  className={inputCls}
                  placeholder={t("Reference (birthday, complaint #, promo…)")}
                  value={ncNote}
                  onChange={(e) => onNcNote(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && onSettleNc()}
                />
              </div>
              <div className="flex gap-2">
                <Button className="h-12 flex-1" disabled={busy} onClick={onSettleNc}>
                  <Gift className="size-4" />
                  {t("Mark NC & close")} · {zeroLabel}
                </Button>
                <Button variant="ghost" className="h-12" onClick={() => onSheetNc(false)}>
                  {t("Back")}
                </Button>
              </div>
            </div>
          ) : (
            <>
              {uat && !room && (
                <section className="space-y-2 rounded-lg border p-3" dir="rtl">
                  <Button variant="outline" disabled={mixedBusy} onClick={() => void loadMixed()}>
                    {mixed ? "تحديث الدفعات" : "تحميل الدفعات المتعددة التجريبية"}
                  </Button>
                  {mixed && (
                    <>
                      <p>الإجمالي {mixed.total_minor / 100} · المدفوع المرحّل {mixed.paid_minor / 100} · المتبقي {mixed.remaining_minor / 100}</p>
                      <p>محجوز للدفعات {mixed.reserved_minor / 100} · متاح للإضافة {mixed.available_minor / 100}</p>
                      <ul>{mixed.tenders.map(row => (
                        <li key={row.name}>{row.method} · {row.amount} · {row.status}</li>
                      ))}</ul>
                      <select aria-label="طريقة الدفعة" className={inputCls} value={mixedMethod} onChange={e => setMixedMethod(e.target.value)}>
                        <option value="Cash">نقد</option><option value="KURAIMI">الكريمي</option><option value="ONE_CASH">ون كاش</option>
                      </select>
                      <input aria-label="مبلغ الدفعة" className={inputCls} type="number" min="0.01" step="0.01"
                        value={mixedAmount} onChange={e => setMixedAmount(e.target.value)} />
                      {mixedMethod !== "Cash" && <input aria-label="مرجع الدفعة" className={inputCls} maxLength={140}
                        value={mixedReference} onChange={e => setMixedReference(e.target.value)} />}
                      <Button disabled={mixedBusy || (!mixedAmount && !localStorage.getItem(mixedKey))} onClick={() => void stageMixed()}>
                        {localStorage.getItem(mixedKey) ? "استئناف الدفعة المحفوظة" : "تسجيل دفعة للمراجعة"}
                      </Button>
                      <Button variant="outline" disabled={mixedBusy || busy || !mixed.tenders.some(row => ["Staged", "Approved"].includes(row.status))}
                        onClick={() => void postMixed()}>ترحيل الدفعات الجاهزة</Button>
                    </>
                  )}
                  {mixedError && <p role="alert">{mixedError}</p>}
                </section>
              )}
              <div className={cn("grid gap-2", modes.length > 2 ? "grid-cols-3" : "grid-cols-2")}>
                {modes.map((m) => (
                  <Button
                    key={m}
                    variant={pendingMode === m ? "primary" : "outline"}
                    className="h-14 justify-center text-base font-semibold"
                    disabled={busy}
                    onClick={() => setPendingMode(pendingMode === m ? null : m)}
                  >
                    {translate(m)}
                  </Button>
                ))}
              </div>
              {checkRef.feedback && <div dir="rtl" className="space-y-2">
                <label>رقم الحوالة<input className={inputCls} autoComplete="off" value={reference} onChange={e => setReference(e.target.value)} /></label>
                {checkRef.feedback}
              </div>}
              {pendingMode && isCard(pendingMode) && (
                <CardNetworkPicker network={card.network} last4={card.last4} onChange={(patch) => setCard((c) => ({ ...c, ...patch }))} />
              )}
              {bankPicked && (
                <div className="space-y-2" dir="rtl">
                  <Button variant="outline" disabled={reviewBusy} onClick={() => void refreshTransfer()}>
                    تحديث حالة المراجعة
                  </Button>
                  {transfer?.enabled && !transfer.status && (
                    <>
                      <select aria-label="مزود التحويل" className={inputCls} value={provider}
                        onChange={(e) => setProvider(e.target.value)}>
                        <option value="KURAIMI">بنك الكريمي</option>
                        <option value="ONE_CASH">ون كاش</option>
                      </select>
                      <input aria-label="مرجع التحويل" className={inputCls} maxLength={140}
                        value={reference} onChange={(e) => setReference(e.target.value)} />
                      <Button disabled={reviewBusy || busy || !reference.trim()} onClick={() => void sendTransfer()}>
                        إرسال التحويل للمراجعة
                      </Button>
                    </>
                  )}
                  {transfer?.enabled && transfer.status && (
                    <p role="status">{transfer.status === "Approved" ? "معتمد" :
                      transfer.status === "Pending" ? "قيد المراجعة" : "مرفوض"}</p>
                  )}
                  {reviewError && <p role="alert">{reviewError}</p>}
                </div>
              )}
              {pendingMode && (
                <Button className="h-14 w-full text-base"
                  disabled={busy || checkRef.blocked || !!mixed?.tenders.length || !!cardIssue || (bankPicked && (reviewBusy || !!reviewError ||
                    !transfer || (transfer.enabled && !(transfer.owned && transfer.status === "Approved"))))} onClick={() => onSettle(pendingMode, card)}>
                  {t("Confirm {mode} · {amount}", { mode: pendingMode, amount: grandLabel })}
                </Button>
              )}

              {room ? (
                roomBlocked ? (
                  <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-800">
                    {t("Room {n} cannot take room charges (set at check-in). Take payment here.", {
                      n: roomNo,
                    })}
                  </p>
                ) : (
                  <Button
                    variant="outline"
                    className="h-12 w-full text-base"
                    disabled={busy}
                    onClick={onSettleDeliver}
                  >
                    <BedDouble className="size-5" />
                    {t("Deliver and post to Room {n}", { n: roomNo })}
                  </Button>
                )
              ) : (
                /* a guest who wants it on the room: its own way to settle,
                   for any bill (dine in, takeaway, delivery), not hidden */
                <div className="space-y-1.5 rounded-xl border border-brand-200 bg-white p-2.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-brand-800">
                    <BedDouble className="size-3.5" />
                    {t("Charge to the guest's room")}
                  </div>
                  {rooms.length > 0 ? (
                    <div className="flex gap-2">
                      <RoomPicker
                        rooms={rooms}
                        value={postRoom}
                        onChange={onPostRoom}
                        onOpen={onLoadRooms}
                        placeholder={t("Pick the room…")}
                      />
                      <Button className="h-11 shrink-0" disabled={busy || !postRoom} onClick={onChargeToRoom}>
                        {t("Post to room")}
                      </Button>
                    </div>
                  ) : (
                    <p className="text-xs text-zinc-500">
                      {t("No guest is checked in right now. Check the guest in first, or take payment above.")}
                    </p>
                  )}
                </div>
              )}

              {allowComplimentary && (
                <Button
                  variant="outline"
                  className="h-11 w-full text-amber-700"
                  disabled={busy}
                  onClick={() => onSheetNc(true)}
                >
                  <Gift className="size-4" />
                  {t("Complimentary")} · {zeroLabel}
                </Button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function RoomPicker({
  rooms,
  value,
  onChange,
  onOpen,
  placeholder,
}: {
  rooms: SettleRoom[]
  value: string
  onChange: (room: string) => void
  onOpen: () => void
  placeholder: string
}) {
  const { t } = useT()
  return (
    <select
      className={inputCls}
      value={value}
      onFocus={onOpen}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{placeholder}</option>
      {rooms.map((r) => {
        const blocked = Number(r.room_charges_allowed ?? 1) === 0
        return (
          <option key={r.room} value={r.room} disabled={blocked}>
            {r.room_number}
            {r.guest_name ? ` · ${r.guest_name}` : ""}
            {blocked ? ` (${t("no room charges")})` : ""}
          </option>
        )
      })}
    </select>
  )
}
