import { useState } from "react"
import { createPortal } from "react-dom"
import { call } from "../lib/api"
import { useT, t as translate } from "../lib/i18n"
import { serverError } from "../lib/resource"
import { Button } from "./ui/button"

const digits = (value: string) => value.replace(/\D/g, "").slice(0, 8)

// Administrator is always reported as unlocked, even before having a PIN.
// Enroll through the same authenticated self-service endpoint as the till.
export default function AdminCashierPinDialog({ onClose, onSaved }: {
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useT()
  const [pin, setPin] = useState("")
  const [repeat, setRepeat] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const ready = pin.length >= 4 && pin === repeat

  async function save() {
    if (!ready || busy) return
    setBusy(true)
    setError("")
    try {
      await call("kamra.api.set_cashier_pin", { pin })
      onSaved()
    } catch (e) {
      setError(serverError(e))
      setBusy(false)
    }
  }

  const inputClass = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2"
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-zinc-900/40 p-3">
      <form role="dialog" aria-modal="true" aria-label={t("Set your cashier PIN")}
        className="w-full max-w-sm space-y-4 rounded-xl bg-white p-5 shadow-xl"
        onSubmit={(e) => { e.preventDefault(); void save() }}
        onKeyDown={(e) => { if (e.key === "Escape" && !busy) onClose() }}>
        <h2 className="text-lg font-semibold">{t("Set your cashier PIN")}</h2>
        <p className="text-sm text-zinc-600">{t("4 to 8 digits.")}</p>
        <label className="block space-y-1 text-sm">
          <span>{t("New PIN")}</span>
          <input autoFocus className={inputClass} type="password" inputMode="numeric" autoComplete="off"
            value={pin} disabled={busy} onChange={(e) => setPin(digits(e.target.value))} />
        </label>
        <label className="block space-y-1 text-sm">
          <span>{t("Repeat new PIN")}</span>
          <input className={inputClass} type="password" inputMode="numeric" autoComplete="off"
            value={repeat} disabled={busy} onChange={(e) => setRepeat(digits(e.target.value))} />
        </label>
        {repeat.length >= 4 && pin !== repeat && (
          <p role="alert" className="text-sm text-rose-700">{t("The two PINs don't match.")}</p>
        )}
        {error && <p role="alert" className="text-sm text-rose-700">{translate(error)}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" disabled={busy} onClick={onClose}>{t("Cancel")}</Button>
          <Button type="submit" disabled={!ready || busy}>{busy ? t("Saving…") : t("Save")}</Button>
        </div>
      </form>
    </div>,
    document.body,
  )
}
