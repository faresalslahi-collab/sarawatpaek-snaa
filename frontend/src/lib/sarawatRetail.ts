// Switch the final site only when the server supplies its exact-site opt-in.
const testHosts = new Set(["sarawatpark-test.nvi.frappe.cloud"])
const host = typeof window === "undefined" ? "" : window.location.hostname
const finalRetail = host === "sarawatpark-final.frappe.cloud" &&
  (window as Window & { kamra_sarawat_retail?: boolean }).kamra_sarawat_retail === true
export const officialHallVenue = host === "sarawatpark-official.nvi.frappe.cloud"
  ? (window as Window & { kamra_hall_venue?: string }).kamra_hall_venue : undefined
export const sarawatHallRental = finalRetail || !!officialHallVenue

export const sarawatRetail = testHosts.has(host) ||
  finalRetail ||
  (import.meta.env.DEV && ["localhost", "127.0.0.1"].includes(host))

export const isShishaCashier = (roles: string[]) =>
  finalRetail && !roles.includes("Administrator") && !roles.includes("System Manager") && roles.includes("أمين صندوق شيش السروات")

export const retailActivities = {
  grocery: "البقالة",
  shisha: "الشيش",
  laundry: "المغسلة",
  admission: "المجالس العامة والتذاكر",
} as const

export type ERPDirectCounter = "grocery" | "laundry"

export function erpCounterURL(activity?: string): string | null {
  if (!import.meta.env.PROD || !sarawatRetail) return null
  if (activity === "grocery") {
    return finalRetail ? "/desk/selling/point-of-sale?sarawat_counter=grocery" : "/desk/selling/point-of-sale"
  }
  return activity === "laundry" && finalRetail ? "/desk/selling/point-of-sale?sarawat_counter=laundry" : null
}

export function erpCounterActivity(name: string): ERPDirectCounter | undefined {
  if (name === retailActivities.grocery && erpCounterURL("grocery")) return "grocery"
  if (name === retailActivities.laundry && erpCounterURL("laundry")) return "laundry"
}

export const counterHref = (name: string) => {
  const activity = Object.entries(retailActivities).find(([, title]) => title === name)?.[0]
  return activity ? `/pos/${activity}` : "/pos"
}

export function counterTitle(activity: string) {
  return Object.entries(retailActivities).find(([key]) => key === activity)?.[1]
}

export function retailCounter(name: string, kitchenMode?: string) {
  return kitchenMode === "No kitchen" && counterHref(name) !== "/pos"
}

const retailLabels: Record<string, [string, string]> = {
  "F&B": ["Point of Sale", "نقاط البيع"],
  "F&B Dashboard": ["Outlet overview", "لوحة المنافذ"],
  "Restaurant POS": ["Point of Sale", "نقاط البيع"],
  "Restaurant and POS": ["Point of Sale", "نقاط البيع"],
  "Food & Beverage": ["Outlet charge", "رسوم منفذ"],
  "Decide if the guest can charge the restaurant, laundry and minibar to the room.": [
    "Decide whether the guest can charge purchases and services to the room.",
    "حدّد ما إذا كان يمكن للضيف تحميل مشتريات المنافذ والخدمات على الغرفة.",
  ],
  "Restaurant, laundry and minibar go on the guest's bill.": [
    "Purchases and services at eligible outlets go on the guest's bill.",
    "تضاف مشتريات المنافذ والخدمات المسموح بها إلى فاتورة الضيف.",
  ],
  "Sales counters": ["Sales counters", "منافذ البيع"],
  "Sales counters, items and receipts.": ["Sales counters, items and receipts.", "منافذ البيع والأصناف والإيصالات."],
  "Direct sale": ["Direct sale", "بيع مباشر"],
  "Make a sale": ["Make a sale", "إجراء عملية بيع"],
  "Edit sales items": ["Edit sales items", "تحرير أصناف البيع"],
  "Wedding Hall": ["Wedding Hall", "قاعة الأفراح"],
  "Hall bookings": ["Hall bookings", "حجوزات القاعة"],
  "Hall bookings, quotations and events.": ["Hall bookings, quotations and events.", "حجوزات القاعة وعروض الأسعار والمناسبات."],
  "This sales counter is not available to your account.": ["This sales counter is not available to your account.", "منفذ البيع هذا غير متاح لحسابك."],
  "No sales counters are assigned to you.": ["No sales counters are assigned to you.", "لا توجد منافذ بيع مخصصة لحسابك."],
  "Scan barcode or search by item name": ["Scan barcode or search by item name", "امسح الباركود أو ابحث باسم الصنف"],
  "No active item matches this barcode.": ["No active item matches this barcode.", "لا يوجد صنف مطابق لهذا الباركود."],
  "This barcode matches multiple items. Choose an item from the list.": ["This barcode matches multiple items. Choose an item from the list.", "هذا الباركود مرتبط بأكثر من صنف. اختر الصنف من القائمة."],
  "Item added to basket": ["Item added to basket", "تمت إضافة الصنف للسلة"],
  "Open a session for your shift (that is the till). Guest payments and POS bills post here automatically while the till is open - take them on Front Desk or Restaurant, not on this page. Use Paid out and Cash drop for cash leaving the drawer, then count and close.": [
    "Open a till session for your shift. Take guest payments at the front desk and sales at the assigned counter. They post to the open till automatically. Count and close at the end of the shift.",
    "افتح جلسة صندوق لورديتك. حصّل دفعات النزلاء من الاستقبال والمبيعات من المنفذ المخصص، فتُرحّل إلى الصندوق المفتوح تلقائيًا. اجرد الصندوق وأقفله عند نهاية الوردية.",
  ],
}

export function retailLabel(source: string, language: string): string | undefined {
  if (!sarawatRetail && !(officialHallVenue && ["Wedding Hall", "Hall bookings"].includes(source))) return
  const labels = Object.hasOwn(retailLabels, source) ? retailLabels[source] : undefined
  return labels?.[language === "ar" ? 1 : 0]
}
