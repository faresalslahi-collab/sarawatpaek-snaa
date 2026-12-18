export const officialSite = typeof window !== "undefined" &&
  window.location.hostname === "sarawatpark-official.nvi.frappe.cloud"

export const walletNames: Record<string, string> = {
  JIB: "جيب", KURAIMI: "الكريمي", ONE_CASH: "ون كاش",
}
export const walletCodes = Object.keys(walletNames)
export const isWallet = (mode: string) => Object.hasOwn(walletNames, mode)
export const receptionModes = (modes: string[]) =>
  officialSite ? modes.filter(m => m !== "Card") : modes
