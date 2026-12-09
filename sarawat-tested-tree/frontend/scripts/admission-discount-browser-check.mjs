// Run against the local Vite dev server, never a live hotel site.
// The app is real; API responses simulate a sale without touching a database.
import assert from "node:assert/strict"
import { chromium } from "playwright"

const origin = new URL(process.env.KAMRA_TEST_ORIGIN || "http://127.0.0.1:5179")
assert(["127.0.0.1", "localhost"].includes(origin.hostname))
const browser = await chromium.launch({
  ...(process.env.KAMRA_TEST_CHROMIUM ? { executablePath: process.env.KAMRA_TEST_CHROMIUM } : {}),
  args: ["--no-sandbox"],
})
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  page.setDefaultTimeout(15000)
  const outlets = [
    { name: "test-admission", outlet_name: "المجالس العامة والتذاكر", kot_mode: "No kitchen", gst_rate: 0, fixed_admission_prices: true },
    { name: "test-shisha", outlet_name: "الشيش", kot_mode: "No kitchen", gst_rate: 0, fixed_admission_prices: false },
  ]
  const tickets = [705, 808].map((n, i) => ({
    name: `ticket-${n}`, item_name: `Ticket ${n}`, category: "Tickets", price: [1500, 2000][i],
  }))
  const sent = []
  await page.route("**/api/method/**", async (route) => {
    const method = new URL(route.request().url()).pathname.split("/").pop()
    let message = []
    if (method === "kamra.api.whoami") message = { user: "Administrator", roles: ["System Manager"] }
    if (method === "kamra.api.my_properties") message = [{ name: "Kamra Demo Palace" }]
    if (method === "kamra.api.csrf_token") message = "test"
    if (method === "kamra.api.property_locale") message = { currency: "YER", locale: "en", outlet_payment_modes: ["Cash"] }
    if (method === "kamra.pos.outlets") message = outlets
    if (method === "kamra.pos.outlet_shift") message = { required: false }
    if (method === "kamra.pos.pos_menu") message = { categories: [{ category: "Tickets", items: tickets }] }
    if (method === "kamra.pos.send_order") {
      sent.push(route.request().postDataJSON())
      message = { order: "TEST-1", fired_items: [] }
    }
    if (method === "kamra.pos.order_detail") {
      message = { name: "TEST-1", order_type: "Takeaway", status: "Confirmed", subtotal: 3500,
        order_total: 3500, discount_amount: 0, items: [], kot_tickets: [], nc: 0 }
    }
    await route.fulfill({ json: { message } })
  })

  await page.goto(new URL("/pos/admission", origin).href)
  await page.getByRole("button", { name: /Ticket 705/ }).click()
  await page.getByRole("button", { name: /Ticket 808/ }).click()
  assert.equal(await page.getByRole("button", { name: "Discount", exact: true }).count(), 0)
  await page.getByRole("button", { name: "Bill actions" }).click()
  assert.equal(await page.getByRole("button", { name: /Complimentary/ }).count(), 0)
  await page.keyboard.press("F4")
  await page.getByRole("button", { name: /Cash/ }).first().waitFor()
  assert.equal(await page.getByRole("button", { name: /Complimentary/ }).count(), 0)
  assert.equal(sent.length, 1)
  assert.equal(sent[0].outlet, "test-admission")
  assert.equal(sent[0].discount, 0)
  assert.deepEqual(sent[0].items.map((i) => i.menu_item).sort(), ["ticket-705", "ticket-808"])

  await page.goto(new URL("/pos/shisha", origin).href)
  await page.getByRole("button", { name: /Ticket 705/ }).waitFor()
  await page.getByRole("button", { name: "Discount", exact: true }).waitFor()
  console.log("Admission browser checks passed (mock API, no live transactions).")
} finally {
  await browser.close()
}
