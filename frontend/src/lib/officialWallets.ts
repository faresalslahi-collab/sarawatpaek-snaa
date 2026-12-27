export const officialSite = typeof window !== "undefined" &&
  window.location.hostname === "sarawatpark-official.nvi.frappe.cloud"

export const walletNames: Record<string, string> = {
  JIB: "جيب", KURAIMI: "الكريمي", ONE_CASH: "ون كاش",
}
export const walletCodes = Object.keys(walletNames)
export const isWallet = (mode: string) => Object.hasOwn(walletNames, mode)
export const receptionModes = (modes: string[]) =>
  officialSite ? modes.filter(m => m !== "Card") : modes

/** Front Desk cashiers use the same till for stays and admission. Keep
 * restaurant navigation for staff with an explicit management role. */
export function receptionOnly(roles: string[]) {
  return officialSite && roles.includes("Front Desk") &&
    !roles.some(role => ["Administrator", "System Manager", "Hotel Admin", "F&B Manager"].includes(role))
}

export const limitedDesk = (roles: string[]) => officialSite && roles.includes("Sarawat Reception Limited")
export function receptionPath(path: string) {
  return /^\/(?:apps|in-house|arrivals|departures|reservations|majlis-tickets|tape|room-board|guests|billing|calendar|grc|cancelled|banquet|banquet-month|venue-calendar)(?:\/|$)/.test(path)
    || ["/", "/cashier", "/cashier/custody", "/cashier/sessions", "/cashier/shift-report"].includes(path)
}
