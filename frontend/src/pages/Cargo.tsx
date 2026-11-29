import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Boxes, CheckCircle2, Factory, FileSpreadsheet, MapPin, Package, Plus, Search, Settings2, Trash2, Truck, Upload } from 'lucide-react'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import { useI18n, useTimeAgo, type TKey } from '../i18n'
import { Button, Modal, PageHeader, Spinner, Toggle, useToast } from '../components/ui'
import { Onboarding } from './Home'

type Status = 'china' | 'transit' | 'arrived' | 'delivered'
type Tariff = { id?: string; name: string; per_kg: number | string; min_kg: number | string; days: string }
type CargoSettings = { enabled: boolean; prefix: string; address: string; city: string; currency: string; tariffs: Tariff[] }
type Batch = { batch: string; count: number; weight: number; status: Status; statuses: Record<string, number>; updated_at: string | null }
type Overview = { settings: CargoSettings; statuses: Status[]; stats: Record<Status, number>; batches: Batch[] }
type Parcel = { id: number; track: string; code: string; weight: number | null; batch: string; status: Status; status_at: string | null
  notified: boolean; contact: { id: number; name: string; channel: string } | null }
type Preview = { columns: string[]; preview: string[][]; rows: number; guess: { track?: number; code?: number; weight?: number } }

const STATUSES: Status[] = ['china', 'transit', 'arrived', 'delivered']
const META: Record<Status, { icon: typeof Truck; tone: string }> = {
  china: { icon: Factory, tone: 'bg-amber-50 text-amber-700' },
  transit: { icon: Truck, tone: 'bg-sky-50 text-sky-700' },
  arrived: { icon: MapPin, tone: 'bg-emerald-50 text-emerald-700' },
  delivered: { icon: CheckCircle2, tone: 'bg-soft text-ink-3' },
}

function useFail() {
  const { t } = useI18n()
  const toast = useToast()
  return (e: unknown) => {
    const code = e instanceof ApiError ? e.code : ''
    toast(code.startsWith('cargo_') || code === 'bad_file' ? t(`err.${code}` as TKey) : t('common.error'), 'error')
  }
}

