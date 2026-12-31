import {useEffect,useState} from "react"
import {Link} from "react-router-dom"
import {frappeFetch} from "../lib/api"

type Sector="rooms"|"majlis"|"hall"
type Row={unit:string;reference:string;stay:string;sector:Sector;official:number|null;reception:number;extra:number;net:number|null;cash:number;transfer:number;other:number;paid:number;due:number|null;creator:string;clerk:string;warning:string;posted:boolean;priced:boolean;bills:string[];vouchers:{id:string;by:string}[]}
type Report={day:string;closed:boolean;occupied:number;vacant:number;rows:Row[];adjustments:number;hallRevenue:number;hall:{booking:string;paid:number;mode:string;invoice:string}[];periods:{start:string;end:string;source:string;values:Record<Sector,{paid:number|null;earned:number|null}>}[]}
type Outlet={title:string;net:number;count:number;employees:{employee:string;cash:number;transfers:number;room:number;credit:number;advance:number;other:number;refunds:number;net:number}[]}
const names=["الغرف","المجالس","القاعة","البقالة","الشيش"]
const amount=(x:number)=>Number(x).toLocaleString("en-US")
const sum=(xs:(number|null)[])=>xs.reduce<number>((a,x)=>a+Number(x||0),0)
const button="rounded-lg border px-3 py-2 hover:bg-emerald-50"
type Cell=string|number|null
export default function RentalSales({property,current,initial,mini=false}:{property:string;current:string;initial:string;mini?:boolean}){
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
    if(!data||idx<3)return
    let active=true
    frappeFetch<{message:{outlets:Outlet[]}}>("/api/method/kamra.sarawat_retail_report.sales?day="+data.day,{method:"GET",cache:"no-store"})
      .then(r=>{if(active)retail(r.message.outlets)}).catch(()=>{if(active)retail([])})
    return ()=>{active=false}
  },[idx,data])
  if(error)return <p role="alert">تعذرت قراءة مبيعات اليوم. <button className={button} onClick={()=>reload(revision+1)}>إعادة الفحص</button></p>
  if(!data)return <p>جارٍ فحص فواتير التأجير…</p>
  const sector:Sector=idx===0?"rooms":idx===1?"majlis":"hall"
  const rows=data.rows.filter(r=>r.sector===sector)
  const priced=rows.filter(r=>r.priced)
  const missing=priced.some(r=>r.net==null), unknown=priced.some(r=>r.official==null)
  const total=sum(priced.map(r=>r.net)), official=sum(priced.map(r=>r.official))
  const discounts=sum(rows.map(r=>Number(r.extra)+Number(r.reception)))
  const title="مبيعات "+names[idx]+" · "+data.day+" · ريال يمني"
  const count=new Set(priced.map(r=>r.unit||r.stay)).size
  const brief=(idx?"عدد المجالس ":"عدد الغرف ")+count+" · التأجير "+(missing?"غير مكتمل":amount(total))+" · الخصومات المسجّلة "+amount(discounts)
  if(mini)return <Link className="block rounded-xl border bg-emerald-50 p-4" to={"/assistant?view=rentals&day="+data.day}>
    <strong>{data.closed?"تقرير الصباح بعد التدقيق":"تقرير أولي"} · {data.day}</strong><p>{brief} ريال · عرض التفاصيل ←</p></Link>
  const shop=shops?.find(s=>s.title===names[idx])
  let heads=["الوحدة","الرسمي","التأجير","الخصم","المحصّل","الرصيد الآن","نقد","حوالات","أخرى","خصم الاستقبال","إضافي","منشئ الحجز","موظف التسكين","اعتماد الخصم","المراجعة","الحجز","الفواتير","آخر تعرفة موثقة لنفس الحجز"]
  let cells:Cell[][]=rows.map(r=>[r.unit||"—",r.official,r.net,Number(r.reception)+Number(r.extra),r.paid,r.due,r.cash,r.transfer,r.other,r.reception,r.extra,r.creator,r.clerk,r.vouchers.map(v=>v.by+" "+v.id).join("، ")||(r.extra?"راجع الفاتورة":"—"),r.warning||(r.posted?"مرحّل":r.priced?"سعر محجوز":"قبض أو تسوية"),r.stay,r.bills.join("، "),r.reference])
  let totals:Cell[]=["الإجمالي",unknown?null:official,missing?null:total,discounts,...([4,5,6,7,8,9,10].map(i=>cells.some(row=>row[i]==null)?null:sum(cells.map(row=>Number(row[i])))))]
  if(idx===2){
    heads=["الحجز","المقبوض","الطريقة","تاريخ الفاتورة"]
    cells=data.hall.map(h=>[h.booking,h.paid,h.mode==="Cash"?"نقد":h.mode,h.invoice||"غير مثبت"])
    totals=["الإجمالي",sum(data.hall.map(h=>h.paid))]
  }else if(idx>2){
    heads=["الموظف","نقد","حوالات","على الغرفة","آجل","رصيد دائن","أخرى","مرتجع","الصافي"]
    cells=(shop?.employees||[]).map(e=>[e.employee,e.cash,e.transfers,e.room,e.credit,e.advance,e.other,e.refunds,e.net])
    totals=["الإجمالي",...heads.slice(1).map((_,i)=>sum(cells.map(r=>Number(r[i+1]))))]
  }
  const periods=data.periods.map(p=>[p.start+" — "+p.end+" · "+p.source,p.values[sector].earned,p.values[sector].paid])
  const note="التأجير بعد الخصم. التحصيل حسب تاريخ السند وقد يخص إقامة أخرى زمنيًا. الرصيد الحالي لكامل الفاتورة. — تعني غير متاح."
  async function excel(){
    warn(false)
    try{
      const {Workbook}=await import("exceljs")
      const book=new Workbook(),sheet=book.addWorksheet(names[idx],{views:[{rightToLeft:true,state:"frozen",ySplit:2}]})
      sheet.addRows([[title],heads,...cells,totals,[idx<2?note:""],...(idx<3?[["الفترة","الإيراد المثبت","التحصيل"],...periods]:[])])
      sheet.columns.forEach(c=>{c.width=24})
      for(const i of [1,2,cells.length+3])sheet.getRow(i).font={bold:true,color:{argb:"FF07533F"}}
      const url=URL.createObjectURL(new Blob([await book.xlsx.writeBuffer()],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}))
      const a=document.createElement("a");a.href=url;a.download=names[idx]+"-"+data?.day+".xlsx";a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
    }catch{warn(true)}
  }
  return <section id="rental-sales" className="space-y-3 rounded-xl border bg-white p-4 text-sm">
    <style>{'@media print{@page{size:A3 landscape} body *{visibility:hidden} #rental-sales,#rental-sales *{visibility:visible} #rental-sales{position:absolute;top:0;right:0;width:100%;font-size:9pt} #rental-sales div{overflow:visible} #rental-sales td,#rental-sales th{white-space:normal;padding:3px} #rental-sales button,#rental-sales input{display:none}}'}</style>
    <h2 className="text-lg font-bold">{title} · {data.closed?"مدقّق ليليًا":"أولي"}</h2>
    <div className="flex flex-wrap gap-2">
      <input className={button} type="date" aria-label="تاريخ المبيعات" max={current} value={data.day} onChange={e=>{if(e.target.value && e.target.value<=current)select(e.target.value)}}/>
      <button className={button} onClick={()=>select(current)}>اليوم</button><button className={button} onClick={()=>select("")}>آخر يوم مدقّق</button>
      <button className={button} onClick={()=>reload(revision+1)}>إعادة القراءة</button>
      {names.map((n,i)=><button key={n} aria-pressed={idx===i} className={i===idx?"rounded-lg bg-emerald-900 px-3 text-white":button} onClick={()=>tab(i)}>{n}</button>)}
    </div>
    {idx<2&&<><p className="rounded-lg bg-emerald-50 p-3 font-bold">{brief} {official>0&&!unknown&&" · "+(100*discounts/official).toFixed(1)+"%"} </p>
      {idx===0&&<p>إقامات مستمرة لليلة {data.occupied} · بلا إقامة مسجّلة {data.vacant} من قائمة الغرف الحالية، بما فيها المحجوبة · تصحيحات فواتير سابقة {amount(data.adjustments)} خارج سعر الليلة</p>}
      {unknown&&<p className="rounded-lg bg-amber-50 p-2">تعرفة الليلة غير محفوظة للوحدات {priced.filter(r=>r.official==null).map(r=>r.unit).join("، ")}. لا نحتسب سعر ليلة أخرى في الإجمالي الرسمي. {priced.filter(r=>r.reference).map(r=>r.unit+" · "+r.reference).join("، ")}</p>}
      <p>{note} السعر المحجوز لم يُرحّل بعد. تنبيه حد الاستقبال يستند إلى السياسة الحالية.</p>
      {rows.some(r=>r.warning)&&<p className="bg-amber-50 p-2">للمراجعة · {rows.filter(r=>r.warning).map(r=>r.unit+" "+r.warning).join("، ")}</p>}</>}
    {idx===2&&<p>إيراد القاعة المثبت {amount(data.hallRevenue)} · الجدول لسندات القبض بتاريخها.</p>}
    {idx>2&&!shop?<p>{shops?"تعذرت قراءة المنفذ":"جارٍ قراءة المبيعات…"}</p>:<>
      <div className="overflow-x-auto"><table className="w-full text-right tabular-nums"><thead><tr>{heads.map(h=><th className="whitespace-nowrap bg-zinc-100 p-2" key={h}>{h}</th>)}</tr></thead>
      <tbody>{cells.map((row,i)=><tr key={i} className="border-b">{row.map((v,j)=><td key={j} className="whitespace-nowrap p-2">{j===0&&idx<2&&rows[i].bills.length?rows[i].bills.map((b,n)=><Link key={b} className="block font-bold text-emerald-900 underline" to={"/billing/"+b}>{n?b:v}</Link>):j===0&&idx===2?<Link className="underline" to={"/banquet/"+v}>{v}</Link>:typeof v==="number"?amount(v):v||"—"}</td>)}</tr>)}</tbody>
      <tfoot><tr>{totals.map((v,i)=><th key={i} className="bg-emerald-50 p-2">{typeof v==="number"?amount(v):v||"—"}</th>)}</tr></tfoot></table></div>
      {!cells.length&&<p>لا توجد بنود لهذا اليوم.</p>}
      {idx<3&&<div className="space-y-2"><strong>مقارنة الإيراد والتحصيل</strong> {[1,7,30].map((n,i)=><button key={n} aria-pressed={span===n} className={button+" aria-pressed:bg-emerald-100"} onClick={()=>compare(n)}>{["يوم","أسبوع","30 يومًا"][i]}</button>)}
      {periods.map(([p,e,c])=><p key={p}>{p} · الإيراد {e==null?"غير متاح":amount(+e)} · التحصيل {c==null?"غير متاح":amount(+c)}</p>)}</div>}
      <button className={button} onClick={()=>window.print()}>طباعة / حفظ PDF</button> <button className={button} onClick={excel}>تنزيل Excel</button>
      {exportError&&<p role="alert">تعذّر إنشاء الملف.</p>}</>}
  </section>
}
