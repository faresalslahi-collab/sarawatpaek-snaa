import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const source = new URL("../src/lib/operationalReads.ts", import.meta.url)
const { outputText } = ts.transpileModule(fs.readFileSync(source, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
})
const exports = {}
new Function("exports", outputText)(exports)
const { retryOperationalRead } = exports
const fault = (status) => Object.assign(new Error(`HTTP ${status}`), { status })
const pauses = []
const pause = async (ms) => { pauses.push(ms) }

let n = 0
assert.equal(await retryOperationalRead("kamra.pos.outlets", async () => {
  if (++n < 3) throw fault(n === 1 ? 503 : 502)
  return "real catalog"
}, pause), "real catalog")
assert.equal(n, 3)
assert.deepEqual(pauses.splice(0), [450, 1050])

n = 0
const timeout = fault(504)
await assert.rejects(retryOperationalRead("kamra.cashier.tills_board", async () => {
  n++
  throw timeout
}, pause), (error) => error === timeout)
assert.equal(n, 4)
assert.deepEqual(pauses.splice(0), [450, 1050, 1900])

for (const status of [400, 401, 403, 404, 409, 429, 500]) {
  n = 0
  const rejected = fault(status)
  await assert.rejects(retryOperationalRead("kamra.cashier.current_session", async () => {
    n++
    throw rejected
  }, pause), (error) => error === rejected)
  assert.equal(n, 1)
}

for (const write of [
  "kamra.cashier.open_session", "kamra.cashier.close_session", "kamra.cashier.cash_drop",
  "kamra.cashier.post_paid_out", "kamra.pos.pay_order", "kamra.pos.send_order",
]) {
  await assert.rejects(retryOperationalRead(write, async () => {
    assert.fail("Write ran through the operational-read retry")
  }, pause), /Only audited operational reads/)
}
assert.deepEqual(pauses, [])
console.log("Operational read retry checks passed: recovery, bounded failure, permission errors and writes.")
