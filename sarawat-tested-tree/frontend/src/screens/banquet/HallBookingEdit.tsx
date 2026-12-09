import { useRef, useState } from "react"
import { banquet, type FunctionSheet } from "../../lib/api"
import { serverError } from "../../lib/resource"
import { t, useUILanguage } from "../../lib/i18n"
import { Button } from "../../components/ui/button"
import { Sheet } from "../../components/ui/sheet"
import { ErrorNote, Field, hallClock, inputCls, SESSIONS } from "./shared"

export default function HallBookingEdit({ fn, firstPrice, onClose, onSaved }: {
  fn: FunctionSheet; firstPrice: boolean; onClose: () => void; onSaved: () => Promise<void>
}) {
  const arabic = useUILanguage() === "ar"
  const label = (en: string, ar: string) => arabic ? ar : en
  const [organizer, setOrganizer] = useState(fn.customer_name)
  const [phone, setPhone] = useState(fn.customer_phone || "")
  const [date, setDate] = useState(fn.event_date)
  const [session, setSession] = useState(fn.session)
  const [start, setStart] = useState(hallClock(fn.start_time))
  const [end, setEnd] = useState(hallClock(fn.end_time))
  const [attendance, setAttendance] = useState(fn.attendees > 0 ? String(fn.attendees) : "")
  const [price, setPrice] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const multiDay = Boolean(fn.end_date && fn.end_date !== fn.event_date)
  const customHours = session === "Custom Hours"
  const changedDate = !multiDay && (date !== fn.event_date || session !== fn.session ||
    (customHours && (start !== hallClock(fn.start_time) || end !== hallClock(fn.end_time))))
  const changedCount = attendance !== (fn.attendees > 0 ? String(fn.attendees) : "")
  const changedName = organizer.trim() !== fn.customer_name
  const changedPhone = phone.trim() !== (fn.customer_phone || "")
  const priced = firstPrice && price !== ""
  const validPrice = !priced || (/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(price) && Number(price) > 0 && Number.isFinite(Number(price)))
  const dirty = changedDate || changedCount || changedName || changedPhone || priced
  const countValid = !changedCount || (attendance !== "" && Number.isSafeInteger(Number(attendance)) && Number(attendance) > 0)
  const dateValid = !changedDate || (date && session && (!customHours || (start && end && start !== end)))

  async function save() {
    if (lock.current || !dirty || !organizer.trim() || !countValid || !dateValid || !validPrice) return
    lock.current = true
    setBusy(true)
    setError("")
    try {
      await banquet.updateHallBooking(fn.name, {
        ...(changedName && { customer_name: organizer.trim() }),
        ...(changedPhone && { customer_phone: phone.trim() }),
        ...(changedCount && { attendees: Number(attendance) }),
        ...(priced && { agreed_total: Number(price) }),
        ...(changedDate && { event_date: date, session, ...(customHours && { start_time: start, end_time: end }) }),
      })
      await onSaved()
    } catch (e) { setError(serverError(e)) }
    finally { lock.current = false; setBusy(false) }
  }

  return <Sheet title={label("Edit booking", "تعديل الحجز")} onClose={() => { if (!busy) onClose() }}
    footer={<Button disabled={busy || !dirty || !organizer.trim() || !countValid || !dateValid || !validPrice} onClick={save}>
      {label("Save changes", "حفظ التعديلات")}</Button>}>
    <div className="space-y-4">
      <ErrorNote error={error} />
      <Field label={label("Organizer", "اسم المنظّم")}><input className={inputCls} disabled={busy} value={organizer}
        onChange={e => setOrganizer(e.target.value)} /></Field>
      <Field label={label("Phone", "رقم الهاتف")}><input className={inputCls} type="tel" disabled={busy} value={phone}
        onChange={e => setPhone(e.target.value)} /></Field>
      <Field label={label("Attendance", "عدد الحضور")}><input className={inputCls} type="number" min="1" step="1"
        disabled={busy} value={attendance} onChange={e => setAttendance(e.target.value)} /></Field>
      {firstPrice && <Field label={label("Agreed price", "السعر المتفق عليه")}>
        <input className={inputCls} type="number" inputMode="decimal" step="0.01" min="0.01" disabled={busy}
          value={price} onChange={e => setPrice(e.target.value)} /></Field>}
      {multiDay ? <p className="text-sm">{label("Booking dates", "تواريخ الحجز")} <bdi>{fn.event_date} – {fn.end_date}</bdi></p> : <>
        <Field label={label("Date", "التاريخ")}><input type="date" className={inputCls}
          disabled={busy} value={date} onChange={e => setDate(e.target.value)} /></Field>
        <Field label={label("Time slot", "الفترة")}><select className={inputCls} disabled={busy} value={session}
          onChange={e => setSession(e.target.value)}>
          {!session && <option value="">—</option>}
          {SESSIONS.map(slot => <option key={slot} value={slot}>{t(slot)}</option>)}
        </select></Field>
        {customHours && <div className="grid grid-cols-2 gap-3">
          <Field label={label("Start time", "وقت البداية")}><input className={inputCls} type="time" disabled={busy}
            value={start} onChange={e => setStart(e.target.value)} /></Field>
          <Field label={label("End time", "وقت النهاية")}><input className={inputCls} type="time" disabled={busy}
            value={end} onChange={e => setEnd(e.target.value)} /></Field>
        </div>}
      </>}
    </div>
  </Sheet>
}
