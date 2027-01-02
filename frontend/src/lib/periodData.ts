type Closing = {day:string; voucher:string; account:string; net:number}
export const departments = { rooms: "الغرف والأجنحة", majlis: "إيجار المجالس", tickets: "التذاكر", hall: "إيجار القاعة" }
export const statuses = { equal: "متطابق", review: "يحتاج مراجعة", empty: "صافي صفر", unavailable: "تعذرت المطابقة" }
export type Group = { amount: number; ledger: number | null; delta: number | null; state: keyof typeof statuses; unlinked: number | null }
export type Amounts = { received: number; refund: number; discount: number; allowance: number; due: number; credit: number }
export type Stay = Amounts & { stay: string; unit: string; code: string; nightly: number | null; offered: number | null; rental: number; folios: number; discrepancies: number; occupied: number }
export type Report = {
  openShifts?: {session:string; cashier:string}[]
  majlisPreview?: { total: number | null; rows: {stay:string; unit:string; due:number|null; end?:string|null; timing?:"overdue"|"review"|"scheduled"|"unknown"}[] }
  postAudit?: {closings?:Closing[];day:string;checked?:string;revenue?:number;advances?:number;settled?:number;issues:string[];pending:string[]}[]; activity: Activity; holds: string[]; day: string; dates: string[]; auto: boolean; occupied: number; totals: Amounts; rows: Stay[]
  books: { closings?:Closing[]; prior_room_corrections?:number; before_prior?:number; groups: Record<keyof typeof departments, Group>; verified: boolean; pending: number; unknown: number; other: number | null } }
export const tenders = {Cash:"نقد", JIB:"جيب", KURAIMI:"الكريمي", ONE_CASH:"ون كاش", other:"أخرى / مراجعة"}
export type Tender = keyof typeof tenders
export type Sector = keyof typeof departments
export type Activity = {
  revenue: number
  receipts: Record<Sector | "total", Record<Tender | "total", number>>
  hall: {event: string; collected: string; earned: string | null; mode: Tender; amount: number}[]
}
export type Span = {start: string; end: string}
export type Period = Span & Pick<Report,"books"|"activity"> & {payments: Record<Sector,Group>; current: string}
