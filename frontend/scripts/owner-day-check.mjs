import {build} from "esbuild"
import {chromium} from "playwright"
import assert from "node:assert/strict"
import fs from "node:fs"
const assets="../kamra/public/frontend/assets/"
const css=fs.readFileSync(assets+fs.readdirSync(assets).find(f=>/^index-.*css$/.test(f)),"utf8")
const mock=`
export default function Empty(){return null}
export async function call(path){
 if(path.endsWith(".overview"))return {date:"2026-12-29",counts:{open:1},carried:[]}
 if(path.endsWith(".alerts"))return {holds:[],differences:1,pending:2,custody:1}
 if(path.endsWith(".snapshot"))return {day:"2026-12-29",ledger:{expense:0,income:18000,net:18000},departed:[{unit:"103",balance:3000,name:"A"}],desk:{stats:{AYMEN:"ورديات 1، تحصيل مسجل 0، عهد مستلمة 0"},issues:["AYMEN · فرق عدّ -1 ريال"],follow:["ABDO · انتظار التسليم"],done:["ABDO · TEST-JV"]},log:[{business_date:"2026-12-28",started_at:"2026-12-29 11:00:00",status:"Held"}]}
 if(path.endsWith(".daily"))return {day:"2026-12-29",dates:["2026-12-29"],holds:[],activity:{receipts:{total:{total:12000}},revenue:18000},totals:{due:6000},rows:[{unit:"101",stay:"demo",due:6000}],openShifts:[{session:"S",cashier:"موظف تجريبي"}],books:{groups:{}},majlisPreview:{rows:[{unit:"102",end:"2026-12-28",timing:"overdue",stay:"M"}]},postAudit:[{day:"2026-12-28",issues:["103 · مراجعة تسوية مقدم"],pending:["104","105"]}]}
 throw Error(path)
}
export async function frappeFetch(path,options){
 if(path.includes("owner_command") || path.includes("advisor") || path.includes("run_night_audit")){
   window.calls.push([path,JSON.parse(options.body).day])
   if(path.endsWith(".preview"))return {message:{day:"2026-12-29",tomorrow:"2026-12-30",occupied:1,reasons:["اختبار"],alerts:[]}}
 }
 if(path.endsWith(".board"))return {message:{handoverShift:"yesterday",untilNoon:1,rows:[{state:"مستحق"}]}}
 throw Error(path)
}`
const strip=fs.readFileSync("src/AppShell.tsx","utf8").split('aria-label="تنبيهات الوردية"')[1].split('className="')[1].split('"')[0]
const code=await build({bundle:true,jsx:"automatic",write:false,stdin:{resolveDir:process.cwd(),loader:"tsx",contents:`
import {createRoot} from "react-dom/client"
import {MemoryRouter} from "react-router-dom"
import Owner from "./src/screens/SarawatMonitor"
import Alerts from "./src/components/OwnerAuditAlert"
import Watch from "./src/components/DepartureWatch"
const root=createRoot(document.getElementById("root"))
window.start=closing=>root.render(<MemoryRouter key={closing||"home"} initialEntries={["/assistant"]}>
{closing?<Watch closing={closing} property="example"/>:<><nav className="${strip} my-3"><Alerts property="example"/><Watch property="example"/></nav><Owner property="example"/></>}
</MemoryRouter>)
window.start()
`},plugins:[{name:"offline",setup(b){
 b.onResolve({filter:/\/(api|OwnerTransferAlerts|OwnerShiftInbox|ManagerDesk|LateInvoices|PeriodActions)$/},a=>({path:a.path,namespace:"mock"}))
 b.onLoad({filter:/.*/,namespace:"mock"},()=>({contents:mock}))
}}]})
const browser=await chromium.launch({executablePath:process.env.KAMRA_TEST_CHROMIUM})
try{
 const p=await browser.newPage({viewport:{width:1024,height:850}})
 p.setDefaultTimeout(4000)
 p.on("pageerror",e=>console.log(e.message))
 await p.route("**/*",r=>r.abort())
 await p.setContent('<html dir="rtl" lang="ar"><style>'+css+'</style><body class="bg-stone-50 p-4"><div>السروات بارك · نموذج ببيانات تجريبية</div><div id="root"></div></body></html>')
 await p.addScriptTag({content:code.outputFiles[0].text})
 await p.getByText("على من المتبقي؟").waitFor()
 await p.getByText(/فرق عدّ -1/).waitFor()
 assert.equal(await p.getByText(/مراجعة تسوية مقدم/).count(),1)
 assert.equal(await p.getByText(/TEST-JV/).isVisible(),false)
 assert.equal(await p.getByText("المصروف · 0").isVisible(),false)
 await p.getByText(/تمت المعالجة/).click()
 assert(await p.getByText(/TEST-JV/).isVisible())
 await p.getByText(/تمت المعالجة/).click()
 assert(await p.getByText(/آخر محاولة.*تعليق/).isVisible())
 assert.equal(await p.locator("table").count(),0)
 if(process.env.OWNER_SAMPLE)await p.screenshot({path:process.env.OWNER_SAMPLE,fullPage:true})
 await p.setViewportSize({width:375,height:800})
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await p.getByText("مقدمات قائمة (2)").click()
 await p.getByText("104",{exact:true}).waitFor()
 await p.getByText("اسأل ونفّذ").click()
 await p.evaluate(()=>window.calls=[])
 const field=p.getByLabel("سؤال المدير المالي")
 await field.fill("لم يُنفّذ أي إقفال. للمعاينة اكتب أقفل يوم 29-12-2026")
 await p.getByText("اسأل داخل كامرا").click()
 await p.getByText(/هذه رسالة إرشادية/).waitFor()
 assert.equal(await field.inputValue(),"")
 await field.fill("أقفل يوم 28-12-2026")
 await p.getByText("اسأل داخل كامرا").click()
 await p.getByText(/تعذرت مطابقة الطلب/).waitFor()
 assert.deepEqual(await p.evaluate(()=>window.calls),[])
 await p.getByRole("button",{name:"معاينة إقفال اليوم"}).click()
 await p.getByText("مانع الإقفال · اختبار").waitFor()
 await p.getByText("إلغاء المعاينة").click()
 assert.equal(await field.inputValue(),"")
 assert.deepEqual(await p.evaluate(()=>window.calls),[["/api/method/kamra.sarawat_owner_command.preview","2026-12-29"]])
 await field.fill("افتح الورديات")
 await p.getByText("اسأل داخل كامرا").click()
 await p.getByText(/الورديات المفتوحة اليوم/).waitFor()
 await p.evaluate(()=>window.start("yesterday"))
 const warning=p.getByText(/راجع المغادرات قبل التسليم/)
 await warning.waitFor()
 await warning.waitFor({state:"hidden"})
 await p.evaluate(()=>window.start("today"))
 await p.waitForTimeout(150)
 assert.equal(await warning.count(),0)
 console.log("PASS: overview, mobile, advances, command, reminder expiry")
}finally{await browser.close()}
