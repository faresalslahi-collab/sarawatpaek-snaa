/** Pick the booking dialog's default room type (#549).
 *
 * `roomTypes` must already be cheapest-first (then name). Prefer the first
 * type that has at least one free room for the selected dates; if none do,
 * fall back to the first configured type so the form still has a value.
 * A mixed-use hotel's catalog can define its overnight accommodation types.
 * Its general booking defaults stay within that group even on sold-out dates;
 * explicitly selected types are handled by the caller, not by this function.
 */
export function pickDefaultRoomType(
  roomTypes: { name: string }[],
  availableCount: Record<string, number>,
  hotelRoomTypes?: string[] | null,
): string {
  if (!roomTypes.length) return ""
  const overnight = hotelRoomTypes?.length ? roomTypes.filter((rt) => hotelRoomTypes.includes(rt.name)) : []
  const candidates = overnight.length ? overnight : roomTypes
  const withRooms = candidates.find((rt) => (availableCount[rt.name] ?? 0) > 0)
  return withRooms?.name ?? candidates[0].name
}

export function receptionDiscountVisibility(
  overnight: boolean, roomType: string, hotelRoomTypes: string[] | null | undefined,
  policyAvailable: boolean,
): "ineligible" | "unavailable" | null {
  if (!overnight || !roomType || !hotelRoomTypes) return null
  if (!hotelRoomTypes.includes(roomType)) return "ineligible"
  return policyAvailable ? null : "unavailable"
}
