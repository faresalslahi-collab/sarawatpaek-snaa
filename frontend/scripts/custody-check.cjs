const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm'),build=require('esbuild')
const js=build.transformSync(fs.readFileSync('src/components/OwnerCustody.tsx','utf8'),{loader:'tsx',jsx:'automatic',format:'cjs'}).code
let states=[],ix=0,effects=[],calls=[],moduleMock={exports:{}},tree
const hooks={useState(v){let i=ix++;if(!(i in states))states[i]=v;return[states[i],n=>states[i]=typeof n==='function'?n(states[i]):n]},useRef(v){let i=ix++;return states[i]??={current:v}},useEffect(fn,dep){let i=ix++;if(JSON.stringify(dep)!==states[i]){effects.push(fn);states[i]=JSON.stringify(dep)}}}
function jsx(t,p){return {t,p}}
const api={async frappeFetch(path,options){calls.push([path,JSON.parse(options.body)]);if(path.endsWith('receive'))return {message:{voucher:'TEST-ONLY'}};return {message:{rows:['pending','open','received'].map((state,i)=>({state,session:'S'+i,cashier:'ABDO',account:'1112',expected:26000,counted:26000,remaining:26000,variance:0,received:0})),main:'1111'}}}}
vm.runInNewContext(js,{module:moduleMock,require:s=>s==='react'?hooks:s==='react/jsx-runtime'?{jsx,jsxs:jsx}:api})
function render(){ix=0;tree=moduleMock.exports.default({property:'p'});effects.splice(0).forEach(f=>f())}
function nodes(x){if(!x)return [];if(Array.isArray(x))return x.flatMap(nodes);if(!x.p)return [];return [x,...nodes(x.p.children)]}
const buttons=s=>nodes(tree).filter(x=>x.t==='button'&&JSON.stringify(x.p.children).includes(s))
const btn=s=>buttons(s)[0].p
const field=n=>nodes(tree).filter(x=>x.t==='input')[n].p
const confirmation=()=>btn('تأكيد الاستلام')
;(async()=>{
render();assert.equal(calls.length,1);await new Promise(setImmediate);render()
assert.equal(buttons('مراجعة الاستلام').length,1)
btn('مراجعة الاستلام').onClick();render();assert.ok(confirmation().disabled)
field(0).onChange({target:{value:'26000'}});render();assert.ok(confirmation().disabled)
field(1).onChange({target:{checked:true}});field(0).onChange({target:{value:'25000'}});render();assert.ok(confirmation().disabled)
field(0).onChange({target:{value:'٢٦٬٠٠٠'}});render();assert.equal(confirmation().disabled,false)
assert.equal(calls.length,1)
const send=confirmation().onClick;await Promise.all([send(),send()]);assert.equal(calls.length,3);assert.ok(calls[2][0].endsWith('statement'));assert.equal(calls[1][1].amount,'26000');assert.equal(calls[1][1].session,'S0')
console.log('Mock UI: read only, locked states, amount, checkbox, Arabic digits, double click OK')
})()
