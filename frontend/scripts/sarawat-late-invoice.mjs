import { chromium } from "playwright"
import assert from "node:assert/strict"
const browser=await chromium.launch({executablePath:process.env.KAMRA_TEST_CHROMIUM})
const origin="https://sarawatpark-official.nvi.frappe.cloud"
const property="فندق ومنتجع السروات بارك"
const row={folio:"TEST",reservation:"STAY",room:"T1",departed:"2026-12-27",days:1,total:12345,receipts:["123"]}
const report={day:"2026-12-28",rows:[row,{...row,folio:"HOLD",departed:"",reason:"لم تثبت المغادرة"}]}
const phrase="أعتمد إغلاق TEST"
let issues=0
const replies={
 "kamra.api.whoami":{user:"owner@example.invalid",roles:["System Manager"],can:{"Sarawat Monitor":["open"]}},
 "kamra.api.my_properties":[{name:property}],
 "kamra.api.csrf_token":"test",
 "kamra.sarawat_monitor.overview":{date:report.day,counts:{open:0},carried:[]},
 "kamra.sarawat_late_invoice.review":report,
 "kamra.sarawat_late_invoice.preview":{row,token:"test",phrase},
 "kamra.sarawat_late_invoice.confirm":{invoice_number:"OFFLINE"}
}
const page=await browser.newPage({serviceWorkers:"block"})
page.setDefaultTimeout(5000)
page.on("pageerror",e=>console.error(e.message))
try{
 await page.route("**/*",async r=>{
  const url=new URL(r.request().url()),p=url.pathname
  if(url.origin!==origin)return r.abort()
  if(p.startsWith("/api/method/")){
   const m=p.split("/").pop()
   if(m.startsWith("kamra.sarawat_") && !(m in replies))return r.fulfill({status:403,json:{}})
   if(m==="kamra.sarawat_late_invoice.confirm")issues++
   return r.fulfill({json:{message:replies[m]??[]}})
  }
  if(p==="/kamra/assistant")return r.fulfill({path:"../kamra/public/frontend/index.html"})
  if(/^\/assets\/kamra\/(frontend\/assets|images)\/[\w.-]+$/.test(p))return r.fulfill({path:"../kamra/public/"+p.slice("/assets/kamra/".length)})
  return r.abort()
 })
 await page.goto(origin+"/kamra/assistant")
 await page.getByText("لم تثبت المغادرة").waitFor()
 const btn=name=>page.getByRole("button",{name,exact:true})
 await btn("معاينة الإغلاق").click()
 const confirm=btn("تأكيد نهائي وإصدار الفاتورة")
 assert(await confirm.isDisabled())
 await page.getByLabel("تأكيد فارس").fill("yes")
 assert(await confirm.isDisabled())
 assert.equal(issues,0)
 await page.getByLabel("تأكيد فارس").fill(phrase)
 await confirm.click()
 await page.getByText(/OFFLINE/).waitFor()
 assert.equal(issues,1)
 console.log("Offline owner preview, blocked departure, confirmation OK")
}catch(err){console.log(page.url(),(await page.locator("body").innerText()).slice(-420));throw err}finally{await browser.close()}
