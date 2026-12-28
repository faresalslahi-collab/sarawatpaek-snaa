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
   'kamra.api.whoami':{user:'manager@example.invalid',roles:['System Manager']},
   'kamra.api.my_properties':[{name:property}],
   'kamra.api.csrf_token':'test',
   'kamra.api.cashier_pin_status':{required:false},
   'kamra.cashier.my_till':{required:false,open:true,who_can_open:[]},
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
   for(const expanded of [false,true,false]){
    if((await more.getAttribute('aria-expanded'))!==String(expanded))await more.click()
    assert.equal(await sheet.count(),1)
    assert.equal(await page.getByText('تفاصيل الحساب الأصلية وإدارة البنود').count(),0)
    assert.equal(await page.getByRole('button',{name:'عرض سند القبض'}).count(),1)
    assert.equal(await sheet.getByRole('checkbox').count(),open&&expanded?2:0)
    if(expanded){
     assert.equal(await sheet.locator('.sv-actions button').count(),open?3:0)
     if(open){
      await sheet.getByRole('checkbox').first().check()
      await sheet.locator('input:not([type=checkbox])').first().waitFor()
     }
     await page.emulateMedia({media:'print'})
     assert.doesNotMatch(await page.locator('body').innerText(),/TESTREF|عرض سند القبض|المزيد/)
     assert.match(await sheet.innerText(),/202600011/)
     await page.emulateMedia({media:'screen'})
    }
   }
   assert.deepEqual(errors,[])
   assert.deepEqual(methods.filter(m=>/void_folio|move_folio|split_folio|post_allowance|record_folio|post_payment|close_folio/.test(m)),[])
   console.log(open?'Open OK':'Closed OK')
  }catch(e){console.error(errors,(await page.locator('body').innerText()).slice(-300));throw e}
  await page.close()
 }
}finally{await browser.close()}
