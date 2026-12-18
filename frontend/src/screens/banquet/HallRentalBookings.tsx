import { ReferenceLookup } from "../../components/WalletCheck"
import { walletCodes, walletNames } from "../../lib/officialWallets"
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"
import { Link, useNavigate, useOutletContext, useSearchParams } from "react-router-dom"
import { Button } from "../../components/ui/button"
import { Sheet } from "../../components/ui/sheet"
import { call, banquet, getCurrentProperty, isNetworkError, type AvailabilityVenue, type FunctionStatus } from "../../lib/api"
import { officialHallVenue } from "../../lib/sarawatRetail"
import { useAuth } from "../../lib/auth"
import { useUILanguage } from "../../lib/i18n"
import { listResource, serverError, type Row } from "../../lib/resource"
import type { ShellContext } from "../../AppShell"
import { ErrorNote, Field, inputCls, payModes, SESSION_HOURS, StatusPill } from "./shared"

const pageSize = 30
const sessions: Record<string, string> = {
  Morning: "صباحًا", Afternoon: "بعد الظهر", Evening: "مساءً", "Full Day": "يوم كامل", "Custom Hours": "ساعات محددة",
}
const tenderNames: Record<string, string> = {
  Cash: "نقدًا", Card: "بطاقة", "Bank Transfer": "تحويل بنكي", Cheque: "شيك", Other: "أخرى",
}
const amount = (value: number, arabic: boolean) => Number(value || 0).toLocaleString(arabic ? "ar-YE" : "en", { maximumFractionDigits: 2 }) + (arabic ? " ريال" : " YER")
const todayAtHotel = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Aden" })
type PendingBooking = { digest: string; id: string }
function readPending(key: string): PendingBooking | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(key) || "null")
    return typeof value?.id === "string" && typeof value?.digest === "string" ? value : null
  } catch { return null }
}
function clearPending(scope: string, request: PendingBooking, saved: boolean) {
  try {
    if (readPending(scope)?.id === request.id) sessionStorage.removeItem(scope)
    if (saved) sessionStorage.removeItem(scope + ":" + request.digest)
  } catch { /* session storage may be unavailable */ }
}
type Slot = { venue: string; date: string; session: string }
type RentalRow = Row & {
  customer_name: string; event_date: string; venue: string; session: string; status: FunctionStatus
  grand_total: number; advance_received: number; balance_due: number; attendees?: number
}

function configuredPrice(venue: AvailabilityVenue | undefined, start: string, end: string): string {
  if (!venue || venue.gst_rate == null) return ""
  let price = Number(venue.base_price || 0)
  if (price <= 0 && venue.hourly_rate > 0 && start && end) {
    const minutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5))
    let duration = minutes(end) - minutes(start)
    if (duration <= 0) duration += 24 * 60
    const hours = Math.max(Number((duration / 60).toFixed(2)), Number(venue.min_hours || 0))
    price = hours * venue.hourly_rate
  }
  return price > 0 ? String(Number((price * (1 + Number(venue.gst_rate) / 100)).toFixed(2))) : ""
}

