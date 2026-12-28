import { chromium } from "playwright"
import assert from "node:assert/strict"
import fs from "node:fs"
const browser = await chromium.launch({executablePath: process.env.KAMRA_TEST_CHROMIUM})
const base="http://127.0.0.1:5959"
const root="../kamra/public/frontend/"
try {
 for (const actor of ["owner","ABDO","AYMEN"]) {
  const owner=actor==="owner";let sent=false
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
    const row={session:"s1",cashier:actor,day:"2026-12-27",closed:"13:00",expected:100,counted:100,received:0,variance:0,state:"pending",remaining:100,requested:sent?"13:02":undefined}
    if(name==="kamra.sarawat_custody.request_handover")sent=true
    if(name==='kamra.sarawat_daily.daily')return route.fulfill({status:403,json:{}})
    if(name==="kamra.api.run_night_audit"){
      const body=route.request().postDataJSON()
      assert.equal(body.owner_token,"mock-token")
      assert.equal(body.approve_day,"اعتمد 27/12/2026 مع ترحيل 65itivnest mocksecond")
      return route.fulfill({json:{message:{audit:"fixture-audit",business_date:"2026-12-27",next_business_date:"2026-12-28",amount_posted:0}}})
    }
    const message={
     "kamra.sarawat_owner_command.preview":{day:"2026-12-27",tomorrow:"2026-12-28",token:"mock-token",alerts:[],reasons:[],occupied:1,phrase:"اعتمد 27/12/2026 مع ترحيل 65itivnest mocksecond",carry:[{opening:0,date:"2026-12-27",session:"65itivnest",cashier:"ABDO",cash:2000,expected:2000,transactions:1},{date:"2026-12-27",opening:0,session:"mocksecond",cashier:"AYMEN",cash:0,expected:0,transactions:0}]},
     "kamra.sarawat_advisor.inquiry":"تقرير تجريبي للمالك",
     "kamra.sarawat_monitor.overview":{date:"2026-12-27",carried:[{session:"priorA",cashier:"ABDO",day:"2026-12-26",expected:2000},{session:"priorB",cashier:"AYMEN",day:"2026-12-26",expected:0}],counts:{open:0,variance:0,pending:0,approved:0,tickets:0}},
     "kamra.sarawat_manager.panel":{start:"2026-12-01",end:"2026-12-27",warnings:["لا يوجد جهاز بصمة مسجل"],monitor:{alerts:[],stamp:"2026-12-27T12:00:00+03:00"},devices:{online:0,total:0},hr:{active:1,linked:0,duplicates:0,unassigned:1,leave:0,advances:0,expiry:[],pay:{},attendance:0,rows:[{label:"Sample person",stats:null}]}},
     "kamra.sarawat_custody.mine":{rows:[row],employee:true},
     "kamra.sarawat_custody.request_handover":{requested:true},
     "kamra.sarawat_custody.statement":{...row,name:"s1",activity:[{action:"check_in",unit:"101",stay:"stay"}],totals:{Cash:100},stays:[],receipts:[],reviews:[],exceptions:[],custody:row},
     "kamra.api.front_desk_snapshot":null,
     "kamra.sarawat_departures.board":{rows:[],owner:false},
     "kamra.sarawat_daily.alerts":{holds:[],differences:0,pending:0},
     "kamra.api.whoami":{user:"test@example.invalid",roles:owner?["Finance","Hotel Admin"]:["Front Desk","Sarawat Reception Limited"],can:{Property:["app_finance","app_front_desk"],"Sarawat Monitor":owner?["open"]:[],"Cashier Session":["view_tills"]}},
     "kamra.cashier.my_till":{property:"fixture",business_date:"2026-12-28",previous_dates:owner?[]:["2026-12-27"]},
     "kamra.api.my_properties":[{name:"fixture",property_name:"fixture"}],
     "kamra.api.property_locale":{currency:"YER",enabled_languages:["ar","en"],instant_payment_modes:[],payment_modes:[],outlet_payment_modes:[]},
     "kamra.api.cashier_pin_status":{required:false,has_pin:false},
     "kamra.public_api.site_info":{demo_mode:false},
     "kamra.sarawat_custody.overview":{rows:[],main:"test",pin:true}
    }[name]??(name==="kamra.api.front_desk_snapshot"?null:[])
    return route.fulfill({json:{message}})
   }
   if(route.request().isNavigationRequest()) return route.fulfill({path:root+"index.html"})
   return route.abort()
  })

  await page.goto(base+"/kamra/assistant")
  if(owner){
    await page.getByText("Sample person").waitFor({timeout:15000})
    assert(await page.getByText("لا يوجد جهاز بصمة مسجل").isVisible())
    await page.setViewportSize({width:390,height:844})
    const prior=page.getByRole("region",{name:"الورديات المرحلة"})
    assert(await page.getByRole("heading",{name:/الورديات المفتوحة اليوم 0/}).isVisible())
    assert.equal(await prior.getByRole("listitem").count(),2)
    assert(await prior.getByText("2,000 ريال",{exact:true}).isVisible())
    assert(await prior.getByText("0 ريال",{exact:true}).isVisible())
    assert.equal(await prior.getByRole("button").count(),0)
    assert(await prior.evaluate(el=>el.scrollWidth<=el.clientWidth))
    for(const name of ["أولويات اليوم","فسّر فرق التحصيل والإيراد","ملخص اليوم"]){
      await page.getByRole("button",{name,exact:true}).click()
      await page.getByText("تقرير تجريبي للمالك").waitFor({timeout:6000})
    }
    await page.getByText("تقرير تجريبي للمالك").waitFor({timeout:6000})
    await page.getByLabel("سؤال المدير المالي").fill("متبقي غرفة ١٢٣")
    await page.getByRole("button",{name:"اسأل داخل كامرا"}).click()
    await page.getByText("تقرير تجريبي للمالك").waitFor({timeout:6000})
    assert.equal(calls.filter(x=>x==="kamra.sarawat_advisor.inquiry").length,4)
    assert(!calls.includes("kamra.sarawat_monitor.question"))
    await page.getByLabel("سؤال المدير المالي").fill("أقفل يوم ٢٧")
    await page.getByRole("button",{name:"اسأل داخل كامرا"}).click()
    const ok=page.getByRole("button",{name:/تأكيد نهائي/})
    await ok.waitFor({timeout:4000})
    assert(await ok.isDisabled())
    assert(!calls.includes("kamra.api.run_night_audit"))
    await page.getByLabel(/للتأكيد خلال/).fill("اعتمد 27/12/2026 مع ترحيل 65itivnest")
    assert(await ok.isDisabled())
    await page.getByLabel(/للتأكيد خلال/).fill("اعتمد 27/12/2026 مع ترحيل 65itivnest mocksecond")
    await ok.click()
    await page.getByText(/fixture-audit/).waitFor({timeout:4000})
    assert.equal(calls.filter(x=>x==="kamra.api.run_night_audit").length,1)
    await page.getByLabel("فترة الحضور").selectOption("1")
    await page.getByText("Sample person").waitFor({timeout:5000})
  }else{
    await page.waitForURL(base+"/kamra/",{timeout:7000}).catch(()=>{})
    await page.getByText(/التحصيل ممنوع على وردياتك السابقة/).waitFor({timeout:5000})
    assert.equal(await page.getByRole("link",{name:"مراجعة ورديتي"}).getAttribute("href"),"/kamra/cashier")
    assert(!calls.includes("kamra.sarawat_manager.panel"))
    assert(!(await page.getByRole("region",{name:"الورديات المرحلة"}).count()))
    assert(!(await page.getByLabel("سؤال المدير المالي").count()))
    assert(!(await page.getByText("Sample person").count()))
  }
  console.log(actor,"manager visibility OK")
  await page.close()
 }
}finally{await browser.close()}
