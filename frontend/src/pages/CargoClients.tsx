import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Check, FileSpreadsheet, ShieldAlert, Instagram, Loader2, PenLine, Phone, Search, Send, UserPlus, UsersRound, X } from 'lucide-react'
import { api } from '../api'
import { useAuth } from '../auth'
import { useI18n } from '../i18n'
import { Button, Modal, Spinner, useToast } from '../components/ui'
import { Onboarding } from './Home'
import { ImportModal, useFail } from './Cargo'

type Row = { id: number; code: string; name: string; phone: string; channel: string; total: number; arrived: number }
type Pending = { id: number; name: string; phone: string; channel: string; code: string; owner: string }
type Resp = { items: Row[]; total: number; pending?: Pending[] }

/** Eski mijoz kodini yangi chatga bog'lash so'rovlari (raqam Telegram'da tasdiqlanmagan) */
function PendingBox({ accountId, items, onDone }: { accountId: number; items: Pending[]; onDone: () => void }) {
  const { t } = useI18n()
  const toast = useToast()
  const fail = useFail()
  const [busy, setBusy] = useState(0)
  const decide = async (p: Pending, ok: boolean) => {
    setBusy(p.id)
    try {
      const r = await api.post<{ result: string }>(`/api/cargo/clients/${p.id}/confirm`, { account_id: accountId, ok })
      if (ok && r.result && r.result !== 'rejected') toast(t('cargo.linked', { code: r.result }))
      onDone()
    } catch (e) { fail(e) } finally { setBusy(0) }
  }
  return (
    <section className="mb-4 overflow-hidden rounded-2xl border border-amber-200 bg-amber-50/60">
      <div className="flex items-start gap-3 px-4 pt-3.5">
        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
        <div>
          <div className="text-[14px] font-semibold text-amber-900">{t('cargo.pending_title')} · {items.length}</div>
          <p className="mt-0.5 text-[12.5px] leading-snug text-amber-800/80">{t('cargo.pending_hint')}</p>
        </div>
      </div>
      <div className="mt-2 divide-y divide-amber-200/70">
        {items.map(p => (
          <div key={p.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 text-[14px] font-semibold">
                <span className="truncate">{p.name || '—'}</span>
                {p.channel === 'tg' ? <Send className="h-3.5 w-3.5 shrink-0 text-[#229ED9]" /> : <Instagram className="h-3.5 w-3.5 shrink-0 text-[#dd2a7b]" />}
                <span className="font-mono text-[12.5px] text-ink-2">→ {p.code}</span>
              </div>
              <div className="mt-0.5 truncate text-[12.5px] text-ink-3">{t('cargo.pending_row', { phone: p.phone, owner: p.owner || p.code })}</div>
            </div>
            <div className="flex shrink-0 gap-2">
              <Button variant="secondary" disabled={!!busy} onClick={() => decide(p, false)}><X className="h-4 w-4" />{t('cargo.reject')}</Button>
              <Button loading={busy === p.id} disabled={!!busy} onClick={() => decide(p, true)}><Check className="h-4 w-4" />{t('cargo.link')}</Button>
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

function AddModal({ accountId, onClose, onDone }: { accountId: number; onClose: () => void; onDone: (code: string) => void }) {
  const { t } = useI18n()
  const fail = useFail()
  const [f, setF] = useState({ name: '', phone: '', code: '' })
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try { onDone((await api.post<{ code: string }>('/api/cargo/clients', { account_id: accountId, ...f, code: f.code || undefined })).code) }
    catch (e) { fail(e) } finally { setBusy(false) }
  }
  return (
    <Modal open onClose={onClose} title={t('cargo.add_client')}>
      <div className="space-y-4">
        <label className="block"><span className="label">{t('cargo.c_name')}</span><input autoFocus className="input" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
        <label className="block"><span className="label">{t('cargo.c_phone')}</span><input className="input" inputMode="tel" placeholder="+992 90 123 45 67" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label>
        <label className="block"><span className="label">{t('cargo.c_code')}</span><input className="input font-mono uppercase" placeholder={t('cargo.c_code_ph')} value={f.code} onChange={e => setF({ ...f, code: e.target.value.toUpperCase() })} /></label>
        <Button className="w-full" loading={busy} disabled={!f.name.trim() || f.phone.replace(/\D/g, '').length < 9} onClick={save}><UserPlus className="h-4 w-4" />{t('cargo.add_client')}</Button>
      </div>
    </Modal>
  )
}

/** Kargo mijozlari: kod, ism, telefon, posilkalar. 50 ta, pastga aylantirganda 20 tadan. */
export default function CargoClients() {
  const { t } = useI18n()
  const toast = useToast()
  const nav = useNavigate()
  const { account } = useAuth()
  const [q, setQ] = useState('')
  const [data, setData] = useState<Resp | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const [modal, setModal] = useState<'' | 'add' | 'import'>('')
  const sentinel = useRef<HTMLDivElement>(null)
  const seq = useRef(0)

  const query = useCallback((offset: number, limit: number) =>
    api.get<Resp>(`/api/cargo/clients?${new URLSearchParams({ account_id: String(account!.id), q: q.trim(), offset: String(offset), limit: String(limit) })}`),
  [account, q])
  const reload = useCallback(() => {
    if (!account) return
    const my = ++seq.current
    query(0, 50).then(r => { if (my === seq.current) setData(r) }).catch(() => setData({ items: [], total: 0 }))
  }, [account, query])
  useEffect(() => { const h = setTimeout(reload, 300); return () => clearTimeout(h) }, [reload])

  const more = useCallback(() => {
    if (!data || loadingMore || data.items.length >= data.total) return
    setLoadingMore(true)
    const my = seq.current
    query(data.items.length, 20).then(r => { if (my === seq.current) setData(d => d && { ...d, items: [...d.items, ...r.items.filter(x => !d.items.some(y => y.id === x.id))], total: r.total }) })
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

  return (
    <>
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex flex-1 items-center gap-3">
          <Link to="/app/cargo" className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-line bg-white text-ink-2 hover:bg-soft"><ArrowLeft className="h-5 w-5" /></Link>
          <div>
            <h1 className="text-[22px] font-bold tracking-tight">{t('cargo.clients')}</h1>
            <p className="text-[13px] text-ink-3">{data ? t('cargo.clients_n', { n: data.total }) : '…'}</p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => setModal('import')}><FileSpreadsheet className="h-4 w-4" />{t('cargo.import_clients')}</Button>
          <Button onClick={() => setModal('add')}><UserPlus className="h-4 w-4" />{t('cargo.add_client')}</Button>
        </div>
      </div>

      <div className="relative mb-4">
        <Search className="absolute left-3.5 top-3 h-4 w-4 text-ink-4" />
        <input className="input h-10 pl-10 pr-9" placeholder={t('cargo.clients_search')} value={q} onChange={e => setQ(e.target.value)} />
        {q && <button onClick={() => setQ('')} className="absolute right-2.5 top-2.5 rounded-md p-0.5 text-ink-4 hover:bg-soft hover:text-ink"><X className="h-4 w-4" /></button>}
      </div>

      {!!data?.pending?.length && <PendingBox accountId={account.id} items={data.pending} onDone={reload} />}

      <section className="overflow-hidden rounded-2xl border border-line bg-white">
        {data === null ? <Spinner /> : data.items.length === 0 ? (
          <div className="flex flex-col items-center px-6 py-14 text-center">
            <span className="grid h-12 w-12 place-items-center rounded-2xl bg-soft text-ink-4"><UsersRound className="h-5 w-5" /></span>
            <p className="mt-3 max-w-sm text-[13px] text-ink-4">{q ? t('cargo.empty') : t('cargo.clients_empty')}</p>
          </div>
        ) : (
          <div className="divide-y divide-line">
            {data.items.map(c => (
              <button key={c.id} onClick={() => nav(`/app/cargo/parcels?q=${encodeURIComponent(c.code)}`)}
                className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-soft/60">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-ink text-[14px] font-bold text-white">
                  {(c.name || c.code).replace('@', '').slice(0, 1).toUpperCase()}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 truncate text-[14.5px] font-semibold">
                    <span className="truncate">{c.name || '—'}</span>
                    {c.channel === 'tg' ? <Send className="h-3.5 w-3.5 shrink-0 text-[#229ED9]" /> : c.channel === 'ig' ? <Instagram className="h-3.5 w-3.5 shrink-0 text-[#dd2a7b]" />
                      : <span title={t('cargo.manual_client')}><PenLine className="h-3.5 w-3.5 shrink-0 text-ink-4" /></span>}
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-x-3 text-[12.5px] text-ink-3">
                    <span className="font-mono font-semibold text-ink-2">{c.code}</span>
                    {c.phone && <span className="inline-flex items-center gap-1"><Phone className="h-3 w-3" />{c.phone}</span>}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {c.arrived > 0 && <span className="chip bg-emerald-50 text-emerald-700">{t('cargo.s.arrived')} · {c.arrived}</span>}
                  <span className="chip">{t('cargo.pcs', { n: c.total })}</span>
                </div>
              </button>
            ))}
          </div>
        )}
        <div ref={sentinel} />
        {loadingMore && <div className="flex justify-center border-t border-line py-4"><Loader2 className="h-5 w-5 animate-spin text-ink-4" /></div>}
      </section>

      {modal === 'add' && <AddModal accountId={account.id} onClose={() => setModal('')} onDone={code => { setModal(''); toast(t('cargo.client_added', { code })); reload() }} />}
      {modal === 'import' && <ImportModal kind="clients" accountId={account.id} onClose={() => setModal('')} onDone={() => { setModal(''); reload() }} />}
    </>
  )
}
