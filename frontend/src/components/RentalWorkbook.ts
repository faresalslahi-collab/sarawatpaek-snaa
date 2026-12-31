export type Value=string|number|null
export type Grid={name:string;headers:string[];rows:Value[][];sum?:number[];percent?:number[];note?:string;link?:string[]}
export async function buildRentalBook(property:string,day:string,grids:Grid[],logo?:string){
  const {Workbook}=await import("exceljs")
  const book=new Workbook()
  book.creator="Kamra PMS"
  book.calcProperties.fullCalcOnLoad=true
  const image=logo?book.addImage({base64:logo,extension:"png"}):null
  const fill=(argb:string)=>({type:"pattern" as const,pattern:"solid" as const,fgColor:{argb}})
  for(const g of grids){
    const n=g.headers.length
    const sheet=book.addWorksheet(g.name,{views:[{rightToLeft:true,state:"frozen",ySplit:4}],
      pageSetup:{paperSize:9,orientation:n>6?"landscape":"portrait",fitToPage:true,fitToWidth:1,fitToHeight:0,printTitlesRow:"1:4"}})
    sheet.columns=g.headers.map((h,i)=>({width:i===0?19:/ملاحظة|مستند|السبب|الفاتورة|المرجع|الفترة|اعتماد|السند|المراجعة/.test(h)?34:18}))
    const head=sheet.addRow([property+"   |   "+g.name])
    sheet.mergeCells(1,1,1,n)
    head.height=39;head.getCell(1).fill=fill("FF10483C")
    head.getCell(1).font={name:"Arial",bold:true,size:15,color:{argb:"FFFFFFFF"}}
    head.getCell(1).alignment={horizontal:"center",vertical:"middle"}
    if(image!==null)sheet.addImage(image,{tl:{col:0.05,row:0.04},ext:{width:46,height:46}})
    for(const value of ["يوم العمل  "+day+"     |     ريال يمني",g.note||"—  تعني أن القيمة غير متاحة"]){
      const row=sheet.addRow([value])
      sheet.mergeCells(row.number,1,row.number,n);row.height=27
      row.getCell(1).alignment={horizontal:"right",vertical:"middle",wrapText:true}
      row.getCell(1).fill=fill("FFE8F4F0")
    }
    const title=sheet.addRow(g.headers)
    title.height=30
    title.eachCell(c=>{c.fill=fill("FF176352");c.font={bold:true,color:{argb:"FFFFFFFF"}};c.alignment={horizontal:"center",vertical:"middle",wrapText:true}})
    const end=4+g.rows.length
    const format=(i:number)=>g.percent?.includes(i)?"0.0%":'#,##0;[Red](#,##0);0'
    for(const [i,values] of g.rows.entries()){
      const row=sheet.addRow(values.map(v=>v??"—"))
      row.height=n>6||values.some(v=>typeof v==="string"&&v.length>30)?46:26
      row.eachCell((c,j)=>{
        c.alignment={horizontal:"center",vertical:"middle",wrapText:true}
        c.fill=fill(i%2?"FFF0F6F3":"FFFFFFFF")
        if(typeof c.value==="number")c.numFmt=format(j-1)
      })
      if(g.name==="المالك"||g.name==="المجالس"){
        const r=row.number
        if(typeof values[1]==="number" && values[1]>0 && typeof values[3]==="number")
          row.getCell(5).value={formula:"D"+r+"/B"+r,result:values[3]/values[1]}
      }
    }
    if(g.rows.length){
      sheet.autoFilter={from:{row:4,column:1},to:{row:end,column:n}}
      if(g.sum?.length){
        const foot=sheet.addRow(["الإجمالي"])
        foot.height=30
        for(const j of g.sum){
          const col=sheet.getColumn(j+1).letter
          const numbers=g.rows.map(row=>row[j])
          const c=foot.getCell(j+1)
          c.value=numbers.every(x=>typeof x==="number")?{formula:'SUBTOTAL(109,'+col+'5:'+col+end+')',result:numbers.reduce<number>((a,b)=>a+Number(b),0)}:"غير مكتمل"
          c.numFmt=format(j)
        }
        for(let j=1;j<=n;j++){const c=foot.getCell(j);c.fill=fill("FFCEF0E2");c.font={bold:true};c.alignment={horizontal:"center",vertical:"middle"}}
      }
    }else sheet.addRow(["لا توجد بنود"])
    sheet.headerFooter.oddFooter="&R"+day+"&L&P / &N"
  }
  return book.xlsx.writeBuffer()
}
