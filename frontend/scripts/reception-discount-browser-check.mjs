// Local Vite server only: exercise the real booking dialog using simulated availability.
import assert from "node:assert/strict"
import { chromium } from "playwright"

const origin = new URL(process.env.KAMRA_TEST_ORIGIN || "http://127.0.0.1:5182")
assert(["127.0.0.1", "localhost"].includes(origin.hostname))
const browser = await chromium.launch({
  ...(process.env.KAMRA_TEST_CHROMIUM ? { executablePath: process.env.KAMRA_TEST_CHROMIUM } : {}),
})
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  page.setDefaultTimeout(12000)
  const room = (name, room_type_name, base_price) => ({
    name, room_type_name, base_price, adults_capacity: 2, children_capacity: 0,
  })
  const roomTypes = [room("pmj", "Private majlis", 10000), room("dbl", "Double room", 15000),
    room("lsut", "Luxury suite", 40000), room("hall", "Event hall", 50000)]
  let policyAvailable = true
  const quotes = []
  const availability = []
  await page.route("**/api/method/**", async (route) => {
    const method = new URL(route.request().url()).pathname.split("/").pop()
    let data
    try { data = route.request().postDataJSON() } catch { data = {} }
    let message = []
    if (method === "kamra.api.whoami") message = { user: "reception@example.invalid", roles: ["Front Desk"] }
    if (method === "kamra.api.my_properties") message = [{ name: "Kamra Demo Palace" }]
    if (method === "kamra.api.csrf_token") message = "test"
    if (method === "kamra.api.cashier_pin_status") message = { required: false }
    if (method === "kamra.cashier.my_till") message = { required: false, open: true, who_can_open: [] }
    if (method === "kamra.rates.rate_options") message = { nights: [], plain: { room_total: 15000, amount_after_tax: 15000 }, plans: [], voucher: null }
    if (method === "kamra.api.booking_options") {
      message = {
        room_types: roomTypes, hotel_room_type_defaults: ["dbl", "lsut"], daily_majlis_type_names: ["pmj"],
        receptionist_discount_policy: policyAvailable ? {
          min_percent: 12.5, max_percent: 25, tariffs: { pmj: 10000, dbl: 15000, lsut: 40000 }, daily_majlis: ["pmj"],
        } : null,
        meal_plans: [], rate_plans: [], companies: [], travel_agents: [], experiences: [],
        property: { country: "Yemen", checkin_time: "14:00", checkout_time: "12:00" },
      }
    }
    if (method === "kamra.api.rooms_to_sell") {
      message = Object.fromEntries(roomTypes.map(({name}) => [name, {free: data.ready_now && name === "dbl" ? 0 : 1, without_room: false}]))
    }
    if (method === "kamra.api.available_rooms") {
      availability.push(data)
      message = data.ready_now && data.room_type === "dbl" ? [] : [
        { name: data.room_type + "-101", room_number: "101", housekeeping_status: "Clean" },
      ]
    }
    if (method === "kamra.api.get_quote") {
      quotes.push(data)
      // Test the form sends the correct terms. Persistence/ledger belong to the Frappe tests.
      message = { nights: 1, nightly: [], room_total: 15000, meal_total: 0, discount: 0,
        amount_before_tax: 15000, amount_after_tax: 15000, tax_amount: 0, tax_breakup: [] }
    }
    await route.fulfill({ json: { message } })
  })
  async function openBooking() {
    await page.goto(new URL("/pos", origin).href)
    await page.getByRole("button", { name: "New booking", exact: true }).click()
  }
  const roomType = page.locator("select").filter({ has: page.locator('option[value="pmj"]') })
  const discount = page.getByRole("checkbox", { name: "Apply reception discount" })
  await openBooking()
  await discount.waitFor()
  assert.equal(await roomType.inputValue(), "dbl")
  await discount.check()
  await page.waitForFunction(() => !!document.querySelector('input[type="number"][min="1875"]'))
  assert.equal(await page.locator('input[type="number"][min="1875"]').inputValue(), "1875")
  await roomType.selectOption("hall")
  await page.getByText("Reception discount applies only to eligible hotel rooms or private majlis bookings.").waitFor()
  assert.equal(await discount.count(), 0)
  await roomType.selectOption("pmj")
  await page.getByRole("radio", { name: "Day use" }).click()
  await page.getByText("Official daily rate").waitFor()
  await discount.check()
  const dailyAmount = page.getByLabel("Discount for this majlis booking")
  assert.equal(await dailyAmount.inputValue(), "1250")
  const [request] = await Promise.all([
    page.waitForRequest((req) => req.url().endsWith("kamra.api.get_quote") &&
      req.postDataJSON().room_type === "pmj" && req.postDataJSON().reception_discount_amount === 2500),
    dailyAmount.fill("2500"),
  ])
  const params = request.postDataJSON()
  assert.equal(params.check_in_date, params.check_out_date)
  await page.getByRole("radio", { name: "Walk-in" }).click()
  assert.equal(await roomType.inputValue(), "pmj", "an explicit majlis choice is not overwritten")
  assert.equal(await dailyAmount.inputValue(), "2500")
  assert.equal(await discount.count(), 1)
  await page.getByText("Daily rate after discount").waitFor()
  await roomType.selectOption("dbl")
  assert.equal(await discount.count(), 0, "same-day hotel room is not a private-majlis booking")

  await openBooking()
  await discount.waitFor()
  await page.getByRole("radio", { name: "Walk-in" }).click()
  await page.waitForFunction(() => [...document.querySelectorAll("select")].some((el) => el.value === "lsut"))
  assert.equal(await roomType.inputValue(), "lsut")
  assert.ok(availability.some((r) => r.room_type === "lsut" && r.ready_now))
  await discount.check()
  await page.waitForFunction(() => !!document.querySelector('input[type="number"][min="5000"]'))
  assert.equal(await page.locator('input[type="number"][min="5000"]').inputValue(), "5000")

  policyAvailable = false
  await openBooking()
  await page.getByText("Reception discount is not available for this account.").waitFor()
  assert.equal(await roomType.inputValue(), "dbl")
  assert.equal(await discount.count(), 0)
  assert.ok(quotes.some((r) => r.room_type === "dbl"))
  console.log("Booking discount browser checks passed (mock API; no live writes).")
} finally {
  await browser.close()
}
