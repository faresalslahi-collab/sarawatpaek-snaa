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
const majlisTariffs = {"PMJ-A":10000,"PMJ-B":8000,"PMJ-C":15000,"VMJ-A":15000,"VMJ-B":30000,"VMJ-C":80000,"VMJ-G":40000}
const majlisPolicy = {...policy, tariffs: majlisTariffs, daily_majlis: Object.keys(majlisTariffs)}
for (const [code, tariff] of Object.entries(majlisTariffs)) {
  const min = tariff * 0.125, max = tariff * 0.25
  assert.equal(receptionDiscount(majlisPolicy, code, null).amount, 0)
  for (const amount of [min, max]) assert.equal(receptionDiscount(majlisPolicy, code, String(amount)).valid, true)
  for (const amount of [min-1,max+1,min+0.5]) assert.equal(receptionDiscount(majlisPolicy, code, String(amount)).valid, false)
}
for (const code of ["705","808","wedding","DBL"]) assert.equal(receptionDiscount(majlisPolicy, code, "1000"), null)
console.log("reception-discount-check: ok")