export default function HallRentalBookings() {
  const arabic = useUILanguage() === "ar"
  const label = (en: string, ar: string) => arabic ? ar : en
  const { allowed, user } = useAuth()
  const canCreate = allowed("Venue Booking", "manage_functions")
  const canBill = !officialHallVenue && allowed("Venue Booking", "bill_functions")
  const { refreshKey } = useOutletContext<ShellContext>()
  const property = getCurrentProperty()
  const scope = "kamra:pending-hall:" + JSON.stringify([property, user])
  const [pending, setPending] = useState<PendingBooking | null>(() => readPending(scope))
  const [check, setCheck] = useState(0)
  const [checkFailed, setCheckFailed] = useState(false)
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [offset, setOffset] = useState(0)
  const [rows, setRows] = useState<RentalRow[] | null>(null)
  const [error, setError] = useState("")
  const [refresh, setRefresh] = useState(0)
  const slot = params.get("venue") ? {
    venue: params.get("venue")!, date: params.get("date") || todayAtHotel(), session: params.get("session") || "Evening",
  } : null

  useEffect(() => { setPending(readPending(scope)) }, [scope])
  useEffect(() => {
    if (!pending || !canCreate) return
    let active = true
    setCheckFailed(false)
    banquet.recoverHallBooking(pending.id).then(result => {
      if (!active) return
      clearPending(scope, pending, !!result.function)
      setPending(null)
      if (result.function) navigate(`/banquet/${encodeURIComponent(result.function)}`, { replace: true })
    }).catch(() => { if (active) setCheckFailed(true) })
    return () => { active = false }
  }, [pending, scope, canCreate, check, navigate])
  const recovery = pending && canCreate ? <div role="status" className="space-y-2 text-sm">
    <p>{checkFailed ? label("Could not check whether the last booking was saved.", "تعذّر التحقق من حفظ الحجز الأخير.")
      : label("Checking your last booking…", "جارٍ التحقق من حفظ حجزك الأخير…")}</p>
    {checkFailed && <Button type="button" variant="outline" onClick={() => setCheck(v => v + 1)}>{label("Check last booking", "تحقق من الحجز الأخير")}</Button>}
  </div> : null

  useEffect(() => {
    let current = true
    setRows(null)
    setError("")
    const term = query.trim()
    listResource("Venue Booking", {
      fields: ["name", "customer_name", "event_date", "venue", "session", "attendees", "status", "grand_total", "advance_received", "balance_due"],
      filters: [["property", "=", property], ...(officialHallVenue ? [["venue", "=", officialHallVenue]] : [])],
      orFilters: term ? ["name", "customer_name", "customer_phone", "venue"].map(field => [field, "like", `%${term}%`]) : undefined,
      orderBy: "event_date desc, creation desc", start: offset, limit: pageSize + 1,
    }).then(result => { if (current) setRows(result as RentalRow[]) })
      .catch(err => { if (current) setError(serverError(err)) })
    return () => { current = false }
  }, [property, query, offset, refresh, refreshKey])

  function close() {
    setOpen(false)
    if (slot) setParams({}, { replace: true })
    setRefresh(v => v + 1)
  }

  return <section dir={arabic ? "rtl" : "ltr"} className="space-y-4">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-xl font-semibold">{label("Hall bookings", "حجوزات القاعة")}</h1>
      <div className="flex items-center gap-3">
        <Link className="text-sm underline" to="/banquet-month">{label("Hall calendar", "تقويم القاعة")}</Link>
        {canCreate && <Button disabled={!!pending} onClick={() => setOpen(true)}>{label("Book a hall", "حجز قاعة")}</Button>}
      </div>
    </header>
    {officialHallVenue && allowed("Venue Booking", "bill_functions") && <details dir="rtl">
      <summary className="cursor-pointer text-sm font-semibold text-emerald-900">فحص رقم حوالة القاعة</summary>
      <ReferenceLookup title="القاعة" />
    </details>}
    {!open && !slot && recovery}
    <input type="search" aria-label={label("Search bookings", "البحث في الحجوزات")} placeholder={label("Organizer, phone, booking number or hall", "الاسم أو الهاتف أو رقم الحجز أو القاعة")}
      className={inputCls + " max-w-md"} value={query} onChange={e => { setQuery(e.target.value); setOffset(0) }} />
    <ErrorNote error={error || null} />
    {error ? <Button variant="outline" onClick={() => setRefresh(v => v + 1)}>{label("Retry", "إعادة المحاولة")}</Button>
      : rows === null ? <p role="status">{label("Loading bookings…", "جارٍ تحميل الحجوزات…")}</p>
      : rows.length === 0 ? <p>{label("No matching bookings.", "لا توجد حجوزات مطابقة.")}</p>
      : <div className="overflow-x-auto rounded-lg border bg-white"><table className="w-full text-start text-sm">
        <thead className="border-b bg-zinc-50 text-zinc-600"><tr>
          {(arabic ? ["اسم المنظّم", "موعد الحجز", "القاعة", "عدد الضيوف", "قيمة الإيجار", "المقبوض", "المتبقي", "الحالة"] : ["Organizer", "Booking date", "Hall", "Guests", "Total", "Received", "Balance", "Status"]).map(title =>
            <th key={title} className="whitespace-nowrap px-3 py-2 text-start font-medium">{title}</th>)}
        </tr></thead>
        <tbody>{rows.slice(0, pageSize).map(row => <tr key={row.name} className="border-b last:border-0">
          <td className="p-3"><Link className="font-medium underline" to={`/banquet/${encodeURIComponent(row.name)}`}>
            {row.customer_name || row.name}</Link><small className="block text-zinc-500" dir="ltr">{row.name}</small>
            <small className="block text-zinc-600 sm:hidden">{label("Guests", "عدد الضيوف")} · {Number(row.attendees) > 0 ? row.attendees : label("Not specified", "غير محدد")}</small></td>
          <td className="whitespace-nowrap p-3"><bdi>{row.event_date}</bdi><small className="block">{arabic ? sessions[row.session] || row.session : row.session}</small></td>
          <td className="p-3">{row.venue?.startsWith(property + "-") ? row.venue.slice(property.length + 1) : row.venue}</td>
          <td className="p-3">{Number(row.attendees) > 0 ? row.attendees : label("Not specified", "غير محدد")}</td>
          {[row.grand_total, row.advance_received, row.balance_due].map((value, i) =>
            <td key={i} className="whitespace-nowrap p-3 tabular-nums">{amount(value, arabic)}</td>)}
          <td className="p-3"><StatusPill status={row.status} /></td>
        </tr>)}</tbody>
      </table></div>}
    {rows && (offset > 0 || rows.length > pageSize) && <nav aria-label={label("Booking pages", "صفحات الحجوزات")} className="flex gap-2">
      <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - pageSize)}>{label("Previous", "السابق")}</Button>
      <Button variant="outline" disabled={rows.length <= pageSize} onClick={() => setOffset(offset + pageSize)}>{label("Next", "التالي")}</Button>
    </nav>}
    {canCreate && (open || slot) && <NewHallBooking key={params.toString()} slot={slot} property={property} canBill={canBill} scope={scope} recovery={recovery} onInterrupted={setPending}
      onClose={close} onCreated={(name, hallPayment) => navigate(`/banquet/${encodeURIComponent(name)}`, { replace: !!slot, state: { hallPayment } })} />}
  </section>
}

