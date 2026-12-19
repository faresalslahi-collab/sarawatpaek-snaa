import { build } from "esbuild"
import assert from "node:assert/strict"
import { runInNewContext } from "node:vm"

const bundle = await build({
  entryPoints: ["src/lib/apps.ts"], bundle: true, format: "cjs", platform:"node", write:false,
  define: {"import.meta.env.PROD":"true","import.meta.env.DEV":"false"},
  plugins:[{name:"no-network",setup(b){
    b.onResolve({filter:/^\.\/api$/},()=>({path:"api",namespace:"stub"}))
    b.onLoad({filter:/.*/,namespace:"stub"},()=>({contents:"export function call(){ throw Error('unexpected request') }"}))
  }}]
})
function registry(hostname) {
  const module={exports:{}}
  runInNewContext(bundle.outputFiles[0].text,{module,window:{location:{hostname}},process:{env:{NODE_ENV:"production"}}})
  return module.exports
}
const official=registry("sarawatpark-official.nvi.frappe.cloud")
const roles=["Front Desk","Cashier"]
const can={Property:["app_front_desk","app_fnb","app_finance"]}
for(const permissions of [null,can]){
  const apps=official.visibleApps(roles,undefined,permissions)
  assert(!apps.some(a=>a.id==="fnb"))
  const desk=official.appForPath("/majlis-tickets",apps,"fnb")
  assert.equal(desk.id,"front-desk")
  const tickets=desk.items.filter(i=>i.to==="/majlis-tickets" && official.itemVisible(i,roles,permissions))
  assert.equal(tickets.length,1)
  assert.equal(tickets[0].label,"تذاكر المجالس")
}
assert(official.visibleApps([...roles,"F&B Manager"]).some(a=>a.id==="fnb"))
const other=registry("example.org").visibleApps(roles)
assert(other.some(a=>a.id==="fnb"))
assert(!other.some(a=>a.items.some(i=>i.to==="/majlis-tickets")))
console.log("Official Front Desk, manager, and other site navigation passed")
