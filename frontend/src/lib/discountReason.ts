// Match kamra.sarawat_discount_reason. The server checks again before posting.
export const reasonHint = "اشرح سبب الخصم بكلمتين مفيدتين على الأقل، مثل «تعطل المكيف». كلمة «خصم» وحدها لا تكفي."
const generic = new Set("approved by customer discount extra guest manager night no none only owner per reason special test yer اخر اخري استثنائي اضافي اعتماد الاداره الخصم الزبون السبب العميل الفندق المالك المدير النزيل الي بدون بسبب بطلب تخفيض تم تنزيل توجيه توجيهات حسب حسم خاص خصم خصمنا خصومات ذلك ريال سبب طلب عادي علي عن غير فقط في لا لسبب للزبون للعميل للنزيل مبلغ محدد مدير من موافقه نسبه نعم هذا يمني يوجد".split(" "))
export function clearReason(value: string) {
  const text = (value || "").normalize("NFKC").toLowerCase()
    .replace(/[\p{Mn}\p{Cf}ـ]/gu, "").replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
  const words = text.match(/[a-zء-غف-ي]+/g) || []
  const useful = new Set(words.filter(w => new Set(w).size > 1 && !generic.has(w)))
  return useful.size >= 2 && [...useful].join("").length >= 6
}
