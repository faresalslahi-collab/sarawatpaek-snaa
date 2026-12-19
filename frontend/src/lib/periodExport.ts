import { departments, statuses, tenders, type Period, type Sector, type Tender } from "./periodData"

type Cell = number | string
type Section = { name:string; heads:string[]; widths:number[]; rows:Cell[][]; total?:boolean }
const sectors = Object.keys(departments) as Sector[]
const methods = Object.keys(tenders) as Tender[]
const fmt = (v:Cell) => typeof v === "number" ? v.toLocaleString("en-US",{maximumFractionDigits:2}) : v
const green = "07543D"
const ink = "18352F"
const pale = "E0F2E9"

// All formats use the already displayed, authorised result. Never fetch or post again.
export function statement(r:Period, property:string) {
  const {activity:a, books:b}=r
  const note = r.end === r.current ? "تقرير مبدئي يشمل يوم العمل المفتوح" : "تقرير الفترة"
  const dates = "من " + r.start + " إلى " + r.end + "    •    ريال يمني"
  const notes = [
    "الإيراد قبل الضريبة حسب تاريخ الإثبات. المقبوضات حسب تاريخ القبض وتشمل العربون قبل الاسترداد وتستثني التأمينات.",
    "لا تُجمع المقبوضات مع الإيراد. الفرق يساوي الأستاذ ناقص Kamra. تُستبعد قيود التسوية من المقبوضات.",
    "حركات تحتاج مراجعة " + b.pending + "   •   رسوم غير مصنفة " + b.unknown + "   •   إيرادات أخرى في الأستاذ " + fmt(b.other ?? "—"),
  ]
  const summary:Section = {
    name:"ملخص الأنشطة", heads:["النشاط","الإيراد",...methods.map(m=>tenders[m]),"المقبوض"],
    widths:[23,15,13,13,13,13,16,15], total:true,
    rows:[...sectors,"total" as const].map(k=>[
      k==="total"?"الإجمالي":departments[k], k==="total"?a.revenue:b.groups[k].amount,
      ...methods.map(m=>a.receipts[k][m]),a.receipts[k].total,
    ]),
  }
  const checks:Section[] = ([b.groups,r.payments]).map((data,i)=>({
    name:i?"مطابقة المقبوضات":"مطابقة الإيرادات",
    heads:["النشاط","Kamra","أستاذ ERPNext","الفرق","النتيجة"], widths:[26,19,22,17,22],
    rows:sectors.map(k=>{
      const g=data[k]
      return [departments[k],g.amount,g.ledger??"—",g.delta??"—",statuses[g.state]]
    }),
  }))
  const hall:Section = {name:"سندات القاعة", heads:["الحجز","تاريخ القبض","الطريقة","المبلغ","تاريخ الإثبات","احتساب القبض"],
    widths:[23,18,17,15,18,19],
    rows:a.hall.map(h=>[h.event,h.collected,tenders[h.mode],h.amount,h.earned??"لم يُثبت بعد",
      h.collected<r.start||h.collected>r.end?"خارج الفترة":"ضمن الفترة"])}
  return {property,dates,note,notes,sections:[summary,...checks,hall]}
}
type Statement = ReturnType<typeof statement>

export async function workbook(data:Statement) {
  const {default:Excel} = await import("exceljs")
  const book = new Excel.Workbook()
  book.creator="Sarawat Park"
  for (const part of data.sections) {
    const sheet=book.addWorksheet(part.name,{views:[{rightToLeft:true,state:"frozen",ySplit:4}],
      pageSetup:{paperSize:9,orientation:"landscape",fitToPage:true,fitToWidth:1,fitToHeight:0,printTitlesRow:"1:4"}})
    part.widths.forEach((w,i)=>{sheet.getColumn(i+1).width=w+3})
    const banner=(label:string,primary=false)=>{
      const row=sheet.addRow([label])
      sheet.mergeCells(row.number,1,row.number,part.heads.length)
      row.height=primary?34:25
      const cell=row.getCell(1)
      cell.alignment={horizontal:"right",vertical:"middle",readingOrder:"rtl",indent:1,shrinkToFit:true}
      cell.fill={type:"pattern",pattern:"solid",fgColor:{argb:"FF"+(primary?green:"F2F7F5")}}
      cell.font={name:"Arial",size:primary?15:11,bold:primary,color:{argb:"FF"+(primary?"FFFFFF":ink)}}
    }
    banner(data.property+"  |  "+part.name,true)
    banner(data.dates)
    banner(data.note)
    const table=[part.heads,...part.rows]
    table.forEach((cells,i)=>{
      const row=sheet.addRow(cells)
      row.height=26
      const total=!!part.total && i===table.length-1
      row.eachCell(cell=>{
        cell.alignment={vertical:"middle",horizontal:"center",shrinkToFit:true}
        cell.font={name:"Arial",size:11,bold:i===0||total,color:{argb:"FF"+(i===0?"FFFFFF":ink)}}
        cell.fill={type:"pattern",pattern:"solid",fgColor:{argb:"FF"+(i===0?green:total?pale:i%2?"FFFFFF":"F2F7F5")}}
        if(typeof cell.value==="number") cell.numFmt="#,##0.00;[Red](#,##0.00);0"
      })
    })
    if(!part.rows.length) banner("لا توجد سندات مرتبطة بالفترة")
    sheet.addRow([])
    for (const note of data.notes) banner(note)
  }
  return new Uint8Array(await book.xlsx.writeBuffer())
}

