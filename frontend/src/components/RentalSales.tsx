import {createPortal} from "react-dom"
import {buildRentalBook,type Grid,type Value} from "./RentalWorkbook"
import "./RentalSales.css"
import {useEffect,useState} from "react"
import {Link} from "react-router-dom"
import {frappeFetch} from "../lib/api"

type Sector="rooms"|"majlis"|"hall"
type Row={allocation?:{prior:number;sameDay:number;advances:number;review:number}|null;offer:number|null;campaign:boolean;exception:number;unclassified:number;receipts:{id:string;mode:string;amount:number}[];unit:string;reference:string;stay:string;sector:Sector;official:number|null;reception:number;extra:number;net:number|null;cash:number;transfer:number;other:number;paid:number;due:number|null;creator:string;clerk:string;warning:string;posted:boolean;priced:boolean;bills:string[];vouchers:{id:string;by:string}[]}
type Report={capacity:number;previous:Partial<Record<Sector,number>>|null;corrections:{journal:string;amount:number;original:string}[];day:string;closed:boolean;occupied:number;vacant:number|null;rows:Row[];adjustments:number;hallRevenue:number;hall:{booking:string;paid:number;mode:string;invoice:string}[];periods:{start:string;end:string;source:string;values:Record<Sector,{paid:number|null;earned:number|null}>}[]}
type Outlet={title:string;net:number;count:number;employees:{employee:string;cash:number;transfers:number;room:number;credit:number;advance:number;other:number;refunds:number;net:number}[]}
const names=["الغرف","المجالس","القاعة","البقالة","الشيش","كل الأنشطة"]
const amount=(x:number)=>Number(x).toLocaleString("en-US")
const sum=(xs:(number|null)[])=>xs.reduce<number>((a,x)=>a+Number(x||0),0)
const button="rounded-lg border px-3 py-2 hover:bg-emerald-50"
const logo="/assets/kamra/images/sarawat-statement-logo.png"
const show=(v:Value)=>v==null?"—":typeof v==="number"?amount(v):v
const discount=(r:Row)=>r.offer==null?null:sum([r.reception,r.extra,r.offer])
const payMode=(mode:string)=>({Cash:"نقد",JIB:"جيب",KURAIMI:"الكريمي",ONE_CASH:"ون كاش"}[mode]||mode)
function Table({grid:g}:{grid:Grid}){
  if(!g.rows.length)return <p className="note">لا توجد بنود لهذا اليوم.</p>
  return <div className="scroll"><table className={g.headers.length>6?"wide":""}><thead><tr>{g.headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{g.rows.map((row,i)=><tr key={i}>{row.map((v,j)=><td key={j}>{j===0&&g.link?.[i]?<Link to={g.link[i]}>{show(v)}</Link>:v!=null&&g.percent?.includes(j)?(Number(v)*100).toFixed(1)+"%":show(v)}</td>)}</tr>)}</tbody>
    {!!g.sum?.length&&<tfoot><tr>{g.headers.map((h,j)=><th key={h}>{j===0?"الإجمالي":g.sum?.includes(j)?g.rows.some(r=>r[j]==null)?"غير مكتمل":amount(sum(g.rows.map(r=>Number(r[j])))):""}</th>)}</tr></tfoot>}
  </table></div>
}
const bill=(r:Row)=>r.bills.length?"/billing/"+r.bills[0]:""
function shortGrid(rows:Row[],name:string):Grid{
  const sold=rows.filter(r=>r.priced)
  return {name,headers:["الوحدة","السعر الرسمي","الخصم","سعر التأجير"],sum:[2,3],link:sold.map(bill),
    rows:sold.map(r=>[r.unit,r.official,discount(r),r.net]),
    note:"سعر التأجير بعد الخصم. الشرطة تعني أن الرقم غير متاح."}
}

function roomMoney(rows:Row[],paid:number):Grid{
  const rooms=rows.filter(r=>r.sector==="rooms")
  const review=rooms.some(r=>!r.allocation||Number(r.allocation.review)>0)
  const exact=Math.round(sum(rooms.map(r=>r.paid))*100)===Math.round(paid*100)
  const sums=[1,2,3,4]
  if(review)sums.push(5)
  return {name:"توزيع تحصيل الغرف",headers:["الغرفة","إيجار اليوم","عن اليوم","عن أيام سابقة","مقدمات",...(review?["للمراجعة"]:[]),"المتبقي الآن"],
    rows:rooms.map(r=>[r.unit||r.stay,r.priced?r.net:0,r.allocation?.sameDay??null,
      r.allocation?.prior??null,r.allocation?.advances??null,...(review?[r.allocation?.review??r.paid]:[]),r.due]),
    sum:[...sums,review?6:5],link:rooms.map(bill),
    note:(!exact?"تحصيل الغرف لا يطابق مجموع الصفوف. راجع السندات. ":"")+
      (review?"لم يثبت توزيع بعض السندات. ":"")+
      "المقدمات حسب سند القبض. المتبقي هو رصيد الإقامة وقت فتح التقرير. الشرطة تعني أن القيمة غير متاحة."}
}

function MoneyTable({grid}:{grid:Grid}){
  return <><h3>كيف توزّع تحصيل الغرف؟</h3><Table grid={grid}/>
    <p className={grid.note?.startsWith("المقدمات")?"note":"flag"}>{grid.note}</p></>
}

function highlights(rows:Row[],paid:number,majlis=false):Grid{
  const sold=rows.filter(r=>r.priced)
  const units=new Set(sold.map(r=>r.unit||r.stay)).size
  const net=sold.some(r=>r.net==null)?null:sum(sold.map(r=>r.net))
  const label=majlis?"المجالس":"الغرف"
  return {name:"ملخص "+label,headers:[label+" المؤجرة","إيجار اليوم","تحصيل "+label],
    rows:[[units,net,paid]]}
}

function Cards({grid}:{grid:Grid}){
  return <div className="cards summary-cards">{grid.headers.map((h,i)=>
    <div key={h}>{h}<strong>{show(grid.rows[0][i])}</strong></div>)}</div>
}

function owner(rows:Row[],name:string):Grid{
  const sold=rows.filter(r=>r.priced)
  return {name,headers:["الوحدة","الرسمي","التأجير","الخصم المسجل","نسبته","منشئ الحجز"],link:sold.map(bill),sum:[1,2,3],percent:[4],
    note:"لا تشمل المبيعات أي قبض بلا إيجار جديد. الإجمالي الرسمي غير مكتمل عند غياب تعرفة ليلة.",
    rows:sold.map(r=>[r.unit,r.official,r.net,discount(r),r.official&&discount(r)!=null?Number(discount(r))/r.official:null,r.creator])}
}
function employees(rows:Row[]):Grid{
  const people=Array.from(new Set(rows.filter(r=>r.priced).map(r=>r.creator)))
  return {name:"أداء الحجوزات",headers:["منشئ الحجز","بنود التأجير","المبيعات","متوسط السعر","الخصم المسجل","نسبة الخصم"],percent:[5],
    note:"بحسب منشئ الحجز. قد يعتمد شخص آخر الخصم. النسبة للتعرفة المكتملة فقط.",
    rows:people.map(person=>{
      const group=rows.filter(r=>r.priced&&r.creator===person)
      const sales=group.some(r=>r.net==null)?null:sum(group.map(r=>r.net))
      const cuts=group.some(r=>r.offer==null)?null:sum(group.map(discount))
      const base=group.some(r=>r.official==null)?null:sum(group.map(r=>r.official))
      return [person,group.length,sales,sales==null?null:Math.round(sales/group.length),cuts,base&&cuts!=null?cuts/base:null]
    })}
}
function outlet(o:Outlet):Grid{
  return {name:o.title,headers:["الموظف","نقد","حوالات","على الغرفة","آجل","رصيد دائن","أخرى","مرتجع","الصافي"],sum:[1,2,3,4,5,6,7,8],
    rows:o.employees.map(e=>[e.employee,e.cash,e.transfers,e.room,e.credit,e.advance,e.other,e.refunds,e.net])}
}

export default function RentalSales({property,current,initial,mini=false}:{property:string;current:string;initial:string;mini?:boolean}){
  const [more,toggle]=useState(false)
  const [mode,choose]=useState(0)
  const [day,select]=useState(initial),[idx,tab]=useState(0),[span,compare]=useState(1)
  const [data,set]=useState<Report>(),[error,fail]=useState(false),[revision,reload]=useState(0)
  const [shops,retail]=useState<Outlet[]>(),[exportError,warn]=useState(false)
  useEffect(()=>{
    let active=true
    set(undefined);fail(false);retail(undefined)
    frappeFetch<{message:Report}>("/api/method/kamra.sarawat_rentals.report",{method:"POST",cache:"no-store",body:JSON.stringify({property,day,span})})
      .then(({message})=>{if(active)set(message)}).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[day,span,current,property,revision])
  useEffect(()=>{
    if(!data||mini)return
    let active=true
    frappeFetch<{message:{outlets:Outlet[]}}>("/api/method/kamra.sarawat_retail_report.sales?day="+data.day,{method:"GET",cache:"no-store"})
      .then(r=>{if(active)retail(r.message.outlets)}).catch(()=>{if(active)retail([])})
    return ()=>{active=false}
  },[mini,data])
  if(error)return <p role="alert">تعذرت قراءة مبيعات اليوم. <button className={button} onClick={()=>reload(revision+1)}>إعادة الفحص</button></p>
  if(!data)return <p>جارٍ فحص فواتير التأجير…</p>
  const sector:Sector=idx===1?"majlis":idx===2?"hall":"rooms"
  const rows=data.rows.filter(r=>r.sector===sector)
  const priced=rows.filter(r=>r.priced)
  const count=new Set(priced.map(r=>r.unit||r.stay)).size
  const sales=priced.some(r=>r.net==null)?null:sum(priced.map(r=>r.net))
  const avg=sales!=null&&priced.length?Math.round(sales/priced.length):null
  const previous=data.previous?.[sector]
  const cuts=priced.some(r=>r.offer==null)?null:sum(priced.map(discount))
  const paid=sum(rows.map(r=>r.paid))
  const closed=data.closed?"مدقّق ليليًا":"أولي"
  if(mini)return <Link className="block rounded-xl border bg-emerald-50 p-4" to={"/assistant?view=rentals&day="+data.day}>
    <strong>{data.closed?"تقرير الصباح بعد التدقيق":"تقرير أولي"} · {data.day}</strong><p>عدد الغرف {count} · التأجير {show(sales)} · تحصيل الغرف {show(paid)} ريال · عرض التفاصيل ←</p></Link>
  const distribution=roomMoney(data.rows,sum(data.rows.filter(r=>r.sector==="rooms").map(r=>r.paid)))
  const shopsGrids=(shops||[]).map(outlet)
  const all=data.rows
  const main=more?owner(rows,idx===1?"المجالس":"المالك"):shortGrid(rows,names[idx])
  const extraRows=rows.filter(r=>!r.priced)
  const missing=priced.filter(r=>r.official==null)
  const alerts=rows.filter(r=>r.warning||r.unclassified)
  const accounts=(rs:Row[]):Grid=>({name:"المحاسب",headers:["الوحدة","التأجير","نقد","حوالات","أخرى","التحصيل","الرصيد الآن"],sum:[2,3,4,5,6],link:rs.map(bill),
    rows:rs.map(r=>[r.unit,r.net,r.cash,r.transfer,r.other,r.paid,r.due]),note:"الرصيد لكامل الإقامة حاليًا. قد يخص التحصيل ليالي أخرى."})
  const audit=(rs:Row[]):Grid=>({name:"المدقق",headers:["الوحدة","الحملة","الاستقبال","استثنائي معتمد","غير مصنّف","اعتماد الخصم","المراجعة"],sum:[1,2,3,4],link:rs.map(bill),
    rows:rs.map(r=>[r.unit,r.offer,r.reception,r.exception,r.unclassified,r.vouchers.map(v=>v.by+" "+v.id).join("، ")||"—",
      [r.campaign?"حملة":"",r.offer==null?"فرق غير موثّق":"",r.warning,r.unclassified?"راجع القسيمة":"",r.reference].filter(Boolean).join(" · ")||"—"])})
  const docs=(rs:Row[]):Grid=>({name:"المستندات",headers:["الوحدة","الحجز","الفاتورة","موظف التسكين","السند وطريقة الدفع"],link:rs.map(bill),
    rows:rs.map(r=>[r.unit,r.stay,r.bills.join("، "),r.clerk,r.receipts.map(p=>p.id+" · "+payMode(p.mode)+" "+amount(p.amount)).join("، ")||"—"])})
  const corrections:Grid={name:"التصحيحات",headers:["المرجع","تاريخ الفاتورة","المبلغ"],sum:[2],rows:data.corrections.map(c=>[c.journal,c.original||"—",c.amount])}
  const hall:Grid={name:"القاعة",headers:["الحجز","القبض","الطريقة","تاريخ الفاتورة"],link:data.hall.map(h=>"/banquet/"+h.booking),sum:[1],
    rows:data.hall.map(h=>[h.booking,h.paid,payMode(h.mode),h.invoice||"غير مثبت"])}
  const summary:Grid={name:"كل الأنشطة",headers:["النشاط","التأجير أو البيع","التحصيل","ملاحظة"],rows:[
    ...(["rooms","majlis"] as const).map((s,i)=>{
      const group=all.filter(r=>r.sector===s),sold=group.filter(r=>r.priced)
      return [names[i],sold.some(r=>r.net==null)?null:sum(sold.map(r=>r.net)),sum(group.map(r=>r.paid)),"بعد الخصومات"]
    }),
    ["القاعة",data.hallRevenue,sum(data.hall.map(h=>h.paid)),"الإيراد المثبت فقط"],
    ...names.slice(3,5).map(n=>{const o=shops?.find(x=>x.title===n);return [n,o?.net??null,o?sum(o.employees.map(e=>Number(e.cash)+Number(e.transfers))):null,"نقد وحوالات قبل المرتجع"]})],
    note:"لا تُجمع مبيعات المنافذ مع تحصيل الغرف لتجنّب تكرار المبالغ المحمّلة على الغرفة."}
  const comparison:Grid={name:"المقارنة",headers:["الفترة","إيراد الدفتر","التحصيل"],rows:data.periods.map(p=>[p.start+" — "+p.end,p.values[sector].earned,p.values[sector].paid])}
  const stats=employees(rows)
  const target=idx<2?[main,accounts(rows),audit(rows)][mode]:idx===2?hall:idx===5?summary:shopsGrids.find(g=>g.name===names[idx])
  async function excel(){
    warn(false)
    try{
      const logoData=await fetch(logo).then(r=>{if(!r.ok)throw Error();return r.blob()}).then(blob=>new Promise<string>((resolve,reject)=>{
        const f=new FileReader();f.onload=()=>resolve(String(f.result));f.onerror=reject;f.readAsDataURL(blob)
      })).catch(()=>undefined)
      const bytes=await buildRentalBook(property,data!.day,[highlights(all.filter(r=>r.sector==="rooms"),sum(all.filter(r=>r.sector==="rooms").map(r=>r.paid))),distribution,owner(all.filter(r=>r.sector==="rooms"),"المالك"),owner(all.filter(r=>r.sector==="majlis"),"المجالس"),summary,accounts(all),audit(all),docs(all),employees(all),hall,...shopsGrids,corrections,...(idx<3?[{...comparison,name:"مقارنة "+names[idx]}]:[])],logoData)
      const url=URL.createObjectURL(new Blob([bytes],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}))
      const a=document.createElement("a");a.href=url;a.download="السروات-مبيعات-"+data!.day+".xlsx";a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
    }catch{warn(true)}
  }
  const title=["تقرير المالك","تقرير المحاسب","تقرير المدقق"][idx<2?mode:0]
  const content=<>
    <header>
      <img src={logo} width="58" height="58" alt="السروات بارك"/>
      <div><strong>{property}</strong><h2>{title} · {names[idx]}</h2></div>
      <div style={{marginInlineStart:"auto"}}><strong>{data.day}</strong><p>{closed} · ريال يمني</p></div>
    </header>
    <div className="paper">
      {idx<2&&<>
        <Cards grid={highlights(rows,paid,idx===1)}/>
        {!data.closed&&<p className="flag">الإيجار مبدئي ويشمل الليالي المحجوزة قبل الترحيل.</p>}
        {!more&&mode===0&&extraRows.length>0&&<p>يشمل التحصيل {amount(sum(extraRows.map(r=>r.paid)))} ريال دون إيجار جديد للوحدات {extraRows.map(r=>r.unit).join("، ")}.</p>}
        {(more||mode!==0)&&<><p>متوسط سعر التأجير {show(avg)} · الخصومات {show(cuts)}</p>
        <p>تحصيل اليوم <b>{amount(paid)}</b> ريال {extraRows.length>0&&"· يشمل "+amount(sum(extraRows.map(r=>r.paid)))+" دون تأجير جديد للوحدات "+extraRows.map(r=>r.unit).join("، ")}</p>
        {idx===0&&<p>إشغال الليلة {data.occupied} من {data.capacity} {data.capacity>0&&"("+amount(Math.round(data.occupied*1000/data.capacity)/10)+"%)"} · {data.vacant==null?"بحسب مخزون الغرف الحالي والحجب المسجّل للتاريخ":"شاغرة دون حجب أو حجز مسند "+data.vacant}</p>}
        <p className="note">متوسط أمس {previous==null?"غير متاح":amount(Math.round(previous))} {previous!=null&&avg!=null&&" · التغيّر "+amount(avg-Math.round(previous))+" ريال"} · {data.closed?"الأسعار بعد الخصم":"يشمل أسعار الليالي المحجوزة قبل الترحيل"}</p></>}
      </>}
      {idx===2&&<p>إيراد القاعة {amount(data.hallRevenue)} · التحصيل {amount(sum(data.hall.map(h=>h.paid)))}</p>}
      {(idx===3||idx===4)&&shops?.filter(o=>o.title===names[idx]).map(o=><p key={o.title}>عدد الفواتير {o.count} · صافي المبيعات <b>{amount(o.net)}</b></p>)}
      {idx===0&&mode===0&&<><MoneyTable grid={distribution}/><h3>أسعار الغرف المؤجرة</h3></>}
      {target?<><Table grid={target}/>{target.note&&<p className="note">{target.note}</p>}</>:<p>{shops?"تعذرت قراءة المنفذ":"جارٍ قراءة المبيعات…"}</p>}
      {idx<2&&<>
        <p>خصم الحملة <b>{rows.some(r=>r.offer==null)?"غير مكتمل":amount(sum(rows.map(r=>r.offer)))}</b> · الاستقبال <b>{amount(sum(rows.map(r=>r.reception)))}</b> · الاستثنائي المعتمد <b>{amount(sum(rows.map(r=>r.exception)))}</b> {rows.some(r=>r.unclassified)?" · غير مصنّف "+amount(sum(rows.map(r=>r.unclassified))):""}</p>
        {missing.length>0&&<p className="flag">تعرفة الليلة غير متاحة للوحدات {missing.map(r=>r.unit).join("، ")}. لا نستخدم سعر ليلة سابقة.</p>}
        {alerts.length>0&&<p className="flag">{alerts.map(r=>r.unit+" · "+(r.vouchers.length?"خصم إضافي معتمد من "+r.vouchers.map(v=>v.by).join("، "):r.warning||"راجع السند")).join(" | ")}</p>}
        {idx===0&&data.adjustments>0&&<p>تصحيحات فواتير سابقة خفّضت الإيراد بمبلغ {amount(data.adjustments)} ريال دون صرف نقدي.</p>}
        {mode===1&&<><h3>السندات والفواتير</h3><Table grid={docs(rows)}/>{!idx&&!!corrections.rows.length&&<><h3>تصحيحات اليوم</h3><Table grid={corrections}/></>}</>}
        {mode===2&&<><h3>المبيعات حسب منشئ الحجز</h3><Table grid={stats}/><p className="note">{stats.note}</p>
          <p className="note">الحملة حسب مرجع الحجز. الاستثنائي حسب القسيمة المعتمدة. حد الاستقبال وفق السياسة الحالية.</p></>}
      </>}
      {idx<3&&(more||mode!==0)&&<><div className="tools"><strong>المقارنة</strong>{[1,7,30].map((n,i)=><button key={n} aria-pressed={span===n} onClick={()=>compare(n)}>{["يوم","أسبوع","30 يومًا"][i]}</button>)}</div>
        <h3>إيراد ERPNext وتحصيل كامرا</h3><Table grid={comparison}/></>}
    </div>
    <footer><span>توقيع المحاسب ................</span><span>توقيع المدير ................</span><span>طُبع في {new Date().toLocaleDateString("en-GB",{timeZone:"Asia/Aden"})}</span></footer>
  </>
  return <section className="rent">
    <div className="tools">
      <input type="date" aria-label="تاريخ المبيعات" max={current} value={data.day} onChange={e=>{if(e.target.value&&e.target.value<=current)select(e.target.value)}}/>
      <button onClick={()=>select(current)}>اليوم</button><button onClick={()=>select("")}>آخر يوم مدقّق</button>
      <button onClick={()=>reload(revision+1)}>تحديث التقرير</button>
      <button className="primary" onClick={()=>window.print()}>طباعة A4 / PDF</button>
      <button disabled={!shops} onClick={excel}>تنزيل Excel</button>
    </div>
    {exportError&&<p role="alert">تعذر إنشاء الملف.</p>}
    {shops?.length===0&&<p role="alert">تعذرت قراءة المنافذ. التصدير لا يشملها.</p>}
    <div className="rail">{names.map((n,i)=><button key={n} aria-pressed={idx===i} onClick={()=>{tab(i);choose(0)}}>{n}</button>)}</div>
    {idx<2&&<div className="tools">{["المالك","المحاسب","المدقق"].map((n,i)=><button key={n} aria-pressed={mode===i} onClick={()=>choose(i)}>{n}</button>)}</div>}
    {idx<3&&mode===0&&<div className="tools"><button aria-expanded={more} onClick={()=>toggle(!more)}>{more?"العودة إلى الملخص":"عرض التفاصيل والمقارنة"}</button></div>}
    {content}
    {createPortal(<div dir="rtl" aria-hidden="true" className="rent rental-print">{content}</div>,document.body)}
  </section>
}

type Brief=Pick<Report,"rows"|"day"|"closed"|"capacity"|"occupied"|"adjustments"> & {
  receipts:Record<string,Record<string,number>>;earned:Record<string,number>
  revenue:number;income:number;expense:number;staff:string[][];alerts:string[];whatsapp:string;prepared:string
}
function briefGrids(d:Brief,shops:Outlet[]|null):Grid[]{
  const paid=d.receipts.total
  const sold=d.rows.filter(r=>r.priced)
  const total=(a:(number|null)[])=>a.includes(null)?null:sum(a)
  const rentals=(key:string)=>total(sold.filter(r=>r.sector===key).map(r=>r.net))
  const occupancy=d.capacity?(100*d.occupied/d.capacity).toFixed(1)+"%":"—"
  return [
    highlights(d.rows.filter(r=>r.sector==="rooms"),d.receipts.rooms.total),
    roomMoney(d.rows,d.receipts.rooms.total),
    shortGrid(d.rows.filter(r=>r.sector==="rooms"),"أسعار الغرف"),
    {name:"التحصيل والإشغال",headers:["تأجير الغرف","التحصيل","إيراد الأنشطة","إشغال الغرف"],rows:[
      [rentals("rooms"),paid.total,d.revenue,occupancy+" · "+d.occupied+" من "+d.capacity]],
      note:"ريال يمني · التحصيل يشمل المقدمات وقد يخص أيامًا أخرى. لا تجمعه مع الإيراد."},
    {name:"الأنشطة الأربعة",headers:["النشاط","التحصيل","الإيراد","نقد","جيب","الكريمي","ون كاش","أخرى"],sum:[1,2,3,4,5,6,7],
      rows:["rooms","majlis","hall","tickets"].map((k,i)=>{
        const p=d.receipts[k]
        return [["الغرف","المجالس","القاعة","التذاكر"][i],p.total,d.earned[k],p.Cash,p.JIB,p.KURAIMI,p.ONE_CASH,p.other]
      })},
    {name:"المبيعات المنفصلة",headers:["نقطة البيع","الفواتير","صافي المبيعات"],rows:shops?.map(o=>[o.title,o.count,o.net])??[["تعذرت القراءة",null,null]],
      note:"قد تشمل البيع الآجل وعلى الغرف. لا تُضاف إلى التحصيل أعلاه."},
    {name:"تفاصيل التأجير",headers:["الوحدة","الرسمي","التأجير","الحملة","الاستقبال","استثنائي","غير مصنف","المستحق الآن"],
      rows:sold.map(r=>[(r.sector==="rooms"?"غرفة ":"مجلس ")+r.unit,r.official,r.net,r.offer,r.reception,r.exception,r.unclassified,r.due]),
      sum:[1,2,3,4,5,6],note:"المستحق رصيد الفاتورة الحالي. الشرطة تعني أن القيمة غير متاحة."},
    {name:"دفتر المنشأة",headers:["إيراد الدفتر","المصروف","الصافي","فرق التحصيل عن إيراد الأنشطة"],
      rows:[[d.income,d.expense,d.income-d.expense,Number((paid.total-d.revenue).toFixed(2))]],
      note:"تصحيحات غرف سابقة ضمن الحساب "+amount(d.adjustments)+" ريال. الفرق وحده لا يثبت عجزًا."},
    {name:"العهد والمتابعة",headers:["الموظف","المراجعة"],rows:[...d.staff,...d.alerts.map(a=>["تنبيه",a])],
      note:"حالة العهد الحالية لورديات يوم التقرير. لا يضاف تحصيل الموظفين مرة ثانية."}
  ]
}

export function OwnerBrief({property,initial,current}:{property:string;initial:string;current:string}){
  const [full,setFull]=useState(false)
  const [sendStatus,showSend]=useState("")
  async function sendDec30(){
    if(sendStatus||!window.confirm("إرسال ملف PDF لتقرير 30 ديسمبر 2026 مرة واحدة من 777222884 إلى رقم المالك المنتهي بـ1664؟"))return
    showSend("جارٍ الإرسال…")
    try{
      const {message}=await frappeFetch<{message:string}>("/api/method/kamra.sarawat_rentals.send_dec30_pdf",
        {method:"POST",cache:"no-store",body:JSON.stringify({property})})
      showSend(message)
    }catch{showSend("تعذر التأكد. راجع سجل الإرسال قبل إعادة المحاولة.")}
  }
  const [day,select]=useState(initial),[revision,reload]=useState(0)
  const [result,set]=useState<{d:Brief;grids:Grid[]}>(),[error,fail]=useState(""),[warning,warn]=useState(false)
  useEffect(()=>{
    let active=true
    set(undefined);fail("");warn(false)
    async function read(){
      const {message:d}=await frappeFetch<{message:Brief}>("/api/method/kamra.sarawat_rentals.report",
        {method:"POST",cache:"no-store",body:JSON.stringify({property,day,brief:1})})
      if(!active)return
      if(!d.closed){fail("لم يكتمل إقفال هذا اليوم. يظهر التقرير بعد نجاح التدقيق الليلي.");return}
      const shops=await frappeFetch<{message:{outlets:Outlet[]}}>("/api/method/kamra.sarawat_retail_report.sales?day="+d.day,
        {method:"GET",cache:"no-store"}).then(r=>r.message.outlets).catch(()=>null)
      if(active)set({d,grids:briefGrids(d,shops)})
    }
    read().catch(()=>{if(active)fail("تعذرت قراءة تقرير المدير. تحقّق من صلاحية المالك وأعد المحاولة.")})
    return ()=>{active=false}
  },[day,property,revision])
  const controls=<div className="tools">
    <input type="date" aria-label="تاريخ التقرير" max={current} value={day||result?.d.day||""} onChange={e=>select(e.target.value)}/>
    <button onClick={()=>{select("");reload(revision+1)}}>آخر يوم مقفل</button>
    <button onClick={()=>reload(revision+1)}>إعادة القراءة</button>
  </div>
  if(!result)return <div className="rent">{controls}<p className="p-4">{error||"جارٍ مراجعة الإقفال والسندات…"}</p></div>
  const {d,grids}=result
  async function excel(){
    warn(false)
    try{
      const logoData=await fetch(logo).then(r=>{if(!r.ok)throw Error();return r.blob()}).then(blob=>new Promise<string>((resolve,reject)=>{
        const f=new FileReader();f.onload=()=>resolve(String(f.result));f.onerror=reject;f.readAsDataURL(blob)
      })).catch(()=>undefined)
      const bytes=await buildRentalBook(property,d.day,grids,logoData)
      const url=URL.createObjectURL(new Blob([bytes],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}))
      const a=document.createElement("a");a.href=url;a.download="تقرير-المدير-"+d.day+".xlsx";a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
    }catch{warn(true)}
  }
  const content=<div className="owner-brief">
    <header><img src={logo} width="54" alt="السروات بارك"/><div><h2>تقرير المدير اليومي · {d.day}</h2>
    {property} · بعد الإقفال · ريال يمني {d.prepared&&" · جُهّز "+d.prepared.replace("T"," ").slice(0,16)}</div></header>
    <div className="paper">
      <Cards grid={grids[0]}/>
      <MoneyTable grid={grids[1]}/>
      <p>إيراد الغرف <b>{amount(d.earned.rooms)}</b> ريال. {d.adjustments>0&&<>يشمل تصحيح فواتير سابقة بمبلغ {amount(d.adjustments)} ريال دون صرف نقدي.</>}</p>
      <h3>الغرف والمجالس والقاعة والتذاكر معًا</h3>
      <p>التحصيل <b>{amount(d.receipts.total.total)}</b> · الإيراد <b>{amount(d.revenue)}</b> ريال</p>
      <p className="note">يشمل الإجمالي الغرف. لا تجمع التحصيل مع الإيراد.</p>
      {!full&&d.alerts.map((a,i)=><p key={i} className="flag">{a}</p>)}
      {!full&&grids.some(g=>g.rows.some(r=>r[0]==="تعذرت القراءة"))&&<p className="flag">تعذرت قراءة منافذ البيع.</p>}
    </div>
    {full&&grids.slice(2).map(g=><section key={g.name}><h3>{g.name}</h3><Table grid={g}/>{g.note&&<p className="note">{g.note}</p>}</section>)}
  </div>
  return <div className="rent">{controls}<div className="tools">
    <button className="primary" onClick={()=>window.print()}>طباعة A4 / PDF</button>
    <button onClick={excel}>تنزيل Excel</button>{warning&&"تعذر إنشاء الملف"}
    <button aria-expanded={full} onClick={()=>setFull(!full)}>{full?"العودة للملخص":"عرض التقرير الكامل"}</button>
    <Link to={"/assistant?view=rentals&day="+d.day}>الأسعار والسندات</Link></div>
    {d.day==="2026-12-30"&&<div className="tools print:hidden">{sendStatus?<span role="status">{sendStatus}</span>:
      <button onClick={sendDec30}>إرسال PDF يوم 30 ديسمبر للمالك مرة واحدة</button>}</div>}
    {content}<details className="p-4"><summary>حالة إرسال واتساب</summary><p className="whitespace-pre-line">{d.whatsapp}</p></details>
    {createPortal(<div dir="rtl" aria-hidden="true" className="rent rental-print">{content}</div>,document.body)}
  </div>
}
