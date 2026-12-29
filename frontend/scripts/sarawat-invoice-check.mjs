import { buildSync } from 'esbuild'
import { chromium } from 'playwright'
import { readFileSync,readdirSync } from 'node:fs'
import assert from 'node:assert/strict'
const assets='../kamra/public/frontend/assets/'
const styles=readdirSync(assets).filter(n=>n.endsWith('.css')).map(n=>readFileSync(assets+n,'utf8')).filter(s=>s.includes('.sp-paper')||s.includes('.sv-sheet')||s.includes('tailwindcss')).join('\n')
const logo=readFileSync('../kamra/public/images/sarawat-statement-logo.png')
const js=buildSync({stdin:{resolveDir:process.cwd(),loader:'tsx',contents:`
import {createRoot} from 'react-dom/client'
import {FolioSheet} from './src/components/SarawatInvoice'
const root=createRoot(document.querySelector('#root'))
window.show=(n=1)=>{
const payments=[{mode:'Bank Transfer',amount:8000,serial_no:'202600005',payment_kind:'Advance'},{mode:'Cash',amount:2000,serial_no:'202600006'}].map(x=>({...x,posting_date:'2026-12-27',reference:'private@example.org'}))
const data={folio:{charges:[],invoice_number:'INV-فوا-26-00020',status:'Closed',payments,grand_total:10000,payments_total:10000,balance:0},document:{date:'2026-12-28',amount_in_words:'عشرة آلاف ريال يمني فقط'},stay:{reservation:'RES-2026-00036',room:'Test-513',arrival:'2026-12-27 22:47',departure:'2026-12-28 15:12',nights:1,pax:2},guest:{name:'عميل تجريبي',email:'private@example.org'},lines:Array(n).fill({posting_date:'2026-12-27',charge_type:'Room',qty:1,rate:10000,total:10000})}
root.render(<FolioSheet data={data} before={15000} discount={5000} extra={0}/>)}
window.show()
`},loader:{".css":"empty"},banner:{js:'var mockGlob=()=>({});'},define:{'import.meta.env.PROD':'true','import.meta.glob':'mockGlob','import.meta.env.DEV':'false'},bundle:true,jsx:'automatic',write:false}).outputFiles[0].text
const browser=await chromium.launch({executablePath:process.env.KAMRA_TEST_CHROMIUM})
try{
 const page=await browser.newPage({viewport:{width:1050,height:950}})
 page.setDefaultTimeout(5000)
 await page.route('**/*',r=>r.abort())
 await page.route('**/sarawat-statement-logo.png',r=>r.fulfill({contentType:'image/png',body:logo}))
 await page.route('https://sarawatpark-official.nvi.frappe.cloud/mock',r=>r.fulfill({contentType:'text/html',body:'<style>'+styles+'</style><main><div id="root"></div><div>PRIVATE</div></main>'}))
 await page.goto('https://sarawatpark-official.nvi.frappe.cloud/mock')
 await page.addScriptTag({content:js})
 const el=page.locator('.sv-sheet')
 await el.locator('img').evaluate(img=>img.decode())
 assert.doesNotMatch(await el.innerText(),/@|[٠-٩]/)
 for(const x of ['202600005','202600006','15,000','5,000','مسدد بالكامل','10,000'])assert((await el.innerText()).includes(x))
 for(const width of [1050,360]){
  await page.setViewportSize({width,height:920})
  assert(await el.evaluate(n=>n.scrollWidth<=n.clientWidth))
  if(process.env.PREVIEW)await el.screenshot({path:'/tmp/bill'+width+'.png'})
 }
 await page.emulateMedia({media:'print'})
 assert.doesNotMatch(await page.locator('body').innerText(),/PRIVATE|عرض سند/)
 const pdf=await page.pdf({format:'A4',preferCSSPageSize:true,printBackground:true,...(process.env.PREVIEW?{path:'/tmp/bill.pdf'}:{})})
 assert.equal(pdf.toString('latin1').match(/\/Type \/Page\b/g)?.length,1)
 await page.emulateMedia({media:'screen'})
 await el.getByRole('button').first().click()
 await page.emulateMedia({media:'print'})
 const text=await page.locator('body').innerText()
 assert.match(text,/202600005/)
 assert.doesNotMatch(text,/202600006|PRIVATE|@/)
 await page.emulateMedia({media:'screen'})
 await page.getByRole('button',{name:'إغلاق'}).click()
 await page.evaluate(()=>window.show(75))
 await el.locator('tbody tr').nth(74).waitFor()
 await page.emulateMedia({media:'print'})
 const many=await page.pdf({format:'A4',preferCSSPageSize:true})
 assert(many.toString('latin1').match(/\/Type \/Page\b/g)?.length>1)
 console.log('Multi-page, mobile, privacy, A4, isolated payment slip OK')
}finally{await browser.close()}