// Render Arabic with the browser's shaping engine. The same A4 pages feed print and PDF.
export function* pages(data:Statement, create=()=>document.createElement("canvas")) {
  const W=1240,H=1754,L=60,R=W-L,width=R-L
  let page=0, y=0, canvas:HTMLCanvasElement, ctx:CanvasRenderingContext2D
  function rect(x:number,top:number,w:number,h:number,color:string){
    ctx.fillStyle="#"+color
    ctx.fillRect(x,top,w,h)
  }
  function text(value:Cell,x:number,top:number,max:number,size=21,bold=false,color=ink,center=false){
    ctx.fillStyle="#"+color
    ctx.font=(bold?"bold ":"")+size+"px Arial, sans-serif"
    ctx.textBaseline="middle"
    ctx.textAlign=center?"center":"right"
    ctx.direction=typeof value==="number" || /^[A-Z0-9]/.test(String(value)) ? "ltr":"rtl"
    ctx.fillText(fmt(value),x,top,max)
  }
  function start(){
    canvas=create()
    canvas.width=W*2
    canvas.height=H*2
    ctx=canvas.getContext("2d")!
    ctx.scale(2,2)
    rect(0,0,W,H,"FFFFFF")
    rect(L,54,width,6,green)
    text("تقرير المدير المالي",R,109,580,39,true,green)
    text(data.property,L+440,108,440,23,true)
    text(data.dates,R,166,635,25)
    text(data.note,L+440,166,440,20,false,"526A62")
    rect(L,H-92,width,2,pale)
    text("السروات بارك   •   تقرير داخلي",R,H-58,700,19,false,green)
    text("صفحة "+(++page),L+130,H-58,130,19)
    y=196
  }
  function row(part:Section,cells:Cell[],kind:"head"|"total"|"odd"|"even"){
    const head=kind==="head", emph=head||kind==="total"
    rect(L,y,width,44,head?green:kind==="total"?pale:kind==="odd"?"F3F7F5":"FFFFFF")
    const units=part.widths.reduce((a,b)=>a+b,0)
    let x=R
    cells.forEach((v,i)=>{
      const w=width*part.widths[i]/units
      text(v,x-w/2,y+22,w-12,21,emph,head?"FFFFFF":ink,true)
      x-=w
    })
    y+=44
  }
  function heading(part:Section){
    text(part.name,R,y+30,width,26,true,green)
    y+=57
    row(part,part.heads,"head")
  }
  start()
  for (const part of data.sections) {
    if(y+150>H-115){yield canvas!;start()}
    heading(part)
    if(!part.rows.length){text("لا توجد سندات مرتبطة بالفترة",R-12,y+22,width-24);y+=44}
    for(let i=0;i<part.rows.length;i++){
      if(y+44>H-115){yield canvas!;start();heading(part)}
      row(part,part.rows[i],part.total && i===part.rows.length-1?"total":i%2?"odd":"even")
    }
    y+=10
  }
  if(y+125>H-115){yield canvas!;start()}
  for(const note of data.notes){y+=34;text(note,R,y,width,19,false,"405C53")}
  yield canvas!
}

export async function pdf(data:Statement, create?:()=>HTMLCanvasElement) {
  const {PDFDocument,PageSizes}=await import("pdf-lib")
  const doc=await PDFDocument.create()
  doc.setTitle("تقرير المدير المالي • "+data.dates)
  for(const canvas of pages(data,create)){
    const image=await doc.embedJpg(canvas.toDataURL("image/jpeg",0.96))
    const page=doc.addPage(PageSizes.A4)
    page.drawImage(image,{x:0,y:0,width:page.getWidth(),height:page.getHeight()})
  }
  return doc.save()
}

async function printPages(data:Statement){
  const frame=document.createElement("iframe")
  frame.style.cssText="position:fixed;top:0;left:-1200px;width:800px;height:1140px;border:0"
  frame.title="طباعة تقرير المدير المالي"
  document.body.appendChild(frame)
  try {
    const doc=frame.contentDocument!, win=frame.contentWindow!
    const style=doc.createElement("style")
    style.textContent="@page{size:A4 portrait;margin:0}body{margin:0}img{display:block;width:100%;height:296mm;break-after:page}img:last-child{break-after:auto}"
    doc.head.append(style)
    for(const canvas of pages(data)){
      const image=doc.createElement("img")
      image.src=canvas.toDataURL("image/jpeg",0.96)
      doc.body.append(image)
      await image.decode()
    }
    win.addEventListener("afterprint",()=>setTimeout(()=>frame.remove(),500),{once:true})
    win.focus()
    win.print()
    setTimeout(()=>frame.remove(),300000)
  } catch(e){frame.remove();throw e}
}

export async function exportPeriod(kind:"pdf"|"xlsx"|"print",r:Period,property:string){
  const data=statement(r,property)
  if(kind==="print") return printPages(data)
  const bytes=kind==="pdf"?await pdf(data):await workbook(data)
  const type=kind==="pdf"?"application/pdf":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  const url=URL.createObjectURL(new Blob([new Uint8Array(bytes)],{type}))
  const link=document.createElement("a")
  link.href=url
  link.download="Sarawat-"+r.start+"-"+r.end+"."+kind
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(()=>URL.revokeObjectURL(url),60000)
}
