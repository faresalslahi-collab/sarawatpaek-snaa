// Real screens against a synthetic local API. Never target a hotel site.
import assert from "node:assert/strict"
import { chromium } from "playwright"

const root = new URL(process.env.KAMRA_TEST_ORIGIN || "http://127.0.0.1:5179")
assert(["127.0.0.1", "localhost"].includes(root.hostname))
const browser = await chromium.launch({
  ...(process.env.KAMRA_TEST_CHROMIUM ? { executablePath: process.env.KAMRA_TEST_CHROMIUM } : {}),
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
})
const outlet = { name: "fixture-admission", outlet_name: "المجالس العامة والتذاكر",
  kot_mode: "No kitchen", gst_rate: 0, fixed_admission_prices: true }
const terminals = [
  { name: "fixture-reception", terminal_name: "Fixture reception", kind: "Front Desk", outlet: null },
  { name: "fixture-tickets", terminal_name: "Fixture tickets", kind: "Other", outlet: outlet.name },
].map((item) => ({ ...item, sessions: [], bill_printer: null, disabled: 0, default_float: 0 }))
const catalog = {
  categories: [{ category: "Tickets", items: [
    { name: "fixture-705", item_name: "Ticket 705", category: "Tickets", price: 1500 },
    { name: "fixture-808", item_name: "Ticket 808", category: "Tickets", price: 2000 },
  ] }],
}
const fakeReads = {
  "kamra.api.whoami": { user: "Administrator", roles: ["System Manager"], can: {
    "POS Order": ["read", "take_orders"], "Cashier Session": ["read", "manage_cash_office"],
    "Kitchen Printer": ["read", "print_tickets"],
  } },
  "kamra.api.my_properties": [{ name: "Fixture Hotel" }],
  "kamra.api.csrf_token": "test",
  "kamra.api.property_locale": { currency: "YER", locale: "en", outlet_payment_modes: ["Cash"] },
  "kamra.cashier.tills_board": { business_date: "2026-12-06", named_terminal_required: true,
    tills: terminals, pending_transfers: [], variance_review: [] },
  "kamra.cashier.terminals": terminals,
  "kamra.pos.outlets": [outlet],
  "kamra.pos.pos_menu": catalog,
  "kamra.pos.outlet_shift": { required: true },
}
const writes = []
async function openPage(routeName, needsFailure) {
  const page = await browser.newPage()
  const counts = new Map()
  page.setDefaultTimeout(15000)
  await page.addInitScript(() => {
    localStorage.setItem("kamra_lang", "en")
    localStorage.setItem("kamra_property", "Fixture Hotel")
  })
  await page.route("**/api/method/**", async (route) => {
    const url = new URL(route.request().url())
    const method = url.pathname.split("/").at(-1)
    counts.set(method, (counts.get(method) || 0) + 1)
    if (/cashier\.(open_session|close_session|save_terminal|cash_drop|post_paid_out)|pos\.(send_order|pay_order)/.test(method)) {
      writes.push(method)
    }
    if (needsFailure(method, counts.get(method))) {
      await route.fulfill({ status: 503, body: "upstream connect error: remote refused stream reset" })
    } else {
      await route.fulfill({ json: { message: fakeReads[method] ?? [] } })
    }
  })
  await page.goto(new URL(routeName, root).href)
  return { page, counts }
}

try {
  const admission = await openPage("/pos/admission", (method, count) =>
    (method === "kamra.pos.outlets" && count <= 2) || (method === "kamra.pos.pos_menu" && count === 1))
  await admission.page.getByRole("button", { name: /Ticket 705/ }).waitFor()
  await admission.page.getByRole("button", { name: /Ticket 808/ }).waitFor()
  assert.equal(await admission.page.getByRole("button", { name: "Discount", exact: true }).count(), 0)
  assert.ok(admission.counts.get("kamra.pos.outlets") >= 3)
  assert.equal(admission.counts.get("kamra.pos.pos_menu"), 2)

  const board = await openPage("/cashier/board", (method, count) =>
    method === "kamra.pos.outlets" || (method === "kamra.cashier.tills_board" && count <= 2))
  await board.page.getByRole("heading", { name: /Fixture reception Closed/ }).waitFor()
  await board.page.getByRole("heading", { name: /Fixture tickets Closed/ }).waitFor()
  await board.page.getByRole("alert").waitFor()
  assert.ok(board.counts.get("kamra.cashier.tills_board") >= 3)
  assert.ok(board.counts.get("kamra.pos.outlets") >= 4)
  assert.equal(await board.page.getByRole("button", { name: "Add terminal" }).isEnabled(), false)

  const broken = await openPage("/cashier/board", (method) =>
    ["kamra.cashier.tills_board", "kamra.cashier.terminals"].includes(method))
  await broken.page.getByRole("alert").waitFor()
  assert.equal(await broken.page.getByText(/No terminals yet/).count(), 0)
  assert.equal(await broken.page.getByRole("button", { name: "Add terminal" }).isEnabled(), false)
  assert.deepEqual(writes, [])
  console.log("Browser checks passed: ticket recovery, board survives optional failure, no false empty state, zero writes.")
} finally {
  await browser.close()
}
