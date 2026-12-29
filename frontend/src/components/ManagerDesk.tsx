import {useEffect, useState} from "react"
import {call} from "../lib/api"
import {Link} from "react-router-dom"

type Staff = {
  active:number; linked:number; duplicates:number; unassigned:number; attendance:number
  leave:number; advances:number; todayLate:number; absent:number
  expiry:string[][]; pay:Record<string,number>
  rows:{label:string; stats:null|Record<string,number>}[]
}
type Result = {
  hr:Staff|null; start:string; end:string; warnings:string[]
  devices:null|{total:number; online:number; last:string|null; raw:string|null; punch:string|null}
  morning?:string|null
  monitor:{stamp:string|null; alerts:string[]; last:null|{day:string;totals:Record<string,number>}}
}
const stamp=(v?:string|null)=>v?<bdi>{v.slice(0,19).replace("T"," ")}</bdi>:"غير متاح"
export default function ManagerDesk({property, updated}:{property:string;updated:string}) {
  const [previous,change]=useState(false)
  const [report,set]=useState<Result>()
  const [failed,fail]=useState(false)
  useEffect(()=>{
    let live=true
    call<Result>("kamra.sarawat_manager.panel",{property,previous:previous?1:0})
      .then(res=>{if(live){set(res);fail(false)}})
      .catch(()=>{if(live){set(undefined);fail(true)}})
    return ()=>{live=false}
  },[property,updated,previous])
  const h=report?.hr,d=report?.devices,m=report?.monitor
  const warnings=Array.from(new Set([...(report?.warnings||[]),...(m?.alerts||[])]))
  return <section className="space-y-4 rounded-xl border bg-white p-5 text-sm" dir="rtl">
    <nav className="flex flex-wrap gap-4 font-semibold text-emerald-900">
      <Link to="/assistant?view=audit">المحاسبة والتدقيق</Link>
      <Link to="/cashier/custody">العهد</Link>

    </nav>
    {failed?<p role="alert">تعذّرت قراءة لوحة المدير. راجع الاتصال وصلاحية المالك.</p>:!report?<p>جارٍ تحميل المتابعة…</p>:<>
      <div className="rounded-lg bg-zinc-50 p-3">آخر فحص تلقائي بتوقيت اليمن · {stamp(m?.stamp)}
        {report.morning ? <p>آخر فحص لمهمة الإقفال الصباحي · {stamp(report.morning)}</p> :
          <p role="alert">لم يصل فحص حديث لمهمة الإقفال الصباحي. راجع الجدولة.</p>}
        {m?.last&&<p>آخر يوم مقفل {m.last.day} · مقبوضات الإقامة {m.last.totals.received.toLocaleString("en-US")} ريال · المتبقي {m.last.totals.due.toLocaleString("en-US")} ريال عند الفحص</p>}
      </div>
      {warnings.length>0&&<ul role="alert" className="list-inside list-disc rounded-lg bg-amber-50 p-3 text-amber-950">{warnings.map(w=><li key={w}>{w}</li>)}</ul>}
      <details><summary className="cursor-pointer font-semibold">الموارد البشرية والبصمة</summary>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="people-review" className="text-lg font-semibold">الموارد البشرية</h2>
        <select aria-label="فترة الحضور" className="rounded border p-2" value={Number(previous)} onChange={e=>{set(undefined);change(e.target.value==="1")}}>
          <option value="0">الشهر الحالي</option><option value="1">الشهر السابق</option>
        </select>
      </div>
      {d&&<details open><summary className="cursor-pointer font-medium">أجهزة البصمة المتصلة {d.online} من {d.total}</summary>
        <div className="mt-2 grid gap-2 sm:grid-cols-3">{[["آخر اتصال",d.last],["آخر دفعة بصمات",d.raw],["آخر حضور بمعرّف جهاز في HRMS",d.punch]].map(([label,value])=>
          <div key={label} className="rounded bg-zinc-50 p-3">{label}<div className="font-semibold">{stamp(value)}</div></div>)}</div>
        <p className="mt-2 text-xs">الأوقات بتوقيت النظام. وصول دفعة لا يثبت مطابقة كل حركة للموظف.</p>
      </details>}
      {h&&<>
        <p>الموظفون النشطون {h.active} · أرقام البصمة الفريدة {h.linked} · المكررة {h.duplicates} · دون وردية افتراضية {h.unassigned}</p>
        <p>طلبات إجازة مفتوحة {h.leave} · سلف مسودة {h.advances}</p>
        {h.expiry.map(([name,type,date],i)=><p key={i}>{name} · {type} · {date}</p>)}
        <details open><summary className="cursor-pointer font-medium">الحضور المعتمد والرواتب · {report.start} إلى {report.end}</summary>
          <p className="py-2">سجلات الحضور المعتمدة {h.attendance} · نقص البيانات لا يعني الغياب</p>
          {h.rows.length>0&&<div className="overflow-x-auto"><table className="w-full whitespace-nowrap text-right [&_td]:p-2 [&_th]:p-2 [&_tr]:border-b">
            <thead><tr>{["الموظف","حضور","غياب","إجازة","تأخير","خروج مبكر","ساعات إضافية"].map(t=><th key={t}>{t}</th>)}</tr></thead>
            <tbody>{h.rows.map((r,i)=><tr key={i}><td>{r.label}</td>{["present","absent","leave","late","early","extra"].map(k=><td key={k}>{r.stats?.[k]??"—"}</td>)}</tr>)}</tbody>
          </table></div>}
          {Object.entries(h.pay).map(([label,value])=><p key={label}>صافي مسيرات الرواتب · {label} · {value.toLocaleString("en-US")}</p>)}
          {!Object.keys(h.pay).length&&<p>لا توجد قسائم رواتب تنتهي في هذه الفترة.</p>}
        </details>
      </>}
    </details>
    </>}
  </section>
}
