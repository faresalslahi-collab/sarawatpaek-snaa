export interface ReceptionDiscountPolicy {
  request_only?: boolean
  daily_majlis?: string[]
  min_percent: number
  max_percent: number
  min_amounts?: Record<string, number>
  max_amounts?: Record<string, number>
  tariffs: Record<string, number>
}

export function receptionDiscount(
  policy: ReceptionDiscountPolicy | null | undefined, roomType: string, draft?: string | null, dayUse = false,
) {
  if (!policy || !Object.hasOwn(policy.tariffs, roomType)) return null
  if (dayUse && !policy.daily_majlis?.includes(roomType)) return null
  const tariff = policy.tariffs[roomType]
  const min = policy.min_amounts?.[roomType] ?? Math.ceil(tariff * policy.min_percent / 100)
  const max = policy.max_amounts?.[roomType] ?? Math.floor(tariff * policy.max_percent / 100)
  if (policy.request_only) return { tariff, min, max, amount: 0, valid: Number.isFinite(tariff) && tariff > 0, requestOnly: true }
  const amount = draft == null ? 0 : Number(draft)
  const valid = Number.isFinite(tariff) && tariff > 0 && (draft == null || (
    draft.trim() !== "" && Number.isInteger(amount) && amount >= min && amount <= max
  ))
  return { tariff, min, max, amount, valid }
}
