import { walletNames } from "../lib/officialWallets"

export type Attribution = {
  cash:number; operations:number; handover:number
  items:{provider:string;amount:number;by:string;unit:string;voucher:string;origin:boolean}[]
}
const money=(value:number)=>Number(value).toLocaleString("en-US")+" ريال"

export default function ShiftAttribution({data}:{data?:Attribution}) {
  if (!data) return null
  return <section dir="rtl" className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-right text-sm text-zinc-900">
    <h3 className="font-semibold">العمليات المنسوبة للموظف</h3>
    <p>النقد المحصّل · {money(data.cash)}</p>
    {data.items.map(i=><p key={i.voucher}>
      {walletNames[i.provider]} · {money(i.amount)} · الوحدة {i.unit} · {i.origin ? "سوّاها "+i.by+" في وردية لاحقة" : "تسوية لوردية "+i.by+" السابقة"} · <bdi>{i.voucher}</bdi>
    </p>)}
    <div className="flex flex-wrap gap-x-6 gap-y-1 border-t border-emerald-200 pt-2 font-semibold">
      <span>إجمالي العمليات المنسوبة · {money(data.operations)}</span>
      <span>النقد المطلوب تسليمه · {money(data.handover)}</span>
    </div>
    <p className="text-xs text-zinc-700">تُحتسب الحوالة ضمن المقبوضات مرة واحدة في وردية التسوية. لا تُضاف إلى النقد المطلوب تسليمه.</p>
  </section>
}
