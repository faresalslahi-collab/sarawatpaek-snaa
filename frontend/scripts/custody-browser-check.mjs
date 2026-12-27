import { chromium } from "playwright"
import assert from "node:assert/strict"
import fs from "node:fs"
const browser = await chromium.launch({executablePath: process.env.KAMRA_TEST_CHROMIUM})
const base="http://127.0.0.1:5959"
const root="../kamra/public/frontend/"
try {
 for (const owner of [true,false]) {
  const page=await browser.newPage({serviceWorkers:"block",viewport:{width:1320,height:830}})
  await page.addInitScript(()=>{localStorage.setItem("kamra_property","fixture");localStorage.setItem("kamra-lang","ar")})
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
    const message={
     "kamra.api.front_desk_snapshot":null,
     "kamra.sarawat_departures.board":{rows:[],owner:false},
     "kamra.sarawat_daily.alerts":{holds:[],differences:0,pending:0},
     "kamra.api.whoami":{user:"test@example.invalid",roles:owner?["Finance","Hotel Admin"]:["Front Desk","Sarawat Reception Limited"],can:{Property:["app_finance","app_front_desk"],"Sarawat Monitor":owner?["open"]:[],"Cashier Session":["view_tills"]}},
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
  await page.goto(base+"/kamra/cashier/custody")
  if(owner){
   await page.getByText("لا توجد عهد نقدية.").waitFor({timeout:60000}).catch(async e=>{console.log(page.url(),calls.slice(-12),(await page.locator("body").innerText()).slice(0,350));throw e})
   const link=page.getByRole("link",{name:"تسليم العهدة"})
   assert.equal(await link.count(),1)
   assert.ok((await link.boundingBox()).x > 660)
   assert.ok(calls.includes("kamra.sarawat_custody.overview"))
  }else{
   await page.waitForURL(url=>url.pathname==="/kamra"||url.pathname==="/kamra/",{timeout:60000})
   assert.equal(await page.getByText("تسليم العهدة").count(),0)
   assert.ok(!calls.includes("kamra.sarawat_custody.overview"))
  }
  assert.ok(!calls.includes("kamra.sarawat_custody.receive"))
  console.log(owner?"owner sidebar OK":"reception direct access denied OK")
  await page.close()
 }
}finally{await browser.close()}
