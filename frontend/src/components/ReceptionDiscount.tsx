import { useId } from "react"
import { useT } from "../lib/i18n"
import { cur, fmtAmount } from "../lib/money"
import type { receptionDiscount } from "../lib/receptionDiscount"

type Discount = NonNullable<ReturnType<typeof receptionDiscount>>

export default function ReceptionDiscount({ discount, draft, onChange, daily = false }: {
  discount: Discount
  draft?: string | null
  daily?: boolean
  onChange: (amount: string | null) => void
}) {
  const { t } = useT()
  const hintId = useId()
  const money = (value: number) => `${fmtAmount(value)} ${cur()}`
  if (!(discount.tariff > 0)) {
    return <p role="alert" className="text-sm text-rose-700">{daily ? t("An official daily rate is required for this majlis.") : t("An official nightly rate is required for this room type.")}</p>
  }
  if (discount.requestOnly) return (
    <div dir="rtl" className="rounded-xl border p-3 text-sm">
      <strong>{daily ? "السعر اليومي" : "سعر الليلة"} {money(discount.tariff)}</strong>
      <p>لأي خصم إضافي، افتح فاتورة الإقامة وأرسل «طلب خصم الإقامة» مع السبب لاعتماد المالك.</p>
    </div>
  )
  return (
    <div className="w-full space-y-2 rounded-xl border border-brand-200 bg-brand-50/40 p-3 text-sm">
      <div className="flex justify-between gap-3">
        <span>{daily ? t("Official daily rate") : t("Official nightly rate")}</span>
        <strong className="tabular-nums">{money(discount.tariff)}</strong>
      </div>
      <label className="inline-flex items-center gap-2">
        <input type="checkbox" checked={draft != null}
          onChange={(e) => onChange(e.target.checked ? String(discount.min) : null)} />
        {t("Apply reception discount")}
      </label>
      {draft != null && (
        <>
          <label className="block">
            <span className="mb-1 block">{daily ? t("Discount for this majlis booking") : t("Discount per room per night")}</span>
            <input className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-2"
              type="number" inputMode="numeric" min={discount.min} max={discount.max}
              step={1} required value={draft} aria-invalid={!discount.valid}
              aria-describedby={hintId} onChange={(e) => onChange(e.target.value)} />
          </label>
          <p id={hintId} className={discount.valid ? "text-zinc-600" : "text-rose-700"}>
            {t("Allowed discount: {min} to {max}", { min: money(discount.min), max: money(discount.max) })}
          </p>
          {discount.valid && (
            <div className="flex justify-between gap-3 font-medium" aria-live="polite">
              <span>{daily ? t("Daily rate after discount") : t("Nightly rate after discount")}</span>
              <span className="tabular-nums">{money(discount.tariff - discount.amount)}</span>
            </div>
          )}
        </>
      )}
    </div>
  )
}
