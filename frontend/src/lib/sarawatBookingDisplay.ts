// Booking-summary presentation only. Do not use for check-in, checkout, or
// permissions: refundable security already taken must remain visible/manageable.
const SARAWAT = "فندق ومنتجع السروات بارك"
const TYPES = new Set([
  "DBL", "TWN", "TRP", "DLUX", "MSUT", "LSUT",
  "PMJ-A", "PMJ-B", "PMJ-C", "VMJ-A", "VMJ-B", "VMJ-C", "VMJ-G", "PMJ-705",
].map((code) => `${SARAWAT}-${code}`))
const PRE_STAY = new Set(["Waitlist", "Inquiry", "Quoted", "Requested", "Held", "Pending Payment", "Confirmed"])
const MANAGEMENT = new Set(["Administrator", "System Manager", "Hotel Admin", "Finance", "Revenue Manager"])

export function hideBookingSecurityDeposit(input: {
  property: string
  roomType: string | null
  reservationStatus: string
  roles: readonly string[]
  isAdministrator: boolean
  deposit: {
    status: string
    collected: number
    held: number
    withheld: number
    refunded: number
    blocks_checkout: boolean
    history: readonly unknown[]
  }
}): boolean {
  if (input.property !== SARAWAT || !input.roomType || !TYPES.has(input.roomType)) return false
  if (!PRE_STAY.has(input.reservationStatus)) return false
  if (input.isAdministrator || !input.roles.includes("Front Desk") || input.roles.some((role) => MANAGEMENT.has(role))) return false
  const d = input.deposit
  return !d.blocks_checkout && !d.history.length &&
    d.collected === 0 && d.held === 0 && d.withheld === 0 && d.refunded === 0 &&
    ["None", "Required", "Waived"].includes(d.status)
}
