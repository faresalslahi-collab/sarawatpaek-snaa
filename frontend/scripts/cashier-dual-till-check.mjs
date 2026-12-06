import assert from "node:assert/strict"
import { chromium } from "playwright"

// Use a local Vite server. Never contact a hotel or take a real payment.
const base = process.env.KAMRA_CASHIER_TEST_URL || "http://127.0.0.1:5179"
assert.equal(new URL(base).hostname, "127.0.0.1")
const browser = await chromium.launch({
  executablePath: process.env.KAMRA_CHROMIUM_PATH,
  headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"],
})
const property = "Synthetic hotel"
const own = "cashier-fixture@example.invalid"
const tills = [
  { name: "fixture-tickets", terminal_name: "My tickets", kind: "Other", outlet: "admission", default_float: 0 },
  { name: "fixture-reception", terminal_name: "My reception", kind: "Front Desk", outlet: null, default_float: 0 },
]
const sessions = [{
  name: "shift-tickets", cashier_terminal: tills[0].name, terminal: tills[0].terminal_name,
  outlet: "admission", open: true, status: "Open", opening_float: 0, expected_cash: 1300,
}]
const calls = []
let mismatch = false

try {
  const page = await browser.newPage()
  await page.addInitScript(({ property }) => {
    localStorage.setItem("kamra_property", property)
    localStorage.setItem("kamra-lang", "en")
  }, { property })
  await page.route("**/api/method/**", async (route) => {
    const req = route.request()
    assert.equal(new URL(req.url()).hostname, "127.0.0.1")
    const name = req.url().split("/api/method/")[1].split("?")[0]
    const args = req.postDataJSON() || {}
    calls.push([name, args])
    let message = {
      "kamra.api.whoami": { user: own, full_name: "Test cashier", roles: ["Front Desk"] },
      "kamra.api.my_properties": [{ name: property, property_name: property }],
      "kamra.api.property_locale": { currency: "YER", currency_symbol: "YER", instant_payment_modes: [], payment_modes: [], outlet_payment_modes: [], enabled_languages: ["en", "ar"] },
      "kamra.public_api.site_info": { demo_mode: false },
      "kamra.api.cashier_pin_status": { required: false, has_pin: false, must_reset: false, locked: false, unlocked: true },
    }[name]

    if (name === "kamra.cashier.terminals") {
      message = tills.map(t => ({...t, open_session: sessions.some(s => s.cashier_terminal === t.name) ? { user: own } : null}))
    } else if (name === "kamra.cashier.current_session") {
      const selected = args.cashier_terminal ? sessions.find(s => s.cashier_terminal === args.cashier_terminal) : sessions.at(-1)
      message = {
        ...selected, outlet: mismatch && selected?.cashier_terminal === tills[1].name ? "admission" : selected?.outlet,
        open: Boolean(selected), named_terminal_required: true,
        open_tills: sessions.map(({ name, cashier_terminal, terminal }) => ({ name, cashier_terminal, terminal })),
      }
    } else if (name === "kamra.cashier.open_session") {
      assert.equal(args.cashier_terminal, tills[1].name)
      assert.equal(args.opening_float, 0)
      assert.equal(sessions.length, 1)
      const s = {
        name: "shift-reception", cashier_terminal: tills[1].name, terminal: tills[1].terminal_name,
        outlet: null, open: true, status: "Open", opening_float: 0, expected_cash: 0,
      }
      sessions.push(s)
      message = s
    } else if (name === "kamra.cashier.post_paid_out") {
      assert.equal(args.session, "shift-tickets", "use the viewed till, not the newest reception till")
      assert.equal(args.amount, 100)
      message = { ok: true }
    }
    await route.fulfill({ json: { message: message ?? [] } })
  })

  await page.goto(base + "/cashier")
  await page.getByText("Open another till", { exact: true }).waitFor({ timeout: 12000 })
  const till = page.locator("select").filter({ has: page.locator('option[value="fixture-reception"]') })
  await till.waitFor()
  assert.deepEqual(await till.locator("option").evaluateAll(nodes => nodes.map(n => n.value)), ["", "fixture-reception"])
  await till.selectOption("fixture-reception")
  await page.getByRole("button", { name: "Open session", exact: true }).click()
  await page.getByRole("button", { name: "My reception", exact: true }).waitFor()
  await page.getByRole("button", { name: "My tickets", exact: true }).waitFor()
  assert.equal(await page.getByText("Open another till", { exact: true }).count(), 0)
  assert.equal(calls.filter(([method]) => method === "kamra.cashier.open_session").length, 1)
  assert.equal(calls.some(([method]) => /close_session|record_cashier_txn/.test(method)), false)

  await page.getByRole("button", { name: "My tickets", exact: true }).click()
  await page.waitForFunction(() => [...document.querySelectorAll("button")].some(b => b.textContent === "My tickets" && b.className.includes("border-brand-600")))
  // There is one scoped Reason input on the Paid out card. Fill its sibling amount.
  const paidCard = page.getByPlaceholder("Reason", {exact:true}).locator("..")
  await page.getByPlaceholder("Reason", {exact:true}).fill("Synthetic expense")
  await paidCard.getByPlaceholder("Amount", {exact:true}).fill("100")
  const posted = page.waitForResponse(res => res.url().includes("kamra.cashier.post_paid_out"))
  await page.getByRole("button", {name:"Post", exact:true}).click()
  await posted
  assert.equal(calls.filter(([name]) => name === "kamra.cashier.post_paid_out").length, 1)
  mismatch = true
  await page.getByRole("button", { name: "My reception", exact: true }).click()
  await page.getByRole("alert").filter({ hasText: "This shift is linked to a different outlet" }).waitFor()
  console.log("PASS: open only own reception alongside tickets, switch tills, route a mocked payout by viewed shift; detect mismatched outlet; no real activity")
} finally {
  await browser.close()
}
