import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import test from "node:test"

import { hideBookingSecurityDeposit as hide } from "../src/lib/sarawatBookingDisplay.ts"

const property = "فندق ومنتجع السروات بارك"
const deposit = {
  status: "Required", collected: 0, held: 0, withheld: 0, refunded: 0,
  blocks_checkout: false, history: [],
}
const base = {
  property, roomType: `${property}-DBL`, reservationStatus: "Confirmed",
  roles: ["Front Desk"], isAdministrator: false, deposit,
}
test("uncollected security is hidden only for Sarawat reception bookings", () => {
  for (const code of ["DBL", "TWN", "TRP", "DLUX", "MSUT", "LSUT", "PMJ-A", "PMJ-B", "PMJ-C", "VMJ-A", "VMJ-B", "VMJ-C", "VMJ-G"]) {
    assert.equal(hide({ ...base, roomType: `${property}-${code}` }), true, code)
  }
  for (const props of [
    { property: "Other property" }, { roomType: `${property}-TICKET-705` }, { roomType: null },
    { isAdministrator: true }, { roles: ["Hotel Admin"] }, { roles: ["Front Desk", "Finance"] },
    { roles: ["Front Desk", "System Manager"] }, { reservationStatus: "Checked In" },
    { reservationStatus: "Checked Out" }, { reservationStatus: "Cancelled" },
  ]) assert.equal(hide({ ...base, ...props }), false, JSON.stringify(props))
})
test("recorded security and checkout blockers keep their management panel", () => {
  for (const props of [
    { held: 5000 }, { collected: 5000 }, { withheld: 5000 }, { refunded: 5000 },
    { blocks_checkout: true }, { history: [{ kind: "Collected" }] }, { status: "Held" },
  ]) assert.equal(hide({ ...base, deposit: { ...deposit, ...props } }), false, JSON.stringify(props))
})
test("the existing booking drawer keeps advance and checkout controls", async () => {
  const source = await readFile(new URL("../src/screens/ReservationDetail.tsx", import.meta.url), "utf8")
  assert.match(source, /d\.deposit && \(d\.deposit\.can_take \|\| d\.deposit\.paid > 0\) && \(\s*<DepositPanel/)
  assert.match(source, /d\.security_deposit && !d\.security_deposit\.hide_from_workflow && !hideBookingSecurityDeposit\(\{[^]*?\}\) && \(\s*<SecurityDepositPanel/)
  assert.match(source, /d\.actions\.can_check_out && d\.security_deposit\?\.blocks_checkout/)
})
