export function ExpectedDue({ value }: { value?: number | null }) {
  if (value == null || !Number.isFinite(value))
    return <span dir="rtl" className="font-semibold text-amber-800">تعذر حساب المتبقي، راجع الفاتورة</span>
  return <span dir="rtl" className="font-semibold tabular-nums" style={{ color: value > 0 ? "#b91c1c" : undefined }}>
    المتبقي المتوقع <bdi>{value.toLocaleString("en-US")}</bdi> ريال
  </span>
}
