import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowLeft, HandCoins, Instagram, Loader2, Phone, Search, Send, X } from 'lucide-react'
import { api } from '../api'
import { useAuth } from '../auth'
import { useI18n, type TKey } from '../i18n'
import { Button, Spinner, useToast } from '../components/ui'
import { Onboarding } from './Home'
import { META, ParcelList, STATUSES, fmtKg, useFail, type Parcel, type Status } from './Cargo'

type ClientInfo = {
  code: string; stats: Record<Status, number>; weights: Record<Status, number>
  contact: { id: number; name: string; channel: string; phone: string } | null
}
type Resp = { items: Parcel[]; total: number; client: ClientInfo | null }
const FIRST = 50
const MORE = 20

/** Barcha posilkalar: avval 50 ta, pastga aylantirganda 20 tadan. Mijoz kodi bilan qidirilsa — mijoz kartasi. */
export default function CargoParcels() {
  const { t } = useI18n()
  const toast = useToast()
  const fail = useFail()
  const { account } = useAuth()
  const [params, setParams] = useSearchParams()
  const [q, setQ] = useState(params.get('q') || '')
  const status = (params.get('status') || '') as Status | ''
  const batch = params.get('batch') || ''
  const [data, setData] = useState<Resp | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const sentinel = useRef<HTMLDivElement>(null)
  const seq = useRef(0)

  const query = useCallback((offset: number, limit: number) => {
    const p = new URLSearchParams({ account_id: String(account!.id), q: params.get('q') || '', status, batch, offset: String(offset), limit: String(limit) })
    return api.get<Resp>(`/api/cargo/parcels?${p}`)
  }, [account, params, status, batch])

  const reload = useCallback(() => {
    if (!account) return
    const my = ++seq.current
    query(0, Math.max(FIRST, data?.items.length || 0)).then(r => { if (my === seq.current) setData(r) }).catch(() => setData({ items: [], total: 0, client: null }))
  }, [account, query]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setData(null); reload() }, [account, params]) // eslint-disable-line react-hooks/exhaustive-deps

  // qidiruv maydoni -> URL (kechikish bilan)
  useEffect(() => {
    const h = setTimeout(() => {
      if ((params.get('q') || '') === q.trim()) return
      const next = new URLSearchParams(params)
      if (q.trim()) next.set('q', q.trim()); else next.delete('q')
      setParams(next, { replace: true })
    }, 350)
    return () => clearTimeout(h)
  }, [q]) // eslint-disable-line react-hooks/exhaustive-deps

  const more = useCallback(() => {
    if (!data || loadingMore || data.items.length >= data.total) return
    setLoadingMore(true)
    const my = seq.current
    query(data.items.length, MORE)
      .then(r => { if (my === seq.current) setData(d => d && { ...d, items: [...d.items, ...r.items.filter(x => !d.items.some(y => y.id === x.id))], total: r.total }) })
      .catch(() => {}).finally(() => setLoadingMore(false))
  }, [data, loadingMore, query])
  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver(e => { if (e[0].isIntersecting) more() }, { rootMargin: '400px' })
    io.observe(el)
    return () => io.disconnect()
  }, [more])

  if (!account) return <Onboarding />

  const setFilter = (key: 'status' | 'batch', v: string) => {
    const next = new URLSearchParams(params)
    if (v && params.get(key) !== v) next.set(key, v); else next.delete(key)
    setParams(next, { replace: true })
  }
  const change = async (body: Record<string, unknown>, st: Status, confirmText?: string) => {
    if (confirmText && !confirm(confirmText)) return
    try {
      const r = await api.post<{ changed: number }>('/api/cargo/status', { account_id: account.id, status: st, ...body })
      toast(t('cargo.changed', { n: r.changed }))
      reload()
    } catch (e) { fail(e) }
  }

  const c = data?.client
  const arrived = c?.stats.arrived || 0
  const clientTotal = c ? STATUSES.reduce((a, s) => a + c.stats[s], 0) : 0
  const clientKg = c ? STATUSES.reduce((a, s) => a + c.weights[s], 0) : 0

  return (
    <>
      <div className="mb-5 flex items-center gap-3">
        <Link to="/app/cargo" className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-line bg-white text-ink-2 hover:bg-soft"><ArrowLeft className="h-5 w-5" /></Link>
        <div className="min-w-0">
          <h1 className="text-[22px] font-bold tracking-tight">{t('cargo.parcels')}</h1>
          <p className="text-[13px] text-ink-3">{data ? t('cargo.shown', { a: data.items.length, b: data.total }) : '…'}</p>
        </div>
      </div>

      {/* qidiruv va filtrlar */}
      <div className="mb-4 flex flex-col gap-2.5 lg:flex-row lg:items-center">
        <div className="relative flex-1">
          <Search className="absolute left-3.5 top-3 h-4 w-4 text-ink-4" />
          <input autoFocus className="input h-10 pl-10 pr-9" placeholder={t('cargo.search_full')} value={q} onChange={e => setQ(e.target.value)} />
          {q && <button onClick={() => setQ('')} className="absolute right-2.5 top-2.5 rounded-md p-0.5 text-ink-4 hover:bg-soft hover:text-ink"><X className="h-4 w-4" /></button>}
        </div>
        <div className="scrollbar-thin flex gap-1.5 overflow-x-auto">
          {STATUSES.map(s => {
            const M = META[s], on = status === s
            return (
              <button key={s} onClick={() => setFilter('status', s)}
                className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3 text-[12.5px] font-semibold transition ${on ? 'border-ink bg-ink text-white' : 'border-line bg-white text-ink-2 hover:border-[#cfcfd6]'}`}>
                <M.icon className="h-3.5 w-3.5" />{t(`cargo.s.${s}` as TKey)}
              </button>
            )
          })}
          {batch && <button onClick={() => setFilter('batch', '')} className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border border-ink bg-ink px-3 text-[12.5px] font-semibold text-white">{t('cargo.batch')} {batch}<X className="h-3.5 w-3.5" /></button>}
        </div>
      </div>

      {/* mijoz kartasi: kod bilan qidirilganda */}
      {c && (
        <div className="mb-4 flex flex-col gap-4 rounded-2xl border border-line bg-white p-4 sm:flex-row sm:items-center sm:p-5">
          <div className="flex min-w-0 flex-1 items-center gap-3.5">
            <span className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-ink text-[18px] font-bold text-white">
              {(c.contact?.name || c.code).replace('@', '').slice(0, 1).toUpperCase()}
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 truncate text-[17px] font-bold">
                {c.contact ? <Link to={`/app/inbox?c=${c.contact.id}`} className="truncate hover:text-brand-700">{c.contact.name || c.code}</Link> : t('cargo.unknown_client')}
                {c.contact?.channel === 'tg' && <Send className="h-4 w-4 shrink-0 text-[#229ED9]" />}
                {c.contact?.channel === 'ig' && <Instagram className="h-4 w-4 shrink-0 text-[#dd2a7b]" />}
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-ink-3">
                <span className="font-mono font-semibold text-ink-2">{c.code}</span>
                {c.contact?.phone && <span className="inline-flex items-center gap-1"><Phone className="h-3 w-3" />{c.contact.phone}</span>}
                <span>{t('cargo.client_total', { n: clientTotal, kg: fmtKg(clientKg) })}</span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {STATUSES.filter(s => c.stats[s]).map(s => (
                  <span key={s} className={`chip ${META[s].tone}`}>{t(`cargo.s.${s}` as TKey)} · {c.stats[s]}</span>
                ))}
              </div>
            </div>
          </div>
          <Button disabled={!arrived} onClick={() => change({ client_code: c.code, from_status: 'arrived' }, 'delivered',
            t('cargo.give_confirm', { n: arrived, code: c.code }))}>
            <HandCoins className="h-4 w-4" />{t('cargo.give_all', { n: arrived })}
          </Button>
        </div>
      )}

      <section className="overflow-hidden rounded-2xl border border-line bg-white">
        {data === null ? <Spinner /> : (
          <ParcelList items={data.items} onStatus={(p, st) => change({ parcel_id: p.id }, st)} onDeleted={reload} onBatch={b => setFilter('batch', b)} />
        )}
        <div ref={sentinel} />
        {loadingMore && <div className="flex justify-center border-t border-line py-4"><Loader2 className="h-5 w-5 animate-spin text-ink-4" /></div>}
        {data && data.items.length > 0 && data.items.length >= data.total && (
          <div className="border-t border-line py-3 text-center text-[12px] text-ink-4">{t('cargo.end', { n: data.total })}</div>
        )}
      </section>
    </>
  )
}
