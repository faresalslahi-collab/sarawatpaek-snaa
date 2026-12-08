import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const file = new URL("../src/lib/receptionDiscount.ts", import.meta.url)
const { outputText } = ts.transpileModule(fs.readFileSync(file, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
})
const exports = {}
new Function("exports", outputText)(exports)
const { receptionDiscount } = exports
const policy = { min_percent: 12.5, max_percent: 25, tariffs: { suite: 40000, deluxe: 20000, double: 15000 } }

for (const [type, min, max] of [["suite", 5000, 10000], ["deluxe", 2500, 5000], ["double", 1875, 3750]]) {
  const full = receptionDiscount(policy, type, null)
  assert.equal(full.amount, 0)
  assert.equal(full.valid, true)
  assert.deepEqual([full.min, full.max], [min, max])
  for (const amount of [min, min + 1, max])
    assert.equal(receptionDiscount(policy, type, String(amount)).valid, true)
  for (const amount of ["", "0", String(min - 1), String(max + 1), String(min + 0.5), "Infinity"])
    assert.equal(receptionDiscount(policy, type, amount).valid, false)
}
assert.equal(receptionDiscount({ ...policy, tariffs: { unpriced: 0 } }, "unpriced").valid, false)
assert.equal(receptionDiscount(policy, "majlis", "800"), null)
assert.equal(receptionDiscount(null, "suite", "8000"), null)
const majlisPolicy = { ...policy, tariffs: { ...policy.tariffs, majlis: 10000 }, daily_majlis: ["majlis"] }
assert.equal(receptionDiscount(majlisPolicy, "majlis", "2500", true).valid, true)
assert.equal(receptionDiscount(majlisPolicy, "majlis", "2501", true).valid, false)
assert.equal(receptionDiscount(majlisPolicy, "majlis", "2500", false).valid, true)
assert.equal(receptionDiscount(majlisPolicy, "double", "1875", true), null)
assert.equal(receptionDiscount(majlisPolicy, "ticket-705", "2500", true), null)
console.log("reception-discount-check: ok")
