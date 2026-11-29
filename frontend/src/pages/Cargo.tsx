import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight, BellRing, Boxes, CheckCircle2, ChevronDown, Copy, Factory, FileSpreadsheet, Instagram, MapPin, Package, Plus, Search, Send, Settings2, Trash2, Truck, Upload, UsersRound, X } from 'lucide-react'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import { useI18n, useTimeAgo, type TKey } from '../i18n'
import { Button, Modal, Spinner, Toggle, useToast } from '../components/ui'
import { Onboarding } from './Home'

export type Status = 'china' | 'transit' | 'arrived' | 'delivered'
type Tariff = { id?: string; name: string; per_kg: number | string; min_kg: number | string; days: string }
type CargoSettings = { enabled: boolean; prefix: string; address: string; city: string; currency: string; tariffs: Tariff[] }
type Batch = { batch: string; count: number; weight: number; status: Status; statuses: Record<string, number>; updated_at: string | null }
export type Overview = { settings: CargoSettings; statuses: Status[]; stats: Record<Status, number>; weights?: Record<Status, number>; batches: Batch[] }
export type Parcel = { id: number; track: string; code: string; weight: number | null; batch: string; status: Status; status_at: string | null
  notified: boolean; contact: { id: number; name: string; channel: string } | null }
type Preview = { columns: string[]; preview: string[][]; rows: number; guess: Partial<Record<'track' | 'code' | 'weight' | 'name' | 'phone', number>>; looks_clients?: boolean }

export const STATUSES: Status[] = ['china', 'transit', 'arrived', 'delivered']
export const META: Record<Status, { icon: typeof Truck; tone: string; bar: string }> = {
  china: { icon: Factory, tone: 'bg-amber-50 text-amber-700', bar: 'bg-amber-400' },
  transit: { icon: Truck, tone: 'bg-sky-50 text-sky-700', bar: 'bg-sky-500' },
  arrived: { icon: MapPin, tone: 'bg-emerald-50 text-emerald-700', bar: 'bg-emerald-500' },
  delivered: { icon: CheckCircle2, tone: 'bg-[#f1f1f4] text-ink-3', bar: 'bg-ink-4' },
}
export const fmtKg = (n: number) => (Math.round(n * 10) / 10).toLocaleString('ru-RU')

export function useFail() {
  const { t } = useI18n()
  const toast = useToast()
  return (e: unknown) => {
    const code = e instanceof ApiError ? e.code : ''
    toast(code.startsWith('cargo_') || code === 'bad_file' ? t(`err.${code}` as TKey) : t('common.error'), 'error')
  }
}

export function StatusSelect({ value, onChange, small }: { value: Status; onChange: (s: Status) => void; small?: boolean }) {
  const { t } = useI18n()
  const Icon = META[value].icon
  return (
    <span className={`relative inline-flex shrink-0 items-center rounded-full font-semibold ${META[value].tone} ${small ? 'h-6 text-[11.5px]' : 'h-8 text-[12.5px]'}`}
      onClick={e => e.stopPropagation()}>
      <Icon className={`pointer-events-none absolute ${small ? 'left-2 h-3 w-3' : 'left-2.5 h-3.5 w-3.5'}`} />
      <select value={value} onChange={e => onChange(e.target.value as Status)}
        className={`h-full cursor-pointer appearance-none rounded-full bg-transparent font-semibold outline-none ${small ? 'pl-6 pr-6' : 'pl-8 pr-7'}`}>
        {STATUSES.map(s => <option key={s} value={s}>{t(`cargo.s.${s}` as TKey)}</option>)}
      </select>
      <ChevronDown className={`pointer-events-none absolute ${small ? 'right-1.5 h-3 w-3' : 'right-2 h-3.5 w-3.5'} opacity-70`} />
    </span>
  )
}

