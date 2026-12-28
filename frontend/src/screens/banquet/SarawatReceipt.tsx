import type { ReceiptDocument } from "../../lib/api"

export function publicField(value: unknown) {
  const s = String(value ?? "").trim()
  return !s || /[@＠]/.test(s) ? "—" : s
}

export function HallBrand() {
  return <header className="sp-brand">
    <img src="/assets/kamra/images/sarawat-statement-logo.png" alt="السروات بارك" width="108" height="67" />
    <div><strong>فندق ومنتجع السروات بارك</strong><small>صنعاء · اليمن</small></div>
  </header>
}

export function SarawatReceipt({doc, method, money, slot, kind}: {
  doc: ReceiptDocument; method: string; money: (n:number)=>string; slot:string; kind:string
}) {
  const {header:h, receipt:r, running:b, event:e} = doc
  const title = r.kind === "Refund" ? "سند استرداد" : "سند قبض"
  const details = [
    ["اسم العميل", doc.customer.name], ["رقم الحجز", e.function],
    ["القاعة", String(e.venue || "").replace(/^فندق ومنتجع السروات بارك\s*[-–]\s*/, "")],
    ["تاريخ المناسبة", e.event_date], ["المناسبة", e.event_type === "Wedding" ? "زفاف" : e.event_name || e.event_type],
    ["الفترة", e.session === "Evening" ? "مساءً" : e.session === "Morning" ? "صباحًا" : slot],
  ]
  return <article data-hall-print="receipt" dir="rtl" lang="ar" className="sp-paper">
    <HallBrand />
    <div className="sp-row sp-title"><h1>{title} · حجز القاعة</h1><bdi>{h.date}</bdi></div>
    <div>رقم السند　<bdi dir="ltr">{publicField(h.receipt_no)}</bdi></div>
    <dl className="sp-data">{details.map(([k,v]) => <div key={k}><dt>{k}</dt><dd><bdi>{publicField(v)}</bdi></dd></div>)}</dl>
    <section className="sp-sum">
      <div className="sp-row"><span>{publicField(kind)} · {publicField(method)}</span><strong><bdi>{money(r.amount)}</bdi></strong></div>
      <p>{publicField(h.amount_in_words)}</p>
    </section>
    <dl>{[["إجمالي الحجز",b.grand_total],["المستلم حتى تاريخه",b.received],
      ...(b.deposit_held > 0 ? [["تأمين مسترد محتجز",b.deposit_held]] : []),
      ["الرصيد المستحق",b.balance_due]].map(([k,v])=>
        <div key={k} className="sp-row sp-line"><dt>{k}</dt><dd><bdi>{money(Number(v))}</bdi></dd></div>)}</dl>
    <footer><span>توقيع العميل</span><span>توقيع أمين الصندوق</span></footer>
  </article>
}
