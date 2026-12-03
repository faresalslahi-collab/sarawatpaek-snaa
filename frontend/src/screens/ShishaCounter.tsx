import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { Button } from "../components/ui/button"
import { call, serverError } from "../lib/api"
import { useCashierAuth } from "../lib/cashierAuth"
import { billHtml, printThermal, type BillData } from "../lib/thermal"

type Item = { name: string; item_name: string; price: number }
type Catalog = { items: Item[]; pending: string[]; last_paid: string | null }
type Bill = { order: string; paid: boolean; posted?: boolean; total: number; items: { name: string; qty: number; amount: number }[] }
const api = "kamra.sarawat_shisha_sale"
const amount = (n: number) => n.toLocaleString("ar-YE") + " ريال"

export default function ShishaCounter() {
  const { ensureUnlocked } = useCashierAuth()
  const [catalog, setCatalog] = useState<Catalog>({ items: [], pending: [], last_paid: null })
  const [shiftOpen, setShiftOpen] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [basket, setBasket] = useState<Record<string, number>>({})
  const [bill, setBill] = useState<Bill | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const request = useRef("")
  const inFlight = useRef(false)

  const load = useCallback(async () => {
    const [menu, shift] = await Promise.all([
      call<Catalog>(api + ".counter"),
      call<{ session: { open: boolean } }>("kamra.sarawat_shisha_shift.current"),
    ])
    setCatalog(menu)
    setShiftOpen(shift.session.open)
    setLoaded(true)
  }, [])
  useEffect(() => { load().catch(e => setError(serverError(e))) }, [load])

  async function act(operation: () => Promise<void>) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError("")
    try { await operation() } catch (e) { setError(serverError(e)) }
    finally { inFlight.current = false; setBusy(false) }
  }
  function quantity(id: string, value: number) {
    request.current = ""
    setBasket(old => ({ ...old, [id]: Math.min(999, Math.max(0, value)) }))
  }
  function prepare() {
    return act(async () => {
      const items = Object.entries(basket).filter(([, qty]) => qty > 0)
        .map(([menu_item, qty]) => ({ menu_item, qty }))
      if (!request.current) request.current = crypto.randomUUID()
      setBill(await call<Bill>(api + ".prepare", { items, request_id: request.current }))
      await load()
    })
  }
  function collect() {
    if (!bill) return
    return act(async () => {
      await ensureUnlocked()
      try {
        setBill(await call<Bill>(api + ".collect", { order: bill.order, expected_total: bill.total }))
      } catch (failure) {
        const recovered = await call<Bill>(api + ".review", { order: bill.order }).catch(() => null)
        if (!recovered?.paid) throw failure
        setBill(recovered)
      }
      setBasket({})
      request.current = ""
      await load()
    })
  }

  return <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-4">
    <header className="flex items-center justify-between gap-4">
      <h1 className="text-xl font-bold">مبيعات الشيش</h1>
      <Link className="underline" to="/cashier">وردية صندوق الشيش</Link>
    </header>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {loaded && !shiftOpen && <p>افتح وردية صندوق الشيش لتسجيل البيع والتحصيل.</p>}
    {bill ? <section className="space-y-3 rounded-lg border bg-white p-4">
      <h2 className="font-semibold">{bill.paid ? "تم تحصيل الطلب نقدًا" : "مراجعة الطلب"}</h2>
      <ul>{bill.items.map(line => <li key={line.name} className="flex justify-between gap-4">
        <span>{line.name} × {line.qty}</span><span>{amount(line.amount)}</span>
      </li>)}</ul>
      <p className="font-semibold">إجمالي الطلب {amount(bill.total)}</p>
      {bill.paid && <p>{bill.posted ? "رُحّل القبض إلى ERPNext." : "القبض مسجّل في كمارا، وترحيله المحاسبي يحتاج إلى مراجعة."}</p>}
      <p className="break-all text-sm" dir="ltr">{bill.order}</p>
      {!bill.paid && <Button disabled={busy || !shiftOpen} onClick={collect}>تأكيد القبض النقدي</Button>}
      {bill.paid && <Button variant="outline" disabled={busy} onClick={() => act(async () => {
        const result = await call<{ unrouted: boolean; bill?: BillData }>(api + ".print_receipt", { order: bill.order })
        if (result.unrouted && result.bill) printThermal(bill.order, billHtml(result.bill))
      })}>طباعة الإيصال</Button>}
      <Button variant="outline" disabled={busy} onClick={() => { setBill(null); setBasket({}); request.current = "" }}>
        {bill.paid ? "بيع جديد" : "العودة إلى القائمة"}
      </Button>
    </section> : <>
      {catalog.last_paid && <Button variant="outline" disabled={busy}
        onClick={() => act(async () => setBill(await call<Bill>(api + ".review", { order: catalog.last_paid })))}>
        عرض آخر إيصال قبض
      </Button>}
      {catalog.pending.length > 0 && <section className="space-y-2">
        <h2 className="font-semibold">طلباتك بانتظار التحصيل</h2>
        {catalog.pending.map(order => <Button key={order} variant="outline" disabled={busy}
          onClick={() => act(async () => setBill(await call<Bill>(api + ".review", { order })))}>
          طلب {order.slice(-8)}
        </Button>)}
      </section>}
      <section className="space-y-2" aria-label="أصناف الشيش">
        {catalog.items.map(item => <div key={item.name} className="flex items-center justify-between gap-3 rounded-lg border bg-white p-3">
          <div><strong>{item.item_name}</strong><p>{amount(item.price)}</p></div>
          <div className="flex items-center gap-3">
            <Button variant="outline" aria-label={`تقليل ${item.item_name}`} disabled={busy || !basket[item.name]}
              onClick={() => quantity(item.name, (basket[item.name] || 0) - 1)}>−</Button>
            <span>{basket[item.name] || 0}</span>
            <Button variant="outline" aria-label={`إضافة ${item.item_name}`} disabled={busy || !shiftOpen}
              onClick={() => quantity(item.name, (basket[item.name] || 0) + 1)}>+</Button>
          </div>
        </div>)}
      </section>
      <Button disabled={busy || !shiftOpen || !Object.values(basket).some(qty => qty > 0)} onClick={prepare}>
        مراجعة الطلب قبل القبض
      </Button>
    </>}
  </main>
}
