/** These RPCs are live reads even though the Frappe client transports them as POST.
 *  No open/close, cash movement, payment, or other write may be retried here. */
const OPERATIONAL_READS = [
  "kamra.cashier.tills_board",
  "kamra.cashier.terminals",
  "kamra.cashier.current_session",
  "kamra.printing.printers",
  "kamra.pos.outlets",
  "kamra.pos.pos_menu",
  "kamra.pos.outlet_shift",
] as const

export type OperationalRead = (typeof OPERATIONAL_READS)[number]

const GATEWAY_STATUSES = new Set([502, 503, 504])
const BACKOFF = [450, 1050, 1900]
const wait = (ms: number) =>
  new Promise<void>((resolve) => setTimeout(resolve, ms + Math.floor(Math.random() * 175)))

export async function retryOperationalRead<T>(
  method: OperationalRead,
  read: () => Promise<T>,
  pause: (ms: number) => Promise<void> = wait,
): Promise<T> {
  if (!(OPERATIONAL_READS as readonly string[]).includes(method)) {
    throw new Error("Only audited operational reads can be retried.")
  }
  for (let attempt = 0; ; attempt++) {
    try {
      return await read()
    } catch (error) {
      const status = (error as { status?: number } | null)?.status
      if (attempt >= BACKOFF.length || status === undefined || !GATEWAY_STATUSES.has(status)) throw error
      await pause(BACKOFF[attempt])
    }
  }
}
