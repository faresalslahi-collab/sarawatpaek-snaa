import { chromium } from "playwright"
import assert from "node:assert/strict"
import fs from "node:fs"
const browser = await chromium.launch({executablePath: process.env.KAMRA_TEST_CHROMIUM})
const base="http://127.0.0.1:5959"
const root=process.env.KAMRA_TEST_BUILD || "../kamra/public/frontend/"
try {
 for (const actor of ["ABDO","AYMEN"]) for (const owner of [true,false]) {
  let sent=false
  const page=await browser.newPage({serviceWorkers:"block",viewport:{width:1320,height:830}})
  await page.addInitScript(()=>{localStorage.setItem("kamra_property","fixture");localStorage.setItem("kamra-lang","ar")})
  await page.addInitScript(()=>{window.print=()=>{window.didPrint=true}})
  const calls=[]
  page.on("pageerror",e=>console.error(e.message.slice(0,110)))
  page.on("console",msg=>{if(msg.type()==="error") console.log(msg.text().slice(0,130))})
  await page.route("**/*",async route=>{
   const url=new URL(route.request().url())
   if(url.origin!==base) return route.abort()
   const path=url.pathname
   if(path.startsWith("/assets/kamra/frontend/")){
    const file=path.slice("/assets/kamra/frontend/".length)
    if(file.endsWith(".js"))return route.fulfill({contentType:"text/javascript",body:fs.readFileSync(root+file,"utf8").replaceAll("sarawatpark-official.nvi.frappe.cloud","127.0.0.1")})
    return route.fulfill({path:root+file})
   }
   if(path.startsWith("/api/method/")){
    const name=path.split("/").pop()
    calls.push(name)
    const row={session:"s1",shift_no:2,opened:"2026-12-27 09:11:12",cashier:actor,day:"2026-12-27",closed:"13:00",expected:100,counted:100,received:0,variance:0,state:"pending",remaining:100,requested:sent?"13:02":undefined}
    row.collection={cash:100,JIB:0,KURAIMI:0,ONE_CASH:0,total:100,due:100,pending:0,approved:0}
    const active={...row,collection:{...row.collection,JIB:402,total:502,pending:400,approved:401},session:"open",shift_no:3,state:"open",closed:"",transfers:
      ["pending","approved","posted","rejected"].map((phase,i)=>({phase,id:"w"+i,source:"stay",room:"101",
        reference:"sample-"+i,provider:"JIB",amount:400+i,currency:"YER"}))}
    if(name==="kamra.sarawat_custody.request_handover")sent=true
    const message={
     "kamra.sarawat_custody.mine":{rows:[active,row],employee:true},
     "kamra.sarawat_custody.request_handover":{requested:true},
     "kamra.sarawat_custody.statement":{...row,name:"s1",activity:[{action:"check_in",unit:"101",stay:"stay"}],totals:{Cash:100},stays:[],receipts:[],reviews:[],exceptions:[],custody:{...row,collection:{...row.collection,pending:713}},daily:[{...active,cashier:"SECOND"},row]},
     "kamra.api.front_desk_snapshot":null,
     "kamra.sarawat_departures.board":{rows:[],owner:false},
     "kamra.sarawat_daily.alerts":{holds:[],differences:0,pending:0},
     "kamra.api.whoami":{user:"test@example.invalid",roles:owner?["Finance","Hotel Admin"]:["Front Desk","Sarawat Reception Limited"],can:{Property:["app_finance","app_front_desk"],"Sarawat Monitor":owner?["open"]:[],"Cashier Session":["view_tills"]}},
     "kamra.api.my_properties":[{name:"fixture",property_name:"fixture"}],
     "kamra.api.property_locale":{currency:"YER",enabled_languages:["ar","en"],instant_payment_modes:[],payment_modes:[],outlet_payment_modes:[]},
     "kamra.api.cashier_pin_status":{required:false,has_pin:false},
     "kamra.public_api.site_info":{demo_mode:false},
     "kamra.sarawat_custody.overview":{rows:[{...active,cashier:"SECOND"},row],main:"test",pin:true}
    }[name]??(name==="kamra.api.front_desk_snapshot"?null:[])
    return route.fulfill({json:{message}})
   }
   if(route.request().isNavigationRequest()) return route.fulfill({path:root+"index.html"})
   return route.abort()
  })
  await page.goto(base+"/kamra/cashier/custody")
  const card=page.locator("article").filter({hasText:"sample-0"})
  await card.waitFor({timeout:30000})
  assert.equal(await page.locator("article details[open]").count(),0)
  assert.equal(await page.locator("article").first().locator("summary").innerText().then(t=>t.includes(actor)),true)
  assert.equal(await page.locator("tfoot").first().isVisible(),false)
  await page.setViewportSize({width:375,height:740})
  const pending=page.locator("article").first().locator("summary")
  assert.ok(await pending.evaluate(el=>el.scrollWidth<=el.clientWidth))
  const label=await pending.innerText()
  for (const token of ["وردية 2","09:11","13:00"]) assert.ok(label.includes(token),label)
  assert.ok(!label.includes("s1"))
  assert.ok((await card.locator("summary").innerText()).includes("حتى الآن"))
  await pending.click()
  assert.ok(await page.getByText("s1",{exact:true}).isVisible())
  await page.setViewportSize({width:1320,height:830})
  await card.locator("summary").click()
  await page.getByText("ملخص التحصيل حسب اليوم والحوالات").click()
  const content=await card.innerText()
  for(const label of ["بانتظار اعتماد فارس","معتمدة بانتظار الترحيل","مرحّلة","مرفوضة","101","جيب","403"])assert.ok(content.includes(label),label)
  assert.equal(await card.locator("button").count(),0)
  assert.ok(!(await card.locator("dl").innerText()).includes("403"))
  const totals=await page.locator("tfoot").first().innerText()
  for(const amount of ["602","200","400","401"])assert.ok(totals.includes(amount),totals)
  assert.equal(totals.includes("الإجمالي العام"),owner)
  if(owner){
   await page.getByText("العهدة النقدية",{exact:true}).first().waitFor({timeout:60000}).catch(async e=>{console.log(page.url(),calls.slice(-12),(await page.locator("body").innerText()).slice(0,350));throw e})
   const link=page.getByRole("link",{name:"تسليم العهدة"})
   assert.equal(await link.count(),1)
   assert.ok((await link.boundingBox()).x > 660)
   assert.ok(calls.includes("kamra.sarawat_custody.overview"))
   await page.getByText("طباعة ملخص اليوم").click()
   await page.waitForFunction(()=>window.didPrint)
   await page.emulateMedia({media:"print"})
   const print=await page.locator("#shift-print").innerText()
   assert.ok(print.includes("SECOND")&&print.includes("602")&&print.includes("الإجمالي العام"))
   await page.emulateMedia({media:"screen"})
   await page.evaluate(()=>{window.didPrint=false})
  }else{
   assert.equal(await page.getByText("طباعة ملخص اليوم").count(),0)
   await page.getByText("إرسال طلب التسليم إلى فارس").waitFor({timeout:60000})
   const link=page.getByRole("link",{name:"تسليم العهدة"})
   assert.equal(await link.count(),1)
   assert.ok((await link.boundingBox()).x>660)
   await page.getByText("إرسال طلب التسليم إلى فارس").click()
   await page.getByText("بانتظار تأكيد فارس").waitFor()
   if (!await page.getByText("طباعة تقرير الوردية").isVisible()) await pending.click()
   assert.equal(await page.getByText("مراجعة الاستلام").count(),0)
   assert.equal(await page.getByText("إرسال طلب التسليم إلى فارس").count(),0)
   assert.equal(calls.filter(x=>x.endsWith("request_handover")).length,1)
   assert.ok(!calls.includes("kamra.sarawat_custody.overview"))
  }
  await page.getByText("طباعة تقرير الوردية").click()
  await page.waitForFunction(()=>window.didPrint)
  await page.emulateMedia({media:"print"})
  const individual=await page.locator("#shift-print").innerText()
  for(const label of ["602","SECOND","إجمالي وردياتي","الإجمالي العام","sample-0"])
   assert.ok(!individual.includes(label),individual)
  for(const label of [actor,"وصول","لم يُؤكد استلام النقد","النقد المطلوب تسليمه","100","حوالات معلّقة خارج الإجمالي","713"])
   assert.ok(individual.includes(label),individual)
  await page.evaluate(()=>window.dispatchEvent(new Event("afterprint")))
  await page.locator("#shift-print").waitFor({state:"detached"})
  assert.ok(!calls.includes("kamra.sarawat_custody.receive"))
  console.log(owner?"owner sidebar OK":actor+" scoped request and print OK")
  await page.close()
 }
}finally{await browser.close()}
