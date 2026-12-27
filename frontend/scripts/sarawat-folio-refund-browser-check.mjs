// Browser acceptance for the real FolioView with a disposable simulated API.
import assert from "node:assert/strict"
import { chromium } from "playwright"

const origin = new URL(process.env.KAMRA_TEST_ORIGIN || "http://127.0.0.1:5182")
assert(["127.0.0.1", "localhost"].includes(origin.hostname))
const browser = await chromium.launch({executablePath: process.env.KAMRA_TEST_CHROMIUM})
const property = "فندق ومنتجع السروات بارك"
const folio = "CI-FOLIO-ALLOWANCE"
let refunded = false
let systemManager = true
let writes = 0
let previews = 0
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  page.setDefaultTimeout(15000)
  page.on("pageerror", (error) => console.error(error.stack ?? error.message))
  await page.route("**/api/method/**", async (route) => {
    const method = new URL(route.request().url()).pathname.split("/").pop()
    let payload = {}
    try { payload = route.request().postDataJSON() } catch { /* GET */ }
    let message = []
    if (method === "kamra.api.whoami") message = {
      user: "test-cashier@example.invalid", roles: systemManager ? ["System Manager"] : ["Front Desk"],
    }
    if (method === "kamra.api.linked_records") message = { folios: [], reservations: [] }
    if (method === "kamra.api.correct_charged_nights") message = { nights: [] }
    if (method === "kamra.api.my_properties") message = [{ name: property }]
    if (method === "kamra.api.csrf_token") message = "test"
    if (method === "kamra.api.cashier_pin_status") message = { required: false }
    if (method === "kamra.cashier.my_till") message = { required: false, open: true, who_can_open: [] }
    if (method === "kamra.ledger.list_exchange_rates") message = { business_date: "2026-12-09", rates: [] }
    if (method === "kamra.api.allowance_requests") message = {
      requests: [{ name: "CI-PENDING", amount: 700, status: "Pending" }], can_decide: false,
    }
    if (method === "kamra.api.folio_invoice") message = {
      security_collection_disabled: true,
      booking_discount_only: true,
      folio: {
        name: folio, property, status: "Open", folio_type: "Guest", guest_name: "CI Guest",
        charges: [
          { name: "room", posting_date: "2026-12-09", charge_type: "Room", description: "Suite", amount: 30000,
            reception_discount_amount: 10000, gst_rate: 0, gst_amount: 0, total: 30000 },
          { name: "discount", posting_date: "2026-12-09", charge_type: "Allowance", description: "Approved price correction",
            allowance_serial: "CI-ALW", amount: -5000, gst_rate: 0, gst_amount: 0, total: -5000 },
        ],
        payments: [
          { payment_kind: "Payment", posting_date: "2026-12-09", mode: "Cash", amount: 30000, reference: "CI-RECEIPT" },
          ...(refunded ? [{ payment_kind: "Refund", posting_date: "2026-12-09", mode: "Cash", amount: -5000 }] : []),
        ],
        charges_total: 25000, tax_total: 0, grand_total: 25000,
        payments_total: refunded ? 25000 : 30000, balance: refunded ? 0 : -5000,
      },
      property: { name: property, address: "" },
      stay: { reservation: "CI-STAY", room: "CI-601", room_type: "Suite", nights: 1, adults: 1,
              check_in: "2026-12-09", check_out: "2026-12-10" },
      gst_summary: [],
    }
    if (method === "kamra_erpnext_integration.allowance_refund.preview_allowance_refund") {
      previews++
      assert.deepEqual(payload, { folio_name: folio })
      message = { eligible: true, folio, allowance_request: "CI-APPROVED", allowance_serial: "CI-ALW",
                   amount: 5000, currency: "YER", mode: "Cash", session: "CI-TILL",
                   till_label: "صندوق الاختبار", business_date: "2026-12-09" }
    }
    if (method === "kamra_erpnext_integration.allowance_refund.refund_allowance_credit") {
      writes++
      assert.deepEqual(payload, { folio_name: folio, allowance_request: "CI-APPROVED",
                                expected_amount: 5000, expected_session: "CI-TILL", reason: "تصحيح سعر تجريبي" })
      refunded = true
      message = { journal_entry: "CI-JOURNAL", amount: 5000, replayed: false }
    }
    await route.fulfill({ json: { message } })
  })
  const url = new URL("/billing/" + folio, origin).href
  await page.goto(url)
  const summary = page.getByRole("region", { name: "ملخص الحساب الداخلي" })
  await summary.waitFor()
  await summary.getByText(/خصومات بانتظار الاعتماد/).waitFor()
  assert.match(await summary.innerText(), /40,000|٤٠٬٠٠٠/)
  assert.match(await summary.innerText(), /25,000|٢٥٬٠٠٠/)
  assert.equal(await page.locator('option[value="Security Deposit"]').count(), 0)
  assert.equal(await page.getByText("رد مبلغ زائد", { exact: true }).count(), 0)
  await page.getByRole("button", { name: "معاينة رد رصيد الخصم المعتمد" }).click()
  await page.getByText(/قسيمة الخصم/).waitFor()
  const record = page.getByRole("button", { name: "تسجيل المرتجع", exact: true })
  assert.equal(await record.isEnabled(), false)
  await page.getByLabel("سبب المرتجع").fill("تصحيح سعر تجريبي")
  assert.equal(await record.isEnabled(), false)
  await page.getByRole("checkbox", { name: "أؤكد أن المبلغ سُلّم للنزيل مرة واحدة" }).check()
  assert.equal(await record.isEnabled(), true)
  await record.click()
  await page.getByRole("button", { name: "معاينة رد رصيد الخصم المعتمد" }).waitFor({ state: "hidden" })
  assert.equal(writes, 1)
  assert.equal(previews, 1)
  assert.match(await summary.innerText(), /الرصيد مسدد/)

  systemManager = false
  refunded = false
  await page.goto(url)
  await page.getByText("يتطلب رد رصيد الخصم مراجعة المستخدم المخوّل.").waitFor()
  assert.equal(await page.getByRole("button", { name: "معاينة رد رصيد الخصم المعتمد" }).count(), 0)
  assert.equal(writes, 1)
  console.log("Folio UI shows actual breakdown, hides security, and submits only the confirmed linked refund")
} finally {
  await browser.close()
}
