import {useEffect,useRef,useState} from "react"
import {createPortal} from "react-dom"
import {frappeFetch} from "../lib/api"

type Item={name:string;item_code?:string;item_name:string;image?:string}
type Choice={data:string;title:string;source:string;link:string}
type Row={item:Item;choices:Choice[];note?:string;selected?:Choice;saved?:boolean;query:string}

export function NamePhotos({items,refresh}:{items:Item[];refresh:()=>void}){
  const [rows,set]=useState<Row[]>([])
  const [open,show]=useState(false)
  const [busy,working]=useState("")
  const [saving,save]=useState(false)
  const stop=useRef(false)
  useEffect(()=>()=>{stop.current=true},[])
  const eligible=items.filter(i=>i.item_code&&!i.image)
  function update(item:Item,patch:Partial<Row>){
    set(list=>list.map(r=>r.item.name===item.name?{...r,...patch}:r))
  }
  async function search(queue:Row[],custom=false){
    if(busy||saving)return
    stop.current=false
    for(const {item,query} of queue){
      if(stop.current)break
      working(item.name)
      try{
        const {message}=await frappeFetch<{message:{choices:Choice[];note:string}}>("/api/method/kamra.retail_names.search",{
          method:"POST",cache:"no-store",body:JSON.stringify({menu_item:item.name,query:custom?query.trim():""})
        })
        set(list=>list.map(r=>{
          if(r.item.name!==item.name)return r
          const choices=[...message.choices,...r.choices.filter(c=>!message.choices.some(n=>n.data===c.data))].slice(0,6)
          return {...r,choices,note:message.note,selected:undefined}
        }))
      }catch(e){update(item,{note:String(e)})}
      if(queue.length>1)await new Promise(resolve=>setTimeout(resolve,800))
    }
    working("")
  }
  function start(){
    const list=eligible.map(item=>({item,choices:[],query:item.item_name}))
    set(list);show(true);void search(list)
  }
  async function approve({item,selected}:Row){
    if(!selected||saving||busy)return
    save(true)
    try{
      await frappeFetch("/api/method/kamra.retail_photo.upload",{method:"POST",body:JSON.stringify({
        activity:"grocery",menu_item:item.name,item_code:item.item_code,data:selected.data,previous:""
      })})
      update(item,{saved:true,choices:[],selected:undefined,note:"تم الحفظ"})
      refresh()
    }catch(e){update(item,{note:String(e)})}
    finally{save(false)}
  }
  const pending=rows.filter(r=>!r.saved&&!r.choices.length&&!r.note)
  const launches=rows.filter(r=>r.choices.length&&!r.saved).length
  return <>
    <button className="rounded-lg bg-blue-700 px-3 py-2 text-white disabled:opacity-50" disabled={!eligible.length}
      onClick={()=>rows.length?show(true):start()}>جلب صور البقالة بالاسم</button>
    {open&&createPortal(<div className="fixed inset-0 z-[110] grid place-items-center bg-slate-900/50 p-2" dir="rtl" role="dialog" aria-modal="true" aria-label="صور البقالة بالاسم">
      <section className="flex max-h-[94dvh] w-full max-w-4xl flex-col rounded-2xl bg-white text-sm text-slate-900">
        <header className="space-y-2 border-b border-slate-200 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong>بحث بالاسم · {rows.length-pending.length} / {rows.length} · للمراجعة {launches}</strong>
            {busy?<button className="rounded-lg bg-amber-100 p-2" onClick={()=>{stop.current=true}}>إيقاف بعد الصنف الحالي</button>:
            <div className="flex gap-3">
              {!!pending.length&&<button disabled={saving} onClick={()=>void search(pending)}>استكمال البحث</button>}
              <button disabled={saving||!eligible.length} onClick={start}>بحث جديد في النتائج الحالية</button>
              <button disabled={saving} onClick={()=>show(false)}>إغلاق</button>
            </div>}
          </div>
          <p>هذه مقترحات بالاسم وقد تختلف العبوة أو النكهة. راجع المصدر وحقوق الاستخدام قبل الاعتماد. ترسل عبارة البحث إلى Bing، فاكتب اسم المنتج فقط.</p>
          <small>اختر الصورة ثم اعتمدها لحفظها في الصنف. تُفقد المقترحات غير المحفوظة عند تحديث الصفحة.</small>
        </header>
        <div className="overflow-y-auto px-4">
          {rows.map(r=><article key={r.item.name} className="space-y-3 border-b border-slate-200 py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong>{r.item.item_name} {r.item.item_code!==r.item.item_name&&<bdi>{r.item.item_code}</bdi>}</strong>
              {!r.saved&&<form className="flex gap-2" onSubmit={e=>{e.preventDefault();void search([r],true)}}>
                <input aria-label={"عبارة البحث عن "+r.item.item_name} className="w-48 rounded-lg border border-slate-300 p-2" dir="auto" maxLength={80}
                  value={r.query} onChange={e=>update(r.item,{query:e.target.value,selected:undefined})}/>
                <button disabled={!!busy||saving||r.query.trim().length<2} className="text-blue-700 disabled:opacity-50">بحث</button>
              </form>}
            </div>
            {busy===r.item.name?<p>جارٍ البحث…</p>:r.note&&<p>{r.note}</p>}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {r.choices.map((c,i)=><div key={i} className="text-center">
                <button className="w-full space-y-1 rounded-xl border border-slate-200 p-2 aria-pressed:border-blue-600 aria-pressed:bg-blue-50"
                  disabled={saving} aria-pressed={r.selected===c} onClick={()=>update(r.item,{selected:r.selected===c?undefined:c})}>
                  <img className="h-32 w-full object-contain" alt={c.title} src={"data:image/jpeg;base64,"+c.data}/>
                  <span className="block break-words text-xs">{c.title}</span>
                  <b>{r.selected===c?"تم الاختيار":"اختيار"}</b>
                </button>
                <a className="text-xs text-blue-700 underline" target="_blank" rel="noopener noreferrer" href={c.link}>{c.source}</a>
              </div>)}
            </div>
            {r.selected&&<button className="rounded-lg bg-blue-700 px-3 py-2 text-white disabled:opacity-50" disabled={saving||!!busy} onClick={()=>void approve(r)}>اعتماد وحفظ الصورة المختارة · {r.item.item_name}</button>}
          </article>)}
        </div>
      </section>
    </div>,document.body)}
  </>
}