function SettingsModal({ accountId, s, onClose, onSaved }: { accountId: number; s: CargoSettings; onClose: () => void; onSaved: (o: Overview) => void }) {
  const { t } = useI18n()
  const fail = useFail()
  const [f, setF] = useState<CargoSettings>({ ...s, enabled: true, tariffs: s.tariffs.length ? s.tariffs : [{ name: 'Авиа', per_kg: '', min_kg: 1, days: '10–14' }] })
  const [busy, setBusy] = useState(false)
  const setT = (i: number, p: Partial<Tariff>) => setF(x => ({ ...x, tariffs: x.tariffs.map((r, j) => (j === i ? { ...r, ...p } : r)) }))
  const save = async () => {
    setBusy(true)
    try { onSaved(await api.put<Overview>('/api/cargo/settings', { account_id: accountId, ...f, tariffs: f.tariffs.filter(r => r.name || r.per_kg) })) }
    catch (e) { fail(e) } finally { setBusy(false) }
  }
  return (
    <Modal open onClose={onClose} title={t('cargo.settings')} wide>
      <div className="space-y-5">
        <label className="flex items-center justify-between gap-4 rounded-2xl border border-line px-4 py-3">
          <span><span className="block text-[14px] font-semibold">{t('cargo.enabled')}</span><span className="block text-[12px] text-ink-3">{t('cargo.enabled_d')}</span></span>
          <Toggle checked={f.enabled} onChange={v => setF({ ...f, enabled: v })} />
        </label>
        <div className="grid grid-cols-3 gap-3">
          <label><span className="label">{t('cargo.prefix')}</span><input className="input font-mono uppercase" maxLength={5} value={f.prefix} onChange={e => setF({ ...f, prefix: e.target.value.toUpperCase().replace(/[^A-Z]/g, '') })} /></label>
          <label><span className="label">{t('cargo.city')}</span><input className="input" value={f.city} onChange={e => setF({ ...f, city: e.target.value })} /></label>
          <label><span className="label">{t('cargo.currency')}</span><input className="input" value={f.currency} onChange={e => setF({ ...f, currency: e.target.value })} /></label>
        </div>
        <p className="-mt-3 text-[12px] text-ink-4">{t('cargo.prefix_d', { code: `${f.prefix || 'CF'}-1001` })}</p>
        <label className="block"><span className="label">{t('cargo.address')}</span>
          <textarea rows={3} className="input resize-y font-mono text-[13px]" value={f.address} placeholder={'广州市白云区 ... {code}\n电话 138...'} onChange={e => setF({ ...f, address: e.target.value })} />
          <span className="mt-1 block text-[12px] text-ink-4">{t('cargo.address_d')}</span>
        </label>
        <div>
          <span className="label">{t('cargo.tariffs')}</span>
          <div className="space-y-2">
            <div className="grid grid-cols-[1.4fr_1fr_1fr_1fr_32px] gap-2 px-1 text-[11.5px] font-semibold text-ink-4">
              <span>{t('cargo.t_name')}</span><span>{t('cargo.t_kg', { cur: f.currency })}</span><span>{t('cargo.t_min')}</span><span>{t('cargo.t_days')}</span><span />
            </div>
            {f.tariffs.map((r, i) => (
              <div key={i} className="grid grid-cols-[1.4fr_1fr_1fr_1fr_32px] gap-2">
                <input className="input" value={r.name} placeholder="Авиа" onChange={e => setT(i, { name: e.target.value })} />
                <input className="input" inputMode="decimal" value={r.per_kg} placeholder="9.5" onChange={e => setT(i, { per_kg: e.target.value })} />
                <input className="input" inputMode="decimal" value={r.min_kg} placeholder="1" onChange={e => setT(i, { min_kg: e.target.value })} />
                <input className="input" value={r.days} placeholder="10–14" onChange={e => setT(i, { days: e.target.value })} />
                <button onClick={() => setF({ ...f, tariffs: f.tariffs.filter((_, j) => j !== i) })} className="grid place-items-center rounded-lg text-ink-4 hover:bg-soft hover:text-brand-600"><Trash2 className="h-4 w-4" /></button>
              </div>
            ))}
            {f.tariffs.length < 10 && <button onClick={() => setF({ ...f, tariffs: [...f.tariffs, { name: '', per_kg: '', min_kg: '', days: '' }] })}
              className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-brand-700 hover:underline"><Plus className="h-4 w-4" />{t('cargo.t_add')}</button>}
          </div>
          <p className="mt-2 text-[12px] text-ink-4">{t('cargo.tariffs_d')}</p>
        </div>
        <Button className="w-full" loading={busy} onClick={save}>{t('common.save')}</Button>
      </div>
    </Modal>
  )
}

export function ImportModal({ accountId, onClose, onDone, kind: initialKind = 'parcels' }: { accountId: number; onClose: () => void; onDone: (o: Overview) => void; kind?: 'parcels' | 'clients' }) {
  const [kind, setKind] = useState(initialKind)
  const cols = kind === 'clients' ? (['code', 'name', 'phone'] as const) : (['track', 'code', 'weight'] as const)
  const need = kind === 'clients' ? 'code' : 'track'
  const { t } = useI18n()
  const toast = useToast()
  const fail = useFail()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [pre, setPre] = useState<Preview | null>(null)
  const [map, setMap] = useState<Partial<Record<'track' | 'code' | 'weight' | 'name' | 'phone', number>>>({})
  const [batch, setBatch] = useState('')
  const [status, setStatus] = useState<Status>('china')
  const [busy, setBusy] = useState(false)
  const form = (extra: Record<string, string>) => {
    const fd = new FormData()
    fd.append('account_id', String(accountId))
    fd.append('file', file!)
    fd.append('kind', kind)
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v))
    return fd
  }
  const pick = async (f: File, k = kind) => {
    setFile(f); setBusy(true)
    try {
      const fd = new FormData(); fd.append('account_id', String(accountId)); fd.append('file', f); fd.append('kind', k)
      const p = await api.post<Preview>('/api/cargo/import', fd)
      setPre(p); setMap(p.guess)
    } catch (e) { fail(e); setFile(null) } finally { setBusy(false) }
  }
  const run = async () => {
    setBusy(true)
    try {
      const r = await api.post<Overview & { created: number; updated: number }>('/api/cargo/import', form({ mapping: JSON.stringify(map), batch, status }))
      toast(t('cargo.imported', { a: r.created, b: r.updated }))
      onDone(r)
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const col = (key: 'track' | 'code' | 'weight' | 'name' | 'phone') => (
    <label key={key}><span className="label">{t(`cargo.col_${key}` as TKey)}</span>
      <select className="input" value={map[key] ?? ''} onChange={e => setMap({ ...map, [key]: e.target.value === '' ? undefined : Number(e.target.value) })}>
        <option value="">—</option>
        {pre!.columns.map((c, i) => <option key={i} value={i}>{c || `#${i + 1}`}</option>)}
      </select>
    </label>
  )
  return (
    <Modal open onClose={onClose} title={t(kind === 'clients' ? 'cargo.import_clients' : 'cargo.import')} wide>
      <input ref={input} type="file" accept=".xlsx,.csv" className="hidden" onChange={e => e.target.files?.[0] && pick(e.target.files[0])} />
      {!pre ? (
        <button onClick={() => input.current?.click()} disabled={busy}
          className="flex w-full flex-col items-center rounded-2xl border-2 border-dashed border-line px-6 py-10 text-center hover:border-brand-300 hover:bg-brand-50/30">
          {busy ? <Spinner /> : <FileSpreadsheet className="h-9 w-9 text-emerald-600" />}
          <span className="mt-3 text-[15px] font-bold">{t('cargo.import_pick')}</span>
          <span className="mt-1 text-[12.5px] text-ink-3">{t(kind === 'clients' ? 'cargo.import_clients_d' : 'cargo.import_d')}</span>
        </button>
      ) : (
        <div className="space-y-5">
          {pre.looks_clients && kind === 'parcels' && (
            <div className="flex flex-col gap-2.5 rounded-xl bg-amber-50 px-4 py-3 text-[13px] text-amber-900 sm:flex-row sm:items-center">
              <span className="flex-1">{t('cargo.looks_clients')}</span>
              <Button size="sm" variant="secondary" onClick={() => { setKind('clients'); pick(file!, 'clients') }}>{t('cargo.as_clients')}</Button>
            </div>
          )}
          <div className="flex items-center gap-2 text-[13px] text-ink-3"><FileSpreadsheet className="h-4 w-4 text-emerald-600" /><b className="text-ink">{file?.name}</b> · {t('cargo.rows', { n: pre.rows })}</div>
          <div className="scrollbar-thin overflow-x-auto rounded-xl border border-line">
            <table className="w-full text-[12px]">
              <thead className="bg-soft"><tr>{pre.columns.map((c, i) => (
                <th key={i} className={`whitespace-nowrap px-2.5 py-1.5 text-left font-semibold ${Object.values(map).includes(i) ? 'text-brand-700' : 'text-ink-3'}`}>{c || `#${i + 1}`}</th>))}</tr></thead>
              <tbody>{pre.preview.map((r, i) => <tr key={i} className="border-t border-line">{pre.columns.map((_, j) => <td key={j} className="whitespace-nowrap px-2.5 py-1.5 font-mono">{r[j]}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <div className="grid grid-cols-3 gap-3">{cols.map(col)}</div>
          {kind === 'parcels' && <div className="grid grid-cols-2 gap-3">
            <label><span className="label">{t('cargo.batch')}</span><input className="input" value={batch} placeholder="45" onChange={e => setBatch(e.target.value)} /></label>
            <label><span className="label">{t('cargo.status')}</span>
              <select className="input" value={status} onChange={e => setStatus(e.target.value as Status)}>
                {STATUSES.map(s => <option key={s} value={s}>{t(`cargo.s.${s}` as TKey)}</option>)}
              </select></label>
          </div>}
          <Button className="w-full" loading={busy} disabled={map[need] === undefined} onClick={run}><Upload className="h-4 w-4" />{t(kind === 'clients' ? 'cargo.import_clients_go' : 'cargo.import_go', { n: pre.rows })}</Button>
        </div>
      )}
    </Modal>
  )
}

export default function Cargo() {
  const { t } = useI18n()
  const ago = useTimeAgo()
  const toast = useToast()
  const fail = useFail()
  const { account, refresh } = useAuth()
  const [o, setO] = useState<Overview | null>(null)
  const [parcels, setParcels] = useState<{ items: Parcel[]; total: number } | null>(null)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<{ status?: Status; batch?: string }>({})
  const nav = useNavigate()
  const [modal, setModal] = useState<'' | 'settings' | 'import'>('')

  const loadParcels = useCallback(() => {
    if (!account) return
    const p = new URLSearchParams({ account_id: String(account.id), limit: '10', status: filter.status || '', batch: filter.batch || '' })
    api.get<{ items: Parcel[]; total: number }>(`/api/cargo/parcels?${p}`).then(setParcels).catch(() => setParcels({ items: [], total: 0 }))
  }, [account, filter])
  useEffect(() => { if (account) api.get<Overview>(`/api/cargo?account_id=${account.id}`).then(setO).catch(() => {}) }, [account])
  useEffect(() => { const h = setTimeout(loadParcels, 250); return () => clearTimeout(h) }, [loadParcels])

  if (!account) return <Onboarding />
  if (!o) return <Spinner />
  const update = (next: Overview) => { setO(next); loadParcels() }

  const setStatus = async (body: { batch?: string; parcel_id?: number }, status: Status, count: number) => {
    if (count > 1 && !confirm(t('cargo.confirm', { n: count, s: t(`cargo.s.${status}` as TKey) }))) return
    try {
      const r = await api.post<Overview & { changed: number }>('/api/cargo/status', { account_id: account.id, status, ...body })
      update(r)
      toast(t('cargo.changed', { n: r.changed }))
    } catch (e) { fail(e) }
  }

  const modals = <>
    {modal === 'settings' && <SettingsModal accountId={account.id} s={o.settings} onClose={() => setModal('')}
      onSaved={r => { update(r); setModal(''); refresh(); toast(t('common.saved')) }} />}
    {modal === 'import' && <ImportModal accountId={account.id} onClose={() => setModal('')} onDone={r => { update(r); setModal('') }} />}
  </>

  /* ---------- yoqilmagan: tanishtiruv ---------- */
  if (!o.settings.enabled) return (
    <>
      <div className="relative mx-auto max-w-3xl overflow-hidden rounded-[28px] border border-line bg-white px-6 py-10 text-center sm:px-12">
        <div className="pointer-events-none absolute -left-16 -top-20 h-56 w-56 rounded-full bg-amber-100/70 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -right-10 h-56 w-56 rounded-full bg-emerald-100/70 blur-3xl" />
        <div className="relative">
          <span className="mx-auto grid h-16 w-16 place-items-center rounded-[22px] bg-gradient-to-br from-[#f59e0b] to-[#ea580c] text-white shadow-[0_16px_30px_-14px_rgba(234,88,12,.7)]"><Boxes className="h-8 w-8" /></span>
          <h1 className="mt-5 text-[26px] font-extrabold tracking-tight">{t('cargo.intro_t')}</h1>
          <p className="mx-auto mt-2 max-w-lg text-[14.5px] text-ink-3">{t('cargo.sub')}</p>
          <div className="mt-8 grid gap-3 text-left sm:grid-cols-4">
            {STATUSES.map((s, i) => {
              const M = META[s]
              return (
                <div key={s} className="relative rounded-2xl border border-line bg-white/80 p-4">
                  <span className={`grid h-9 w-9 place-items-center rounded-xl ${M.tone}`}><M.icon className="h-[18px] w-[18px]" /></span>
                  <div className="mt-2.5 text-[13.5px] font-bold">{t(`cargo.s.${s}` as TKey)}</div>
                  {i < 3 && <ArrowRight className="absolute -right-2.5 top-1/2 hidden h-5 w-5 -translate-y-1/2 rounded-full bg-white text-ink-4 sm:block" />}
                </div>
              )
            })}
          </div>
          <ul className="mx-auto mt-7 max-w-xl space-y-2.5 text-left text-[14px] text-ink-2">
            {(['cargo.f1', 'cargo.f2', 'cargo.f3', 'cargo.f4'] as TKey[]).map(k => <li key={k} className="flex gap-2.5"><CheckCircle2 className="mt-0.5 h-[18px] w-[18px] shrink-0 text-emerald-500" />{t(k)}</li>)}
          </ul>
          <Button size="lg" className="mt-8" onClick={() => setModal('settings')}><Settings2 className="h-4 w-4" />{t('cargo.enable')}</Button>
        </div>
      </div>
      {modals}
    </>
  )

  const total = STATUSES.reduce((a, s) => a + o.stats[s], 0)
  const totalKg = STATUSES.reduce((a, s) => a + (o.weights?.[s] || 0), 0)
  const pickStatus = (s: Status) => setFilter(f => ({ ...f, status: f.status === s ? undefined : s }))
  const pickBatch = (b: string) => setFilter(f => ({ ...f, batch: f.batch === b ? undefined : b }))
  const openAll = (query: string) => {
    const p = new URLSearchParams(Object.entries({ q: query.trim(), status: filter.status || '', batch: filter.batch || '' }).filter(([, v]) => v))
    nav(`/app/cargo/parcels${p.toString() ? `?${p}` : ''}`)
  }

  return (
    <>
      {/* sarlavha */}
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center">
        <div className="flex flex-1 items-center gap-3.5">
          <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-[#f59e0b] to-[#ea580c] text-white shadow-[0_12px_24px_-12px_rgba(234,88,12,.7)]"><Boxes className="h-6 w-6" /></span>
          <div className="min-w-0">
            <h1 className="text-[24px] font-bold tracking-tight">{t('cargo.title')}</h1>
            <p className="truncate text-[13px] text-ink-3">
              {t('cargo.summary', { n: total, kg: fmtKg(totalKg), b: o.batches.length })} · {o.settings.prefix}-XXXX · {o.settings.city}
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => nav('/app/cargo/clients')}><UsersRound className="h-4 w-4" />{t('cargo.clients')}</Button>
          <Button variant="secondary" onClick={() => setModal('settings')}><Settings2 className="h-4 w-4" /><span className="hidden sm:inline">{t('cargo.settings')}</span></Button>
          <Button onClick={() => setModal('import')}><Upload className="h-4 w-4" />{t('cargo.import')}</Button>
        </div>
      </div>

      {/* status zanjiri */}
      <section className="mb-6 grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {STATUSES.map((s, i) => {
          const M = META[s], on = filter.status === s
          const pct = total ? Math.round((o.stats[s] / total) * 100) : 0
          return (
            <button key={s} onClick={() => pickStatus(s)}
              className={`group relative overflow-hidden rounded-2xl border bg-white p-4 text-left transition ${on ? 'border-ink shadow-card ring-1 ring-ink' : 'border-line hover:-translate-y-0.5 hover:shadow-card'}`}>
              <div className="flex items-center justify-between">
                <span className={`grid h-10 w-10 place-items-center rounded-xl ${M.tone}`}><M.icon className="h-5 w-5" /></span>
                <span className="text-[11px] font-semibold text-ink-4">{i + 1}/4</span>
              </div>
              <div className="mt-3 flex items-baseline gap-1.5">
                <span className="text-[26px] font-extrabold leading-none tracking-tight tabular-nums">{o.stats[s]}</span>
                {!!o.weights?.[s] && <span className="text-[12px] font-medium text-ink-4">{fmtKg(o.weights[s])} {t('cargo.kg')}</span>}
              </div>
              <div className="mt-1 text-[12.5px] font-medium text-ink-2">{t(`cargo.s.${s}` as TKey)}</div>
              <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-soft"><div className={`h-full rounded-full ${M.bar} transition-all duration-700`} style={{ width: `${pct}%` }} /></div>
            </button>
          )
        })}
      </section>

      <div className="grid gap-6 xl:grid-cols-[360px_minmax(0,1fr)]">
        {/* partiyalar */}
        <section>
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-[13px] font-bold uppercase tracking-wider text-ink-3">{t('cargo.batches')}</h2>
            <span className="text-[12px] text-ink-4">{o.batches.length}</span>
          </div>
          {o.batches.length === 0 ? (
            <button onClick={() => setModal('import')} className="flex w-full flex-col items-center rounded-2xl border-2 border-dashed border-line px-5 py-8 text-center hover:border-brand-300 hover:bg-brand-50/30">
              <FileSpreadsheet className="h-8 w-8 text-emerald-600" />
              <span className="mt-2 text-[13.5px] font-semibold">{t('cargo.import')}</span>
              <span className="mt-1 text-[12.5px] text-ink-3">{t('cargo.no_batches')}</span>
            </button>
          ) : (
            <div className="space-y-2.5">
              {o.batches.map(b => {
                const on = filter.batch === b.batch
                return (
                  <div key={b.batch} onClick={() => pickBatch(b.batch)}
                    className={`cursor-pointer rounded-2xl border bg-white p-4 transition ${on ? 'border-ink shadow-card ring-1 ring-ink' : 'border-line hover:shadow-card'}`}>
                    <div className="flex items-center gap-3">
                      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-soft text-ink-2"><Package className="h-5 w-5" /></span>
                      <div className="min-w-0 flex-1 whitespace-nowrap text-[15px] font-bold">{t('cargo.batch')} {b.batch}</div>
                      <StatusSelect small value={b.status} onChange={s => setStatus({ batch: b.batch }, s, b.count)} />
                    </div>
                    <div className="mt-2.5 flex items-center justify-between text-[12px] text-ink-3">
                      <span>{t('cargo.pcs', { n: b.count })} · {fmtKg(b.weight)} {t('cargo.kg')}</span>
                      {b.updated_at && <span className="text-ink-4">{ago(b.updated_at)}</span>}
                    </div>
                    <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-soft">
                      {STATUSES.filter(s => b.statuses[s]).map(s => <div key={s} className={META[s].bar} style={{ width: `${(b.statuses[s] / b.count) * 100}%` }} title={`${t(`cargo.s.${s}` as TKey)}: ${b.statuses[s]}`} />)}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
          <p className="mt-3 flex gap-2 rounded-xl bg-soft px-3 py-2.5 text-[12px] leading-snug text-ink-3"><BellRing className="mt-0.5 h-3.5 w-3.5 shrink-0" />{t('cargo.notify_d')}</p>
        </section>

        {/* posilkalar: oxirgi 10 tasi */}
        <section className="min-w-0 overflow-hidden rounded-2xl border border-line bg-white">
          <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
            <h2 className="pl-1 text-[15px] font-bold">{t('cargo.parcels')}</h2>
            {filter.batch && <button onClick={() => pickBatch(filter.batch!)} className="chip hover:bg-[#ececf0]"><Package className="h-3 w-3" />{t('cargo.batch')} {filter.batch}<X className="h-3 w-3" /></button>}
            {filter.status && <button onClick={() => pickStatus(filter.status!)} className={`chip ${META[filter.status].tone}`}>{t(`cargo.s.${filter.status}` as TKey)}<X className="h-3 w-3" /></button>}
            <form className="relative ml-auto w-full sm:w-64" onSubmit={e => { e.preventDefault(); openAll(q) }}>
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-ink-4" />
              <input className="input h-9 pl-9" placeholder={t('cargo.search')} value={q} onChange={e => setQ(e.target.value)} />
            </form>
          </div>
          {parcels === null ? <Spinner /> : (
            <ParcelList items={parcels.items} onStatus={(p, st) => setStatus({ parcel_id: p.id }, st, 1)} onDeleted={loadParcels} onBatch={pickBatch} />
          )}
          {!!parcels?.total && (
            <button onClick={() => openAll('')} className="flex w-full items-center justify-center gap-1.5 border-t border-line py-3 text-[13.5px] font-semibold text-brand-700 hover:bg-brand-50/40">
              {t('cargo.all_parcels', { n: parcels.total })}<ArrowRight className="h-4 w-4" />
            </button>
          )}
        </section>
      </div>
      {modals}
    </>
  )
}

function Client({ p }: { p: Parcel }) {
  const { t } = useI18n()
  if (!p.code) return <span className="text-ink-4">—</span>
  const c = p.contact
  return (
    <div className="flex items-center gap-2">
      <span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-[11px] font-bold ${c ? 'bg-ink text-white' : 'bg-soft text-ink-4'}`}>
        {c ? (c.name || p.code).replace('@', '').slice(0, 1).toUpperCase() : '?'}
      </span>
      <div className="min-w-0 leading-tight">
        {c ? <Link to={`/app/inbox?c=${c.id}`} className="flex max-w-[160px] items-center gap-1 truncate font-semibold hover:text-brand-700">
          {c.name || p.code}{c.channel === 'tg' ? <Send className="h-3 w-3 shrink-0 text-[#229ED9]" /> : c.channel === 'ig' ? <Instagram className="h-3 w-3 shrink-0 text-[#dd2a7b]" /> : null}
        </Link> : <Link to={`/app/cargo/parcels?q=${encodeURIComponent(p.code)}`} className="font-mono text-[12.5px] font-semibold hover:text-brand-700">{p.code}</Link>}
        {c ? <div className="font-mono text-[11.5px] text-ink-4">{p.code}</div> : <div className="text-[11px] text-amber-700">{t('cargo.no_client')}</div>}
      </div>
    </div>
  )
}

function DelBtn({ p, onDone }: { p: Parcel; onDone: () => void }) {
  const { t } = useI18n()
  return (
    <button onClick={async () => { if (confirm(`${p.track}\n${t('common.confirm_delete')}`)) { await api.del(`/api/cargo/parcels/${p.id}`); onDone() } }}
      className="rounded-lg p-1.5 text-ink-4 hover:bg-soft hover:text-brand-600 md:opacity-0 md:group-hover:opacity-100"><Trash2 className="h-4 w-4" /></button>
  )
}


export function ParcelList({ items, onStatus, onDeleted, onBatch }: {
  items: Parcel[]; onStatus: (p: Parcel, s: Status) => void; onDeleted: () => void; onBatch?: (b: string) => void
}) {
  const { t } = useI18n()
  const ago = useTimeAgo()
  const toast = useToast()
  const copy = (v: string) => { navigator.clipboard?.writeText(v).then(() => toast(t('cargo.copied'))).catch(() => {}) }
  if (!items.length) return (
    <div className="flex flex-col items-center px-6 py-14 text-center">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-soft text-ink-4"><Search className="h-5 w-5" /></span>
      <p className="mt-3 text-[13px] text-ink-4">{t('cargo.empty')}</p>
    </div>
  )
  return (
    <>
      {/* katta ekran: jadval */}
      <div className="scrollbar-thin hidden overflow-x-auto md:block">
        <table className="w-full text-[13px]">
          <thead><tr className="border-b border-line bg-soft/60 text-left text-[11px] uppercase tracking-wider text-ink-4">
            {['cargo.col_track', 'cargo.client', 'cargo.col_weight', 'cargo.batch', 'cargo.status'].map(k => <th key={k} className="whitespace-nowrap px-4 py-2.5 font-semibold">{t(k as TKey)}</th>)}<th />
          </tr></thead>
          <tbody>{items.map(p => (
            <tr key={p.id} className="group border-b border-line last:border-0 hover:bg-soft/50">
              <td className="whitespace-nowrap px-4 py-2.5">
                <button onClick={() => copy(p.track)} title={t('cargo.copy')} className="inline-flex items-center gap-1.5 font-mono text-[12.5px] font-semibold hover:text-brand-700">
                  {p.track}<Copy className="h-3 w-3 text-ink-4 opacity-0 group-hover:opacity-100" />
                </button>
                {p.status_at && <div className="text-[11px] text-ink-4">{ago(p.status_at)}</div>}
              </td>
              <td className="px-4 py-2.5"><Client p={p} /></td>
              <td className="whitespace-nowrap px-4 py-2.5 tabular-nums">{p.weight != null ? `${fmtKg(p.weight)} ${t('cargo.kg')}` : '—'}</td>
              <td className="whitespace-nowrap px-4 py-2.5">{p.batch ? <button onClick={() => onBatch?.(p.batch)} className="chip hover:bg-[#ececf0]">{p.batch}</button> : '—'}</td>
              <td className="whitespace-nowrap px-4 py-2.5">
                <span className="inline-flex items-center gap-1.5">
                  <StatusSelect small value={p.status} onChange={s => onStatus(p, s)} />
                  {p.notified && <span title={t('cargo.notified')} className="grid h-5 w-5 place-items-center rounded-full bg-emerald-50 text-emerald-600"><BellRing className="h-3 w-3" /></span>}
                </span>
              </td>
              <td className="px-2 py-2.5 text-right"><DelBtn p={p} onDone={onDeleted} /></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {/* telefon: kartochkalar */}
      <div className="divide-y divide-line md:hidden">
        {items.map(p => (
          <div key={p.id} className="flex items-start gap-3 p-3.5">
            <span className={`mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl ${META[p.status].tone}`}>{(() => { const I = META[p.status].icon; return <I className="h-4 w-4" /> })()}</span>
            <div className="min-w-0 flex-1">
              <button onClick={() => copy(p.track)} className="block max-w-full truncate font-mono text-[13px] font-semibold">{p.track}</button>
              <div className="mt-0.5 text-[12px] text-ink-3">{[p.code, p.weight != null ? `${fmtKg(p.weight)} ${t('cargo.kg')}` : '', p.batch && `${t('cargo.batch')} ${p.batch}`].filter(Boolean).join(' · ')}</div>
              <div className="mt-2"><StatusSelect small value={p.status} onChange={s => onStatus(p, s)} /></div>
            </div>
            <DelBtn p={p} onDone={onDeleted} />
          </div>
        ))}
      </div>
    </>
  )
}