function StatusSelect({ value, onChange, small }: { value: Status; onChange: (s: Status) => void; small?: boolean }) {
  const { t } = useI18n()
  return (
    <select value={value} onChange={e => onChange(e.target.value as Status)} onClick={e => e.stopPropagation()}
      className={`cursor-pointer rounded-full border-0 font-semibold outline-none ring-0 ${META[value].tone} ${small ? 'py-0.5 pl-2 pr-7 text-[12px]' : 'py-1 pl-3 pr-8 text-[12.5px]'}`}>
      {STATUSES.map(s => <option key={s} value={s}>{t(`cargo.s.${s}` as TKey)}</option>)}
    </select>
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

function ImportModal({ accountId, onClose, onDone }: { accountId: number; onClose: () => void; onDone: (o: Overview) => void }) {
  const { t } = useI18n()
  const toast = useToast()
  const fail = useFail()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [pre, setPre] = useState<Preview | null>(null)
  const [map, setMap] = useState<{ track?: number; code?: number; weight?: number }>({})
  const [batch, setBatch] = useState('')
  const [status, setStatus] = useState<Status>('china')
  const [busy, setBusy] = useState(false)
  const form = (extra: Record<string, string>) => {
    const fd = new FormData()
    fd.append('account_id', String(accountId))
    fd.append('file', file!)
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v))
    return fd
  }
  const pick = async (f: File) => {
    setFile(f); setBusy(true)
    try {
      const fd = new FormData(); fd.append('account_id', String(accountId)); fd.append('file', f)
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
  const col = (key: 'track' | 'code' | 'weight') => (
    <label key={key}><span className="label">{t(`cargo.col_${key}` as TKey)}</span>
      <select className="input" value={map[key] ?? ''} onChange={e => setMap({ ...map, [key]: e.target.value === '' ? undefined : Number(e.target.value) })}>
        <option value="">—</option>
        {pre!.columns.map((c, i) => <option key={i} value={i}>{c || `#${i + 1}`}</option>)}
      </select>
    </label>
  )
  return (
    <Modal open onClose={onClose} title={t('cargo.import')} wide>
      <input ref={input} type="file" accept=".xlsx,.csv" className="hidden" onChange={e => e.target.files?.[0] && pick(e.target.files[0])} />
      {!pre ? (
        <button onClick={() => input.current?.click()} disabled={busy}
          className="flex w-full flex-col items-center rounded-2xl border-2 border-dashed border-line px-6 py-10 text-center hover:border-brand-300 hover:bg-brand-50/30">
          {busy ? <Spinner /> : <FileSpreadsheet className="h-9 w-9 text-emerald-600" />}
          <span className="mt-3 text-[15px] font-bold">{t('cargo.import_pick')}</span>
          <span className="mt-1 text-[12.5px] text-ink-3">{t('cargo.import_d')}</span>
        </button>
      ) : (
        <div className="space-y-5">
          <div className="flex items-center gap-2 text-[13px] text-ink-3"><FileSpreadsheet className="h-4 w-4 text-emerald-600" /><b className="text-ink">{file?.name}</b> · {t('cargo.rows', { n: pre.rows })}</div>
          <div className="scrollbar-thin overflow-x-auto rounded-xl border border-line">
            <table className="w-full text-[12px]">
              <thead className="bg-soft"><tr>{pre.columns.map((c, i) => (
                <th key={i} className={`whitespace-nowrap px-2.5 py-1.5 text-left font-semibold ${Object.values(map).includes(i) ? 'text-brand-700' : 'text-ink-3'}`}>{c || `#${i + 1}`}</th>))}</tr></thead>
              <tbody>{pre.preview.map((r, i) => <tr key={i} className="border-t border-line">{pre.columns.map((_, j) => <td key={j} className="whitespace-nowrap px-2.5 py-1.5 font-mono">{r[j]}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <div className="grid grid-cols-3 gap-3">{(['track', 'code', 'weight'] as const).map(col)}</div>
          <div className="grid grid-cols-2 gap-3">
            <label><span className="label">{t('cargo.batch')}</span><input className="input" value={batch} placeholder="45" onChange={e => setBatch(e.target.value)} /></label>
            <label><span className="label">{t('cargo.status')}</span>
              <select className="input" value={status} onChange={e => setStatus(e.target.value as Status)}>
                {STATUSES.map(s => <option key={s} value={s}>{t(`cargo.s.${s}` as TKey)}</option>)}
              </select></label>
          </div>
          <Button className="w-full" loading={busy} disabled={map.track === undefined} onClick={run}><Upload className="h-4 w-4" />{t('cargo.import_go', { n: pre.rows })}</Button>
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
  const [page, setPage] = useState(1)
  const [modal, setModal] = useState<'' | 'settings' | 'import'>('')

  const loadParcels = useCallback(() => {
    if (!account) return
    const p = new URLSearchParams({ account_id: String(account.id), q, page: String(page), status: filter.status || '', batch: filter.batch || '' })
    api.get<{ items: Parcel[]; total: number }>(`/api/cargo/parcels?${p}`).then(setParcels).catch(() => setParcels({ items: [], total: 0 }))
  }, [account, q, page, filter])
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

  if (!o.settings.enabled) return (
    <>
      <PageHeader title={t('cargo.title')} sub={t('cargo.sub')} />
      <div className="card mx-auto max-w-2xl p-8 text-center">
        <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-50 text-brand-600"><Boxes className="h-7 w-7" /></span>
        <h2 className="mt-4 text-[20px] font-bold">{t('cargo.intro_t')}</h2>
        <ul className="mx-auto mt-4 max-w-md space-y-2 text-left text-[14px] text-ink-2">
          {(['cargo.f1', 'cargo.f2', 'cargo.f3', 'cargo.f4'] as TKey[]).map(k => <li key={k} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />{t(k)}</li>)}
        </ul>
        <Button className="mt-6" onClick={() => setModal('settings')}>{t('cargo.enable')}</Button>
      </div>
      {modals}
    </>
  )

  const pages = Math.max(1, Math.ceil((parcels?.total || 0) / 50))
  return (
    <>
      <PageHeader title={t('cargo.title')} sub={t('cargo.sub')} action={
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => setModal('settings')}><Settings2 className="h-4 w-4" /><span className="hidden sm:inline">{t('cargo.settings')}</span></Button>
          <Button onClick={() => setModal('import')}><Upload className="h-4 w-4" />{t('cargo.import')}</Button>
        </div>} />

      {/* statuslar */}
      <div className="mb-6 grid grid-cols-2 gap-2.5 md:grid-cols-4">
        {STATUSES.map(s => {
          const M = META[s], on = filter.status === s
          return (
            <button key={s} onClick={() => { setFilter(f => ({ ...f, status: on ? undefined : s })); setPage(1) }}
              className={`card flex items-center gap-3 p-4 text-left transition ${on ? 'ring-2 ring-ink' : 'hover:shadow-card'}`}>
              <span className={`grid h-10 w-10 place-items-center rounded-xl ${M.tone}`}><M.icon className="h-5 w-5" /></span>
              <span><span className="block text-[22px] font-extrabold leading-tight tabular-nums">{o.stats[s]}</span>
                <span className="block text-[12.5px] text-ink-3">{t(`cargo.s.${s}` as TKey)}</span></span>
            </button>
          )
        })}
      </div>

      <div className="grid gap-6 xl:grid-cols-[340px_minmax(0,1fr)]">
        {/* partiyalar */}
        <section>
          <h2 className="mb-2.5 text-[13px] font-bold uppercase tracking-wider text-ink-3">{t('cargo.batches')}</h2>
          {o.batches.length === 0 ? (
            <div className="card p-5 text-[13px] text-ink-3">{t('cargo.no_batches')}</div>
          ) : (
            <div className="space-y-2">
              {o.batches.map(b => {
                const on = filter.batch === b.batch
                return (
                  <div key={b.batch} onClick={() => { setFilter(f => ({ ...f, batch: on ? undefined : b.batch })); setPage(1) }}
                    className={`card flex cursor-pointer items-center gap-3 p-3.5 transition ${on ? 'ring-2 ring-ink' : 'hover:shadow-card'}`}>
                    <Package className="h-5 w-5 shrink-0 text-ink-4" />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[14.5px] font-bold">{t('cargo.batch')} {b.batch}</div>
                      <div className="text-[12px] text-ink-3">{b.count} · {b.weight} kg{b.updated_at ? ` · ${ago(b.updated_at)}` : ''}</div>
                    </div>
                    <StatusSelect value={b.status} onChange={s => setStatus({ batch: b.batch }, s, b.count)} />
                  </div>
                )
              })}
            </div>
          )}
          <p className="mt-3 text-[12px] leading-snug text-ink-4">{t('cargo.notify_d')}</p>
        </section>

        {/* posilkalar */}
        <section className="card min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
            <div className="relative min-w-[200px] flex-1">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-ink-4" />
              <input className="input h-9 pl-9" placeholder={t('cargo.search')} value={q} onChange={e => { setQ(e.target.value); setPage(1) }} />
            </div>
            {(filter.status || filter.batch) && (
              <button onClick={() => setFilter({})} className="chip hover:bg-[#ececf0]">
                {[filter.batch && `${t('cargo.batch')} ${filter.batch}`, filter.status && t(`cargo.s.${filter.status}` as TKey)].filter(Boolean).join(' · ')} ✕
              </button>
            )}
            <span className="text-[12.5px] text-ink-4">{parcels?.total ?? '…'}</span>
          </div>
          {parcels === null ? <Spinner /> : parcels.items.length === 0 ? (
            <p className="px-5 py-12 text-center text-[13px] text-ink-4">{t('cargo.empty')}</p>
          ) : (
            <div className="scrollbar-thin overflow-x-auto">
              <table className="w-full text-[13px]">
                <thead><tr className="text-left text-[11.5px] uppercase tracking-wider text-ink-4">
                  {['cargo.col_track', 'cargo.col_code', 'cargo.client', 'cargo.col_weight', 'cargo.batch', 'cargo.status'].map(k => <th key={k} className="whitespace-nowrap px-3 py-2 font-semibold">{t(k as TKey)}</th>)}<th />
                </tr></thead>
                <tbody>{parcels.items.map(p => (
                  <tr key={p.id} className="group border-t border-line">
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-[12.5px]">{p.track}</td>
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-[12.5px]">{p.code || '—'}</td>
                    <td className="max-w-[160px] truncate px-3 py-2">{p.contact
                      ? <Link to={`/app/inbox?c=${p.contact.id}`} className="font-medium hover:text-brand-700">{p.contact.name || p.code}</Link>
                      : <span className="text-ink-4">—</span>}</td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{p.weight ?? '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2">{p.batch || '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2"><StatusSelect small value={p.status} onChange={s => setStatus({ parcel_id: p.id }, s, 1)} />
                      {p.notified && <span title={t('cargo.notified')} className="ml-1.5 text-emerald-600">✓</span>}</td>
                    <td className="px-2 py-2"><button onClick={async () => { if (confirm(`${p.track}\n${t('common.confirm_delete')}`)) { await api.del(`/api/cargo/parcels/${p.id}`); loadParcels() } }}
                      className="rounded-lg p-1.5 text-ink-4 opacity-0 hover:bg-soft hover:text-brand-600 group-hover:opacity-100"><Trash2 className="h-4 w-4" /></button></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {pages > 1 && (
            <div className="flex items-center justify-end gap-2 border-t border-line p-2.5 text-[12.5px]">
              <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</Button>
              <span className="text-ink-3">{page} / {pages}</span>
              <Button size="sm" variant="ghost" disabled={page >= pages} onClick={() => setPage(page + 1)}>›</Button>
            </div>
          )}
        </section>
      </div>
      {modals}
    </>
  )
}
