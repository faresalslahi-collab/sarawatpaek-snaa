import assert from 'node:assert/strict'
import { chromium } from 'playwright'

// Run against a local Vite server. Every application request is a fixture.
const base = process.env.KAMRA_RETAIL_TEST_URL || 'http://127.0.0.1:5179'
const property = 'Synthetic property'
const activities = [
  ['grocery', 'البقالة'], ['shisha', 'الشيش'], ['laundry', 'المغسلة'],
  ['admission', 'المجالس العامة والتذاكر'],
]
const outlets = [...activities, ['private', 'المجالس الخاصة'], ['hall', 'قاعة الأفراح']]
  .map(([name, outlet_name]) => ({ name, outlet_name, gst_rate: 0, kot_mode: 'No kitchen' }))
outlets.push({ name: 'restaurant', outlet_name: 'مطعم صناعي', kot_mode: 'Kitchen presses Start' })

const browser = await chromium.launch({
  executablePath: process.env.KAMRA_CHROMIUM_PATH || undefined,
  headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'],
})

async function fixture(allowed, lang = 'ar') {
  const page = await browser.newPage({ viewport: { width: 1300, height: 820 } })
  const calls = []
  await page.addInitScript(({ property, lang }) => {
    localStorage.setItem('kamra_property', property)
    localStorage.setItem('kamra-lang', lang)
  }, { property, lang })
  await page.route('**/api/method/**', async route => {
    const request = route.request()
    const method = request.url().split('/api/method/')[1].split('?')[0]
    const args = request.postDataJSON() || {}
    calls.push([method, args])
    const message = {
      'kamra.api.whoami': { user: 'retail-fixture@example.invalid', full_name: 'Cashier Fixture', roles: ['Administrator'] },
      'kamra.api.my_properties': [{ name: property, property_name: property }],
      'kamra.api.property_locale': { currency: 'YER', currency_symbol: ' YER', outlet_payment_modes: ['Cash', 'Bank Transfer'], instant_payment_modes: [], payment_modes: [], enabled_languages: ['en', 'ar'] },
      'kamra.public_api.site_info': { demo_mode: false },
      'kamra.pos.outlets': allowed,
      'kamra.pos.outlet_shift': { required: true, terminal: 'Till ' + args.outlet, session: 'TEST-SESSION', business_date: '2026-12-01' },
      'kamra.pos.pos_menu': { categories: [{ category: 'Synthetic', items: [{ name: args.outlet + '-item', item_name: 'Item ' + args.outlet, category: 'Synthetic', price: 1000, is_veg: 0, ...(args.outlet === 'grocery' ? { item_code: 'GROCERY-TEST', barcodes: ['0012345678905'] } : {}) }] }] },
      'kamra.pos.send_order': { order: 'ORD-SYNTHETIC', kot_no: null, fired_items: [] },
      'kamra.pos.order_detail': { name: 'ORD-SYNTHETIC', status: 'Confirmed', order_type: 'Takeaway', order_total: 1000, items: [{ row: 'line', item_name: 'Synthetic', qty: 1, amount: 1000, kot_status: 'New' }], kot_tickets: [] },
    }[method]
    await route.fulfill({ json: { message: message ?? [] } })
  })
  return { page, calls }
}

try {
  const { page, calls } = await fixture(outlets)
  await page.goto(base + '/pos')
  const counters = page.locator('nav[aria-label]').filter({ has: page.getByRole('button', { name: 'البقالة', exact: true }) })
  await counters.waitFor({ timeout: 18000 })
  assert.deepEqual(await counters.getByRole('button').allTextContents(), activities.map(([, title]) => title))
  assert.doesNotMatch(await page.locator('body').innerText(), /نقطة بيع المطعم|المأكولات والمشروبات|مطعم صناعي|المجالس الخاصة|قاعة الأفراح/)

  for (const [key, title] of activities) {
    await page.goto(`${base}/pos/${key}`)
    await page.getByRole('button', { name: 'Item ' + key, exact: false }).waitFor({ timeout: 7000 })
    assert.match(await page.getByTestId('direct-sale-mode').innerText(), new RegExp(title))
    assert.equal(await counters.count(), 0)
    assert.match(await page.locator('body').innerText(), new RegExp('Till ' + key))
  }
  await page.goto(base + '/kitchen')
  await page.waitForURL('**/pos')
  assert.equal(calls.filter(([name]) => /table_map|fire_kot|kitchen_display/.test(name)).length, 0)

  const limited = await fixture([outlets[0]], 'en')
  await limited.page.goto(base + '/pos/shisha')
  await limited.page.getByText('This sales counter is not available to your account.', { exact: true }).waitFor()
  assert.equal(limited.calls.filter(([name]) => name === 'kamra.pos.pos_menu').length, 0)
  await limited.page.goto(base + '/pos/grocery')
  const scan = limited.page.getByRole('textbox', { name: 'Scan barcode or search by item name' })
  await limited.page.getByRole('button', { name: 'Item grocery', exact: false }).waitFor()
  await scan.fill('9999')
  await scan.press('Enter')
  await limited.page.getByText('No active item matches this barcode.', { exact: true }).waitFor()
  for (let i = 0; i < 2; i++) {
    await scan.fill('0012345678905')
    await scan.press('Enter')
  }
  await limited.page.getByRole('button', { name: 'Payment / charge to room', exact: true }).click()
  await limited.page.getByText("Charge to the guest's room", { exact: false }).waitFor()
  const sale = limited.calls.find(([name]) => name === 'kamra.pos.send_order')?.[1]
  assert.equal(sale?.outlet, 'grocery')
  assert.equal(sale?.order_type, 'Takeaway')
  assert.equal(sale?.table_no, null)
  assert.equal(sale?.items?.[0]?.qty, 2)
  console.log('PASS counter isolation, valid and unknown barcodes, repeated quantity, and existing settlement')
} finally {
  await browser.close()
}
