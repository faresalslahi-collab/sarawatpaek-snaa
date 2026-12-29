import type { InvoiceData } from "../screens/FolioView"
import { receiptMoney } from "./SarawatPaymentSlip"

type Props = {
  estimate: NonNullable<InvoiceData["departureEstimate"]>
  folio: InvoiceData["folio"]
}

export function DepartureSummary({estimate,folio}:Props) {
  const {gross,paid,due,credit,pending_nights:nights,multiple} = estimate
  if (due == null || gross == null || paid == null || credit == null)
    return <p className="sv-estimate print:hidden">تعذّر تقدير المتبقي حتى المغادرة. راجع الرسوم قبل التحصيل.</p>
  if (!multiple && !nights?.length && nights !== null && folio.charges.length &&
      gross === folio.grand_total && paid === folio.payments_total &&
      due === Math.max(0,folio.balance) && credit === Math.max(0,-folio.balance)) return null

  const inCredit = credit > 0 && due === 0
  const label = multiple ? "المتبقي على جميع الفواتير" : "المتبقي على النزيل"
  return <section className="sv-estimate sv-stay-summary print:hidden" aria-label="تقدير المغادرة">
    <div className="sv-stay-top">
      <div>
        <strong>{inCredit ? "رصيد لصالح النزيل" : label} حتى المغادرة</strong>
        <span className="sv-forecast">تقديري</span>
        <div className="sv-stay-detail">
          {multiple ? "إجمالي فواتير الإقامة" : "إجمالي الإقامة"} {receiptMoney(gross)}
          {" · المدفوع "}{receiptMoney(paid)}
        </div>
      </div>
      <strong className="sv-stay-amount">{receiptMoney(inCredit ? credit : due)}</strong>
    </div>
    {credit > 0 && due > 0 && <div>رصيد دائن منفصل {receiptMoney(credit)}</div>}
    <div className="sv-included">يشمل هذا التقدير الرسوم المسجّلة{nights?.length ? " والليالي أدناه" : ""}.</div>
    {nights?.map(n=><div key={n.day} className="sv-night">
      <span>ليلة <bdi dir="ltr">{n.day}</bdi> · لم تُسجّل بعد</span>
      {n.discount > 0 && <span>قبل الخصم {receiptMoney(n.before)} · خصم {receiptMoney(n.discount)}</span>}
      <strong>{receiptMoney(n.total)}</strong>
    </div>)}
    {nights === null && <div>تعذّر مطابقة الليالي. راجع الرسوم قبل التحصيل.</div>}
    {!folio.charges.length && <div>لا توجد رسوم مسجّلة حتى الآن.</div>}
  </section>
}
