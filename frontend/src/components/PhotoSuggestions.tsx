import {useEffect, useRef, useState} from "react"
import {createPortal} from "react-dom"
import {Images} from "lucide-react"
import {frappeFetch} from "../lib/api"

type Item = {name:string;item_name:string;item_code?:string;image?:string}
type Match = {data?:string;title?:string;kind?:string;source?:string;link?:string;note?:string;retry?:boolean;limited?:boolean}
type Entry = {item:Item;match:Match;saved?:boolean;error?:string}

export function PhotoSuggestions({activity,items,refresh}:{activity:string;items:Item[];refresh:()=>void}){
  const [open,show]=useState(false)
  const [rows,setRows]=useState<Entry[]>([])
  const [running,run]=useState(false)
  const [saving,save]=useState("")
  const [total,count]=useState(0)
  const [paused,pause]=useState(false)
  const stop=useRef(false)
  useEffect(()=>()=>{stop.current=true},[])
  const eligible=items.filter(p=>p.item_code&&!p.image)
  const ready=rows.filter(r=>r.match.data&&!r.saved)
  async function search(queue:Item[],previous:Entry[]=[]){
    if(running||saving||!queue.length)return
    show(true);run(true);pause(false);stop.current=false
    count(previous.length+queue.length);setRows(previous)
    for(const item of queue){
      if(stop.current)break
      let match:Match
      try{
        const result=await frappeFetch<{message:Match}>("/api/method/kamra.retail_suggestions.suggest",{
          method:"POST",cache:"no-store",body:JSON.stringify({activity,menu_item:item.name})})
        match=result.message
        if(!match?.data&&!match?.note)throw Error()
      }catch{match={note:"تعذّر البحث الآن",retry:true}}
      if(stop.current)break
      setRows(old=>[...old,{item,match}])
      if(match.limited)break
      await new Promise(resolve=>setTimeout(resolve,750))
    }
    run(false)
  }
  async function approve({item,match}:Entry){
    if(!match.data||saving||running)return
    save(item.name)
    try{
      await frappeFetch("/api/method/kamra.retail_photo.upload",{method:"POST",body:JSON.stringify({
        activity,menu_item:item.name,item_code:item.item_code,data:match.data,previous:""
      })})
      setRows(old=>old.map(r=>r.item.name===item.name?{...r,saved:true,error:""}:r))
      refresh()
    }catch(e){setRows(old=>old.map(r=>r.item.name===item.name?{...r,error:String(e)}:r))}
    finally{save("")}
  }
  const pending=eligible.filter(p=>!rows.some(r=>r.item.name===p.name))
  const remaining=pending.length?pending:eligible.filter(p=>rows.some(r=>r.item.name===p.name&&r.match.retry))
  const title=activity==="grocery"?"جلب الصور بالباركود":"جلب الصور بالاسم"
  return <div className="my-2 flex flex-wrap items-center gap-2">
    <button disabled={!eligible.length||running||!!saving} className="flex items-center gap-2 rounded-lg bg-blue-700 px-3 py-2 text-white"
      onClick={()=>rows.length?show(true):void search(eligible)}><Images size={17}/>{title}</button>
    <small>يشمل نتائج البحث الحالية دون الصور المحفوظة · {eligible.length} صنف</small>
    {open&&createPortal(<div role="dialog" aria-modal="true" aria-label={title} dir="rtl" className="fixed inset-0 z-[100] grid place-items-center bg-slate-950/50 p-3 text-sm">
      <section className="flex max-h-[90dvh] w-full max-w-4xl flex-col rounded-2xl bg-white text-slate-900 shadow-xl">
        <header className="space-y-2 border-b border-slate-200 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong>{title} · {rows.length} / {total} · للمراجعة {ready.length}</strong>
            {running?<button className="rounded-lg bg-amber-100 p-2" disabled={paused} onClick={()=>{stop.current=true;pause(true)}}>{paused?"جارٍ الإيقاف":"إيقاف البحث"}</button>:
            <button className="rounded-lg bg-slate-100 p-2" disabled={!!saving} onClick={()=>show(false)}>إغلاق</button>}
          </div>
          <p>راجع الصورة والمصدر وحقوق الاستخدام. الاعتماد يحفظ صورة عامة للصنف في ERPNext. تُفقد المقترحات غير المحفوظة عند تحديث الصفحة.</p>
          {running?<progress className="w-full" value={rows.length} max={total}/>:
          <div className="flex flex-wrap gap-3">
            {!!remaining.length&&<button disabled={!!saving} className="text-blue-700 underline" onClick={()=>void search(remaining,pending.length?rows:rows.filter(r=>!r.match.retry))}>استكمال البحث وإعادة المحاولة</button>}
            {!!eligible.length&&<button disabled={!!saving} className="text-blue-700 underline" onClick={()=>void search(eligible)}>بحث جديد في النتائج الحالية</button>}
            {!ready.length&&<span>لا توجد صور بانتظار الاعتماد</span>}
          </div>}
        </header>
        <div className="overflow-y-auto p-4">
          <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-3">
          {ready.map(({item,match,error})=><article key={item.name} className="flex flex-col gap-2 rounded-xl border border-slate-200 p-3">
            <strong>{item.item_name}</strong>
            <img className="h-36 w-full object-contain" alt={item.item_name} src={"data:image/jpeg;base64,"+match.data}/>
            <div className="text-xs text-slate-600">{match.kind} · <bdi>{match.title}</bdi></div>
            <a href={match.link} target="_blank" rel="noopener noreferrer" className="text-xs text-blue-700 underline">{match.source}</a>
            {error&&<p role="alert" className="text-red-800">{error}</p>}
            <button className="mt-auto rounded-lg bg-blue-700 p-2 text-white disabled:opacity-50" disabled={running||!!saving}
              onClick={()=>void approve({item,match})}>{saving===item.name?"جارٍ الحفظ":"اعتماد وحفظ هذه الصورة"}</button>
          </article>)}
          </div>
          {rows.filter(r=>r.saved||r.match.note).map(r=><p key={r.item.name} className="border-b border-slate-100 py-2">{r.item.item_name} · {r.saved?"تم الحفظ":r.match.note}</p>)}
        </div>
      </section>
    </div>,document.body)}
  </div>
}
