import { buildSync } from 'esbuild'
import { chromium } from 'playwright'
import { readFileSync, readdirSync } from 'node:fs'
import assert from 'node:assert/strict'
const assets='../kamra/public/frontend/assets/'
const styles=readdirSync(assets).filter(n=>n.endsWith('.css')).map(n=>readFileSync(assets+n,'utf8')).filter(s=>s.includes('.sp-paper')||s.includes('tailwindcss')).join('\n')
const logo=readFileSync('../kamra/public/images/sarawat-statement-logo.png').toString('base64')
const js=buildSync({stdin:{resolveDir:process.cwd(),loader:'tsx',contents:`
import {createRoot} from 'react-dom/client'
import {SarawatReceipt} from './src/screens/banquet/SarawatReceipt'
const doc={header:{receipt_no:'202600001',date:'2026-12-28',amount_in_words:'مائة ألف ريال يمني فقط'},customer:{name:'عميل تجريبي',email:'secret@example.invalid'},event:{function:'EVT-DEMO',venue:'قاعة الأفراح',event_date:'2027-04-15',event_type:'Wedding'},receipt:{kind:'Payment',amount:100000,received_by:'secret@example.invalid',reference:'PRIVATE'},running:{grand_total:150000,received:100000,balance_due:50000,deposit_held:0}}
createRoot(document.querySelector('#root')).render(<SarawatReceipt doc={doc} method="نقداً" slot="مساء" kind="دفعة" money={v=>v.toLocaleString("en-US")+" ريال"}/>)
`},bundle:true,jsx:'automatic',write:false}).outputFiles[0].text
const browser=await chromium.launch({executablePath:process.env.KAMRA_TEST_CHROMIUM})
try {
 const page=await browser.newPage({viewport:{width:760,height:910}})
 await page.route('**/*',r=>r.abort())
 await page.setContent('<style>'+styles+'</style><div id="root"></div>')
 await page.addScriptTag({content:js})
 await page.locator('.sp-brand img').evaluate((img,url)=>{img.src=url;return img.decode()},'data:image/png;base64,'+logo)
 const el=page.locator('.sp-paper')
 assert.doesNotMatch(await el.innerHTML(),/@|PRIVATE/)
 assert.match(await el.innerText(),/EVT-DEMO/)
 for (const value of ["202600001", "100,000", "150,000", "50,000"]) assert((await el.innerText()).includes(value))
 assert.doesNotMatch(await el.innerText(), /[٠-٩]/)
 if(process.env.PREVIEW) await el.screenshot({path:process.env.PREVIEW})
 await page.setViewportSize({width:360,height:780})
 assert(await el.evaluate(n=>n.scrollWidth<=n.clientWidth))
 await page.emulateMedia({media:'print'})
 const pdf=await page.pdf({format:'A4',margin:{top:'12mm',bottom:'12mm',left:'12mm',right:'12mm'}})
 assert.equal(pdf.toString('latin1').match(/\/Type \/Page\b/g)?.length,1)
 console.log('Receipt: privacy, mobile width and one A4 page OK')
} finally {await browser.close()}
