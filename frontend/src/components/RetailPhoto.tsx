import {useState} from "react"
import {Camera} from "lucide-react"
import {frappeFetch} from "../lib/api"

async function preview(file:File) {
  if(!["image/jpeg","image/png","image/webp"].includes(file.type)||file.size>10*1024*1024)
    throw Error("اختر JPG أو PNG أو WebP حتى 10 ميجابايت")
  const bitmap=await createImageBitmap(file)
  const canvas=document.createElement("canvas")
  const ratio=Math.min(1,600/Math.max(bitmap.width,bitmap.height))
  canvas.width=Math.max(1,Math.round(bitmap.width*ratio))
  canvas.height=Math.max(1,Math.round(bitmap.height*ratio))
  const ctx=canvas.getContext("2d")!
  ctx.fillStyle="#fff"
  ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.drawImage(bitmap,0,0,canvas.width,canvas.height)
  bitmap.close()
  return canvas.toDataURL("image/jpeg",.91)
}

export function RetailPhoto({activity,product,done}:{activity:string;product:{name:string;item_name:string;item_code?:string;image?:string};done:()=>void}){
  const [src,set]=useState(""),[busy,wait]=useState(false),[error,msg]=useState("")
  async function save(){
    wait(true);msg("")
    try{
      await frappeFetch("/api/method/kamra.retail_photo.upload",{method:"POST",body:JSON.stringify({activity,menu_item:product.name,item_code:product.item_code,previous:product.image||"",data:src.split(",")[1]})})
      set("");done()
    }catch(e){msg(String(e))}finally{wait(false)}
  }
  return <>
    <label className="flex cursor-pointer items-center justify-center gap-1 py-1 text-xs text-blue-700"><Camera size={15}/>{product.image?"تغيير الصورة":"رفع صورة"}
      <input className="sr-only" type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={async e=>{
        const f=e.target.files?.[0];e.target.value="";if(!f)return
        wait(true);msg("")
        try{set(await preview(f))}catch(err){msg(String(err))}finally{wait(false)}
      }}/>
    </label>
    {(src||error)&&<div role="dialog" aria-label="صورة المنتج" className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4">
      <div className="space-y-3 rounded-xl bg-white p-5 text-center">
        <b>{product.item_name} · {product.item_code}</b>
        {src&&<><img className="mx-auto h-48" src={src} alt="معاينة"/><p>ستُحفظ صورة عامة لهذا الصنف في ERPNext</p></>}
        {error&&<p role="alert">{error}</p>}
        <button className="m-1 rounded-lg bg-blue-700 p-2 text-white" disabled={!src||busy} onClick={save}>حفظ الصورة</button>
        <button disabled={busy} onClick={()=>{set("");msg("")}}>إلغاء</button>
      </div>
    </div>}
  </>
}
