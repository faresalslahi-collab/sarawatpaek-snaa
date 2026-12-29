// The production bundle runs entirely offline. All requests are intercepted.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
const browser=await chromium.launch({executablePath:process.env.KAMRA_TEST_CHROMIUM})
const origin='https://sarawatpark-official.nvi.frappe.cloud'
const property='فندق ومنتجع السروات بارك'
const base='../kamra/public/'
try {
 for(const open of [false,true]){
  const page=await browser.newPage({serviceWorkers:'block'})
  page.setDefaultTimeout(7500)
  const errors=[],methods=[]
  page.on('pageerror',e=>errors.push(e.message))
  const name='TEST-ONLY'
  const message={
   'kamra.api.whoami':{user:'manager@example.invalid',roles:open?['Front Desk','Sarawat Reception Limited']:['System Manager']},
   'kamra.api.my_properties':[{name:property}],
   'kamra.api.csrf_token':'test',
   'kamra.api.cashier_pin_status':{required:false},
   'kamra.cashier.my_till':{required:true,property,open:false,session:null,previous_dates:['2026-12-27'],business_date:'2026-12-28',who_can_open:[]},
   'kamra.api.linked_records':{folios:[],reservations:[]},
   'kamra.api.allowance_requests':{requests:[],can_decide:false},
   'kamra.api.correct_charged_nights':{nights:[]},
   'kamra.ledger.list_exchange_rates':{rates:[]},
   'kamra.api.folio_invoice':{
     property:{name:property},independent_finance:true,booking_discount_only:true,
     guest:{name:'Test'},document:{date:'2026-12-27'},gst_summary:[],
     stay:{reservation:'RES-TEST',room:'TEST-513',room_type:'Suite',nights:1,pax:1},
     folio:{name,property,folio_type:'Guest',status:open?'Open':'Closed',invoice_number:open?null:'INV-TEST',
       charges:[{name:'c1',charge_type:'Room',posting_date:'2026-12-27',amount:10000,total:10000,auto_posted:1},
                {name:'c2',charge_type:'Laundry',posting_date:'2026-12-27',amount:500,total:500}],
       payments:[{amount:10500,posting_date:'2026-12-27',mode:'Cash',serial_no:'202600011',reference:'TESTREF'}],
       grand_total:10500,charges_total:10500,tax_total:0,payments_total:10500,balance:0}
   }
  }
  const invoice=message['kamra.api.folio_invoice']
  const till=message['kamra.cashier.my_till']
  message['kamra.api.reservation_folios']=[{name,folio_type:'Guest',status:invoice.folio.status}]
  const checkOptions=async()=>{
    for(const label of ['تغيير الشركة','فاتورة لكل ضيف','فاتورة أولية','تقسيم الفاتورة','Split folio','Change company','Bill each guest','Proforma']){
      assert.equal(await page.getByRole('button',{name:label,exact:true}).count(),0,label)
    }
    assert(await page.getByRole('button',{name:'طباعة الفاتورة',exact:true}).isVisible())
    if(open){
      assert(await page.getByRole('button',{name:/^(إغلاق وإنشاء فاتورة|Close & generate invoice)$/}).isVisible())
      assert(await page.getByRole('button',{name:'تحصيل',exact:true}).isVisible())
    }
  }
  if(open){
   invoice.departureEstimate={gross:10500,paid:10000,due:500,credit:0}
   invoice.folio.payments[0].amount=10000
   invoice.folio.payments_total=10000
   invoice.folio.balance=500
  }
  await page.route('**/*',async r=>{
   const url=new URL(r.request().url()),p=url.pathname
   if(url.origin!==origin)return r.abort()
   if(p.startsWith('/api/method/')){
    const m=p.split('/').pop()
    methods.push(m)
    return r.fulfill({json:{message:message[m]??[]}})
   }
   if(p==='/kamra/billing/'+name)return r.fulfill({path:base+'frontend/index.html'})
   if(/^\/assets\/kamra\/(frontend\/assets|images)\/[\w.-]+$/.test(p))return r.fulfill({path:base+p.slice('/assets/kamra/'.length)})
   return r.abort()
  })
  try{
   await page.goto(origin+'/kamra/billing/'+name)
   const sheet=page.locator('.sv-sheet'),more=page.locator('.sv-bar button').last()
   await sheet.waitFor()
   if(open){
    const collect=sheet.getByRole('button',{name:'تحصيل',exact:true})
    const alert=page.getByText(/طابق العهدة وأقفل ورديتك السابقة/)
    await alert.waitFor()
    assert.equal(await alert.count(),1)
    assert(await collect.isDisabled())
    assert.equal(await page.getByText('طلب خصم الإقامة',{exact:true}).isVisible(),false)
    assert.equal(await page.locator('.sv-estimate,.sv-collection').count(),0)
    const refresh=()=>page.evaluate(()=>window.dispatchEvent(new Event('kamra-till-changed')))
    till.previous_dates=[]
    await refresh()
    await page.getByText(/افتح وردية الاستقبال ليوم العمل/).waitFor()
    assert(await collect.isDisabled())
    till.open=true
    till.session='desk-current'
    await refresh()
    await collect.click()
    const record=sheet.getByRole('button',{name:'تسجيل الدفعة',exact:true})
    assert(await record.isEnabled())
    for(const width of [360,1280]){
      await page.setViewportSize({width,height:850})
      assert(await sheet.evaluate(n=>n.scrollWidth<=n.clientWidth))
    }
    await page.emulateMedia({media:'print'})
    assert.doesNotMatch(await page.locator('body').innerText(),/تسجيل الدفعة|إخفاء التحصيل/)
    await page.emulateMedia({media:'screen'})
    // Change the business date after opening the form, before the final preflight.
    till.open=false
    till.session=null
    till.previous_dates=['2026-12-28']
    till.business_date='2026-12-29'
    await record.click()
    await alert.waitFor()
    assert(await collect.isDisabled())
    assert.equal(await record.count(),0)
    message['kamra.cashier.my_till']={}
    await refresh()
    await page.getByText(/تعذّر التحقق من الوردية/).waitFor()
    assert(await collect.isDisabled())
    message['kamra.cashier.my_till']=till
    await refresh()
    await alert.waitFor()
    invoice.departureEstimate.due=750
    await page.reload()
    await sheet.locator('.sv-estimate').waitFor()
    assert.match(await sheet.locator('.sv-estimate').innerText(),/750/)
   }
   for(const expanded of [false,true,false]){
    if((await more.getAttribute('aria-expanded'))!==String(expanded))await more.click()
    assert.equal(await sheet.count(),1)
    assert.equal(await page.getByText('تفاصيل الحساب الأصلية وإدارة البنود').count(),0)
    assert.equal(await page.getByRole('button',{name:'عرض سند القبض'}).count(),1)
    assert.equal(await sheet.getByRole('checkbox').count(),open&&expanded?2:0)
    if(expanded){
     await checkOptions()
     assert.equal(await sheet.locator('.sv-actions button').count(),open?3:0)
     if(open){
      await page.getByText('طلب خصم الإقامة',{exact:true}).waitFor()
      await sheet.getByRole('checkbox').first().check()
      await sheet.locator('input:not([type=checkbox])').first().waitFor()
     }
     await page.emulateMedia({media:'print'})
     assert.doesNotMatch(await page.locator('body').innerText(),/TESTREF|عرض سند القبض|المزيد/)
     assert.match(await sheet.innerText(),/202600011/)
     await page.emulateMedia({media:'screen'})
    }
   }
   if(open){
    const bill=invoice.folio
    Object.assign(invoice.stay,{room:'TEST-512',nights:2,check_in:'2026-12-27',check_out:'2026-12-29'})
    const first={...bill.charges[0],reception_discount_amount:5000}
    Object.assign(bill,{charges:[first],payments:[],payments_total:0,grand_total:10000,charges_total:10000,balance:10000})
    invoice.departureEstimate={gross:20000,paid:0,due:20000,credit:0,
      pending_nights:[{day:'2026-12-28',total:10000,before:15000,discount:5000}]}
    await page.reload()
    await sheet.locator('.sv-night').waitFor()
    assert.match(await sheet.locator('.sv-night').innerText(),/2026-12-28.*لم تُسجّل بعد/s)
    assert.match(await sheet.locator('.sv-metrics').innerText(),/10,000/)
    assert.match(await sheet.locator('.sv-estimate').innerText(),/20,000/)
    assert.equal(await sheet.locator('tbody tr').count(),1)
    for(const width of [360,1280]){
      await page.setViewportSize({width,height:1024})
      assert(await sheet.evaluate(n=>n.scrollWidth<=n.clientWidth))
    }
    message['kamra.api.whoami'].roles=['System Manager']
    await page.reload()
    await sheet.waitFor()
    await more.click()
    await checkOptions()
    await more.click()
    if(process.env.INVOICE_PREVIEW)await sheet.screenshot({path:process.env.INVOICE_PREVIEW})
    await page.emulateMedia({media:'print'})
    assert.doesNotMatch(await sheet.innerText(),/لم تُسجّل بعد|20,000/)
    await page.emulateMedia({media:'screen'})
    for(const [paid,due,credit,expected] of [[7000,13000,0,'13,000'],[20000,0,0,'0'],[23000,0,3000,'3,000']]){
      Object.assign(bill,{payments:[{amount:paid,posting_date:'2026-12-27',mode:'Cash'}],payments_total:paid,balance:10000-paid})
      Object.assign(invoice.departureEstimate,{paid,due,credit})
      await page.reload()
      await sheet.locator('.sv-stay-amount').waitFor()
      assert.equal(await sheet.locator('.sv-stay-amount').innerText(),expected+' ريال')
      assert.match(await sheet.locator('.sv-stay-top').innerText(),credit?/رصيد لصالح النزيل/:/المتبقي على النزيل/)
    }
    Object.assign(bill,{payments:[],payments_total:0})
    Object.assign(invoice.departureEstimate,{paid:0,due:20000,credit:0})
    bill.charges.push({...first,name:'c3',posting_date:'2026-12-28'})
    Object.assign(bill,{grand_total:20000,charges_total:20000,balance:20000})
    invoice.departureEstimate.pending_nights=[]
    await page.reload()
    await sheet.waitFor()
    assert.equal(await sheet.locator('.sv-estimate').count(),0)
    assert.equal(await sheet.locator('.sv-posted').count(),2)
    assert.match(await sheet.locator('.sv-metrics').innerText(),/20,000/)
   }
   assert.deepEqual(errors,[])
   assert.deepEqual(methods.filter(m=>/void_folio|move_folio|split_folio|post_allowance|record_folio|post_payment|add_folio_payment|live_room_transfer|close_folio/.test(m)),[])
   console.log(open?'Open OK':'Closed OK')
  }catch(e){console.error(errors,(await page.locator('body').innerText()).slice(-300));throw e}
  await page.close()
 }
}finally{await browser.close()}