function NewHallBooking({ slot, property, canBill, scope, recovery, onInterrupted, onClose, onCreated }: {
  scope: string; recovery: ReactNode; onInterrupted: (request: PendingBooking) => void
  slot: Slot | null; property: string; canBill: boolean; onClose: () => void; onCreated: (name: string, hallPayment?: string) => void
}) {
  const arabic = useUILanguage() === "ar"
  const label = (en: string, ar: string) => arabic ? ar : en
  const { allowed } = useAuth()
  const showModes = !!officialHallVenue && allowed("Venue Booking", "bill_functions")
  const [providers, setProviders] = useState<string[]>([])
  const [afterSave, setAfterSave] = useState("")
  useEffect(() => {
    if (!showModes) return
    let current = true
    call<string[]>("kamra_erpnext_integration.hall_review.payment_options", { property })
      .then(list => { if (current) setProviders(list) }).catch(() => { if (current) setProviders([]) })
    return () => { current = false }
  }, [property, showModes])
  const [customer, setCustomer] = useState("")
  const [phone, setPhone] = useState("")
  const [day, setDay] = useState(slot?.date || todayAtHotel())
  const [session, setSession] = useState(slot?.session && Object.hasOwn(sessions, slot.session) ? slot.session : "Evening")
  const [fromTime, setFromTime] = useState("")
  const [toTime, setToTime] = useState("")
  const [pax, setPax] = useState("")
  const [venue, setVenue] = useState(slot?.venue || "")
  const [manualTotal, setManualTotal] = useState<string>()
  const [deposit, setDeposit] = useState("")
  const [mode, setMode] = useState("")
  const [reference, setReference] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const submitting = useRef(false)
  const lastRequest = useRef({ digest: "", id: "" })
  const [availability, setAvailability] = useState<{ key: string; venues: AvailabilityVenue[]; error?: string } | null>(null)
  const [retry, setRetry] = useState(0)
  const custom = session === "Custom Hours"
  const [from, to] = custom ? [fromTime, toTime] : SESSION_HOURS[session]
  const windowKey = JSON.stringify([property, day, from, to, pax])
  const validWindow = Boolean(day && from && to && from !== to && (!pax || (Number.isInteger(Number(pax)) && Number(pax) > 0)))
  const current = availability?.key === windowKey ? availability : null
  const venues = current?.venues || []
  const chosen = venues.find(hall => hall.name === venue)
  const total = manualTotal ?? configuredPrice(chosen, from, to)
  const takingMoney = canBill && Number(deposit) > 0

  useEffect(() => {
    if (!validWindow) return
    let active = true
    setAvailability(null)
    banquet.availability({ property, event_date: day, start_time: from, end_time: to, pax: Number(pax) || 0 })
      .then(result => {
        if (!active) return
        const halls = result.venues.filter(hall => !officialHallVenue || hall.name === officialHallVenue)
        setAvailability({ key: windowKey, venues: halls })
        setVenue(previous => {
          if (halls.some(hall => hall.name === previous)) return previous
          return halls.length === 1 ? halls[0].name : ""
        })
      })
      .catch(err => { if (active) setAvailability({ key: windowKey, venues: [], error: serverError(err) }) })
    return () => { active = false }
  }, [property, day, from, to, pax, validWindow, windowKey, retry])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (submitting.current || recovery || !chosen?.available || !validWindow) return
    if (!customer.trim()) return setError(label("Enter the organizer’s name.", "أدخل اسم المنظّم."))
    if (total && (!Number.isFinite(Number(total)) || Number(total) <= 0)) return setError(label("Enter a positive rental amount.", "أدخل قيمة إيجار موجبة."))
    if (takingMoney && (!mode || Number(deposit) > Number(total))) return setError(label("Select the payment method and check the deposit against the rent.", "حدّد طريقة القبض وتحقق من مبلغ العربون مقابل الإيجار."))
    const payload = { property, venue, event_date: day, session, start_time: from, end_time: to,
      customer_name: customer.trim(), customer_phone: phone.trim() || null, attendees: pax ? Number(pax) : null,
      agreed_total: total ? Number(total) : null, deposit: takingMoney ? Number(deposit) : 0, mode: takingMoney ? mode : null,
      reference: takingMoney ? reference.trim() || null : null }
    submitting.current = true
    setBusy(true)
    setError("")
    try {
      // Retain only a fingerprint and random key across an interrupted submit.
      const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(payload)))
      const digest = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("")
      const key = scope + ":" + digest
      if (lastRequest.current.digest !== digest) {
        let id = ""
        try { id = sessionStorage.getItem(key) || "" } catch { /* storage unavailable */ }
        lastRequest.current = { digest, id: id || crypto.randomUUID() }
      }
      try {
        sessionStorage.setItem(key, lastRequest.current.id)
        sessionStorage.setItem(scope, JSON.stringify(lastRequest.current))
      } catch { /* keep the in-memory key */ }
      const saved = await banquet.createHallBooking({ ...payload, request_id: lastRequest.current.id })
      clearPending(scope, lastRequest.current, true)
      onCreated(saved.function, total ? afterSave : "")
    } catch (err) {
      const status = (err as { status?: number })?.status
      if (lastRequest.current.id && (isNetworkError(err) || !status || status >= 500)) {
        onInterrupted(lastRequest.current)
        setError(label("Confirmation was interrupted. Check the last booking before trying again.", "انقطع تأكيد الحفظ. تحقّق من الحجز الأخير قبل المحاولة مجددًا."))
      } else {
        clearPending(scope, lastRequest.current, false)
        setError(serverError(err))
      }
    } finally { submitting.current = false; setBusy(false) }
  }

  return <Sheet title={label("Book a hall", "حجز قاعة")} onClose={() => { if (!busy) onClose() }} wide>
    <form onSubmit={submit} className="space-y-4" dir={arabic ? "rtl" : "ltr"}>
      <fieldset disabled={busy || !!recovery} className="grid gap-3 sm:grid-cols-2">
        <Field label={label("Organizer", "اسم المنظّم")}><input className={inputCls} required value={customer} onChange={e => setCustomer(e.target.value)} /></Field>
        <Field label={label("Phone (optional)", "رقم الهاتف (اختياري)")}><input className={inputCls} type="tel" dir="ltr" value={phone} onChange={e => setPhone(e.target.value)} /></Field>
        <Field label={label("Booking date", "تاريخ المناسبة")}><input className={inputCls} type="date" required value={day} onChange={e => setDay(e.target.value)} /></Field>
        <Field label={label("Time slot", "الفترة")}><select className={inputCls} value={session} onChange={e => setSession(e.target.value)}>
          {Object.entries(sessions).map(([id, ar]) => <option key={id} value={id}>{arabic ? ar : id}</option>)}</select></Field>
        {custom && <>
          <Field label={label("Start time", "من الساعة")}><input className={inputCls} type="time" required value={fromTime} onChange={e => setFromTime(e.target.value)} /></Field>
          <Field label={label("End time", "إلى الساعة")}><input className={inputCls} type="time" required value={toTime} onChange={e => setToTime(e.target.value)} /></Field>
        </>}
        <Field label={label("Guests (optional)", "عدد الضيوف (اختياري)")}><input className={inputCls} type="number" min="1" step="1" value={pax} onChange={e => setPax(e.target.value)} /></Field>
        {venues.length === 1 ? <Field label={label("Hall", "القاعة")}><input className={inputCls} readOnly value={venues[0].venue_name} /></Field> :
        <Field label={label("Hall", "القاعة")}><select className={inputCls} required value={venue} onChange={e => setVenue(e.target.value)} disabled={!venues.length}>
          <option value="">{label("Select a hall", "اختر القاعة")}</option>{venues.map(hall => <option key={hall.name} value={hall.name} disabled={!hall.available}>
            {hall.venue_name}{!hall.available ? label(" — booked", " — محجوزة") : !hall.fits ? label(" — insufficient capacity", " — لا تتسع للعدد") : ""}
          </option>)}</select></Field>}
        {validWindow && !current && <p role="status" className="text-sm text-zinc-600 sm:col-span-2">{label("Checking availability…", "جارٍ التحقق من القاعات المتاحة…")}</p>}
        {current?.error ? <div className="sm:col-span-2"><ErrorNote error={current.error} />
          <Button type="button" variant="outline" onClick={() => setRetry(n => n + 1)}>{label("Check again", "إعادة التحقق")}</Button></div>
          : current && !venues.some(h => h.available) && <p role="status" className="text-sm sm:col-span-2">{label("No hall is available for this time.", "لا توجد قاعة متاحة لهذا الموعد.")}</p>}
        {chosen?.available && !chosen.fits && <p role="status" className="text-sm text-amber-800 sm:col-span-2">{label("The guest count exceeds this hall’s capacity.", "عدد الضيوف يتجاوز سعة القاعة.")}</p>}
        <Field label={label("Total hall rental", "إجمالي إيجار القاعة")} hint={total ? undefined : label("Leave blank until a price is agreed. A deposit requires a price.", "اتركه فارغًا حتى الاتفاق على السعر. يلزم تحديد الإيجار لقبض عربون.")}><input className={inputCls} type="number" min="0.01" step="0.01" aria-label={label("Total hall rental", "إجمالي إيجار القاعة")} value={total} onChange={e => setManualTotal(e.target.value)} /></Field>
        {showModes && <fieldset className="space-y-2 sm:col-span-2">
          <legend className="text-sm font-medium">طريقة السداد بعد الحفظ</legend>
          <div className="flex flex-wrap gap-2">
            {["", "Cash", ...walletCodes].map(code => {
              const disabled = !!code && (!Number(total) || (code !== "Cash" && !providers.includes(code)))
              return <Button key={code} type="button" disabled={disabled} aria-pressed={afterSave === code}
                variant={afterSave === code ? "primary" : "outline"} onClick={() => setAfterSave(code)}>
                {code === "" ? "لاحقًا" : code === "Cash" ? "نقدًا" : walletNames[code]}
              </Button>
            })}
          </div>
          <p className="text-xs text-zinc-600">حفظ الحجز لا يسجّل قبضًا. عند اختيار طريقة سداد تفتح الدفعة بعد الحفظ، وتحتاج الحوالة إلى اعتماد.</p>
        </fieldset>}
        {canBill && <Field label={label("Deposit received (optional)", "العربون المقبوض (اختياري)")}><input className={inputCls} type="number" min="0" max={total || undefined} step="0.01"
          value={deposit} onChange={e => setDeposit(e.target.value)} /></Field>}
        {takingMoney && <>
          <Field label={label("Payment method", "طريقة القبض")}><select className={inputCls} required value={mode} onChange={e => setMode(e.target.value)}>
            <option value="">{label("Select payment method", "اختر طريقة القبض")}</option>{payModes().map(name => <option key={name} value={name}>{arabic ? tenderNames[name] || name : name}</option>)}</select></Field>
          <Field label={label("Payment reference (optional)", "مرجع القبض (اختياري)")}><input className={inputCls} value={reference} onChange={e => setReference(e.target.value)} /></Field>
        </>}
      </fieldset>
      {recovery || <ErrorNote error={error || null} />}
      <div className="flex gap-2"><Button type="submit" disabled={busy || !!recovery || !chosen?.available || !validWindow}>{label("Save booking", "حفظ الحجز")}</Button>
        <Button type="button" disabled={busy} variant="outline" onClick={onClose}>{label("Cancel", "إلغاء")}</Button></div>
    </form>
  </Sheet>
}
