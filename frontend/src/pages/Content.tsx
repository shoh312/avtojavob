import { createElement, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUp, CalendarDays, Check, History, LayoutTemplate, MessageCircle, Paperclip, ChevronLeft, ChevronRight, Clapperboard, Upload, Copy, Download, Film, GalleryHorizontalEnd, Lightbulb, Loader2, Lock, Palette, PenLine, Plus, ScanSearch, Sparkles, Trash2, Video, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import { useI18n, useTimeAgo, type Lang, type TKey } from '../i18n'
import { Button, useToast } from '../components/ui'
import { Onboarding } from './Home'
import { uploadImage } from './Products'
import { DEFAULT_STYLE, EDIT_FONTS, EDIT_LAYOUTS, EDIT_PALETTES, FONTS, ICON_NAMES, PALETTES, PHOTO_LAYOUTS, H, W, drawSlide, layoutOf, loadFonts, loadImage, type Badge, type Slide, type Style } from './carousel'
import { ICONS } from './icons'
import { CATEGORIES, DESIGNS, DESIGN_CAT, PHOTO_DESIGNS, P_LAYOUTS, STICKERS, THEMES, THEME_KEYS, TEMPLATES, drawPremium, loadPremiumFonts, loadStickers, pLayout, parseTemplate, stickerNames, stickerUrl, templateThumb } from './premium'

type Kind = 'chat' | 'hooks' | 'reels' | 'carousel' | 'plan' | 'audit' | 'review'
type Goal = 'sell' | 'engage' | 'expert' | 'story'
type Hook = { text: string; type: string; why: string }
type Scene = { time: string; visual: string; voice: string; text: string }
type Data = {
  title: string
  hooks?: (Hook | string)[]
  duration?: string; scenes?: Scene[]; cta?: string; tips?: string[]
  slides?: Slide[]; style?: Style
  caption?: string; hashtags?: string[]
  // kontent reja
  strategy?: string; days?: { day: number; format: string; purpose: string; topic: string; hook: string; cta: string }[]
  // audit va videoga baho
  score?: number | null; summary?: string
  stats?: { avg_likes: number | null; avg_comments: number | null; engagement: string; posts_per_week: number | null }
  strengths?: string[]; issues?: { problem: string; fix: string; priority: string }[]; bio?: string[]
  best?: { post: string; why: string }[]; next_steps?: string[]
  parts?: { name: string; score: number | null; comment: string }[]; improvements?: string[]; script?: Scene[]
}
type Draft = { id: number; kind: Kind; topic: string; title: string; created_at: string; data: Data; params: { goal?: Goal; lang?: Lang; slides?: number; seconds?: number; days?: number; product_id?: number | null } }
type ListResp = { items: Draft[]; used_today: number; daily_limit: number | null; ai_available: boolean; chat_used?: number; chat_limit?: number | null }
type ChatMsg = { id: number; role: 'user' | 'assistant'; text: string; action: { kind: Kind; topic: string } | null; changed: boolean }

const KINDS: { k: Kind; icon: typeof Film; label: TKey; desc: TKey }[] = [
  { k: 'chat', icon: MessageCircle, label: 'cnt.k.chat', desc: 'cnt.k.chat_d' },
  { k: 'hooks', icon: Lightbulb, label: 'cnt.k.hooks', desc: 'cnt.k.hooks_d' },
  { k: 'reels', icon: Clapperboard, label: 'cnt.k.reels', desc: 'cnt.k.reels_d' },
  { k: 'carousel', icon: GalleryHorizontalEnd, label: 'cnt.k.carousel', desc: 'cnt.k.carousel_d' },
  { k: 'plan', icon: CalendarDays, label: 'cnt.k.plan', desc: 'cnt.k.plan_d' },
  { k: 'audit', icon: ScanSearch, label: 'cnt.k.audit', desc: 'cnt.k.audit_d' },
  { k: 'review', icon: Video, label: 'cnt.k.review', desc: 'cnt.k.review_d' },
]

// ---------------------------------------------------------------- nusxalash

function useCopy() {
  const toast = useToast()
  const { t } = useI18n()
  return (text: string) => {
    navigator.clipboard?.writeText(text).then(() => toast(t('cnt.copied'))).catch(() => {})
  }
}

function CopyBtn({ text, label }: { text: string; label?: string }) {
  const copy = useCopy()
  const [done, setDone] = useState(false)
  return (
    <button type="button" onClick={() => { copy(text); setDone(true); setTimeout(() => setDone(false), 1200) }}
      className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-[12px] font-semibold text-ink-3 hover:bg-soft hover:text-ink">
      {done ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}{label}
    </button>
  )
}

const hookText = (h: Hook | string) => (typeof h === 'string' ? h : h.text)

function captionBlock(d: Data) {
  return [d.caption || '', (d.hashtags || []).join(' ')].filter(Boolean).join('\n\n')
}

function Caption({ d }: { d: Data }) {
  const { t } = useI18n()
  if (!d.caption && !d.hashtags?.length) return null
  return (
    <section className="rounded-xl border border-line bg-white p-4">
      <div className="mb-2 flex items-center justify-between">
        <div className="text-[13px] font-bold">{t('cnt.caption')}</div>
        <CopyBtn text={captionBlock(d)} label={t('cnt.copy')} />
      </div>
      <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-ink-2">{d.caption}</p>
      {!!d.hashtags?.length && <p className="mt-2 text-[12.5px] leading-relaxed text-sky-700">{d.hashtags.join(' ')}</p>}
    </section>
  )
}

// ---------------------------------------------------------------- hook'lar

function HooksView({ d, onScript }: { d: Data; onScript: (hook: string) => void }) {
  const { t } = useI18n()
  const hooks = (d.hooks || []).map(h => (typeof h === 'string' ? { text: h, type: '', why: '' } : h))
  return (
    <div className="space-y-2.5">
      <div className="flex justify-end"><CopyBtn text={hooks.map((h, i) => `${i + 1}. ${h.text}`).join('\n')} label={t('cnt.copy_all')} /></div>
      {hooks.map((h, i) => (
        <div key={i} className="rounded-xl border border-line bg-white flex items-start gap-3 p-4">
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-line text-[12px] font-semibold tabular-nums text-ink-3">{i + 1}</span>
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold leading-snug">{h.text}</div>
            {(h.type || h.why) && <div className="mt-1 text-[12.5px] text-ink-3">{h.type && <span className="chip mr-1.5 bg-soft py-0.5 text-[11px] text-ink-3">{h.type}</span>}{h.why}</div>}
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <CopyBtn text={h.text} />
            <button onClick={() => onScript(h.text)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[12px] font-medium text-ink-2 hover:bg-soft hover:text-ink">
              <Clapperboard className="h-3.5 w-3.5" />{t('cnt.to_script')}
            </button>
          </div>
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- reels ssenariysi

function reelsText(d: Data, hook: string, t: (k: TKey) => string) {
  const lines = [`${d.title}${d.duration ? ` (${d.duration})` : ''}`, '', `HOOK: ${hook}`, '']
  for (const s of d.scenes || []) {
    lines.push(`[${s.time}]`, `${t('cnt.visual')}: ${s.visual}`, `${t('cnt.voice')}: ${s.voice}`)
    if (s.text) lines.push(`${t('cnt.onscreen')}: ${s.text}`)
    lines.push('')
  }
  if (d.cta) lines.push(`CTA: ${d.cta}`, '')
  lines.push(captionBlock(d))
  return lines.join('\n')
}

function ReelsView({ d }: { d: Data }) {
  const { t } = useI18n()
  const hooks = (d.hooks || []).map(hookText)
  const [pick, setPick] = useState(0)
  useEffect(() => setPick(0), [d])
  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-line bg-white p-4">
        <div className="mb-2 flex items-center justify-between">
          <div className="text-[13px] font-bold">{t('cnt.pick_hook')}</div>
          <CopyBtn text={reelsText(d, hooks[pick] || '', t)} label={t('cnt.copy_all')} />
        </div>
        <div className="space-y-1.5">
          {hooks.map((h, i) => (
            <button key={i} onClick={() => setPick(i)}
              className={`flex w-full items-start gap-2.5 rounded-xl border px-3 py-2.5 text-left text-[14px] font-semibold leading-snug transition ${pick === i ? 'border-brand-300 bg-brand-50 text-ink' : 'border-line text-ink-2 hover:bg-soft'}`}>
              <span className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border-2 ${pick === i ? 'border-brand-600 bg-brand-600' : 'border-ink-4'}`}>{pick === i && <span className="h-1.5 w-1.5 rounded-full bg-white" />}</span>
              {h}
            </button>
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-line bg-white overflow-hidden">
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="text-[13px] font-bold">{t('cnt.scenes')}</div>
          {d.duration && <span className="chip">{d.duration}</span>}
        </div>
        <ol className="divide-y divide-line">
          {(d.scenes || []).map((s, i) => (
            <li key={i} className="grid gap-2 px-4 py-3 sm:grid-cols-[72px_1fr]">
              <div className="text-[12px] font-semibold tabular-nums text-ink-3">{s.time || `#${i + 1}`}</div>
              <div className="space-y-1.5 text-[13.5px] leading-snug">
                {i === 0 && hooks[pick] && <div className="rounded-lg bg-amber-50 px-2.5 py-1.5 font-semibold text-amber-900">🎣 {hooks[pick]}</div>}
                <div><span className="mr-1.5 text-[11px] font-bold uppercase tracking-wide text-ink-4">{t('cnt.visual')}</span>{s.visual}</div>
                <div><span className="mr-1.5 text-[11px] font-bold uppercase tracking-wide text-ink-4">{t('cnt.voice')}</span>«{s.voice}»</div>
                {s.text && <div><span className="mr-1.5 text-[11px] font-bold uppercase tracking-wide text-ink-4">{t('cnt.onscreen')}</span><span className="rounded bg-ink px-1.5 py-0.5 text-[12.5px] font-semibold text-white">{s.text}</span></div>}
              </div>
            </li>
          ))}
        </ol>
        {d.cta && <div className="border-t border-line bg-soft/50 px-4 py-3 text-[13.5px]"><b className="mr-1.5 text-ink">CTA</b>{d.cta}</div>}
      </section>

      {!!d.tips?.length && (
        <section className="rounded-xl border border-line bg-white p-4">
          <div className="mb-1.5 text-[13px] font-bold">{t('cnt.tips')}</div>
          <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink-2">{d.tips.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </section>
      )}
      <Caption d={d} />
    </div>
  )
}


// ---------------------------------------------------------------- kontent reja

const FORMAT_STYLE: Record<string, string> = {
  reels: 'bg-brand-50 text-brand-700', carousel: 'bg-violet-50 text-violet-700', stories: 'bg-amber-50 text-amber-800', post: 'bg-sky-50 text-sky-700',
}
const PURPOSE_STYLE: Record<string, string> = { reach: 'text-sky-700', trust: 'text-emerald-700', sales: 'text-brand-700' }

function planText(d: Data, t: (k: TKey) => string) {
  const lines = [d.title, '', d.strategy || '', '']
  for (const x of d.days || []) {
    lines.push(`${x.day}. [${t(`cnt.f.${x.format}` as TKey)} · ${t(`cnt.p.${x.purpose}` as TKey)}] ${x.topic}`)
    if (x.hook) lines.push(`   HOOK: ${x.hook}`)
    if (x.cta) lines.push(`   CTA: ${x.cta}`)
  }
  return lines.join('\n')
}

function PlanView({ d, onScript }: { d: Data; onScript: (topic: string) => void }) {
  const { t } = useI18n()
  return (
    <div className="space-y-3">
      {d.strategy && (
        <section className="rounded-xl border border-line bg-white p-4">
          <div className="mb-1.5 flex items-center justify-between">
            <div className="text-[13px] font-bold">{t('cnt.strategy')}</div>
            <CopyBtn text={planText(d, t)} label={t('cnt.copy_all')} />
          </div>
          <p className="text-[13.5px] leading-relaxed text-ink-2">{d.strategy}</p>
        </section>
      )}
      <ol className="space-y-2">
        {(d.days || []).map(x => (
          <li key={x.day} className="rounded-xl border border-line bg-white flex items-start gap-3 p-3.5">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-ink text-[13px] font-bold text-white">{x.day}</span>
            <div className="min-w-0 flex-1">
              <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11.5px] font-semibold">
                <span className={`chip py-0.5 text-[11px] ${FORMAT_STYLE[x.format] || 'bg-soft'}`}>{t(`cnt.f.${x.format}` as TKey)}</span>
                <span className={PURPOSE_STYLE[x.purpose] || 'text-ink-3'}>{t(`cnt.p.${x.purpose}` as TKey)}</span>
              </div>
              <div className="text-[14.5px] font-semibold leading-snug">{x.topic}</div>
              {x.hook && <div className="mt-1 text-[13px] text-ink-2">🎣 {x.hook}</div>}
              {x.cta && <div className="mt-0.5 text-[12.5px] text-ink-3">→ {x.cta}</div>}
            </div>
            {x.format === 'reels' && (
              <button onClick={() => onScript(`${x.topic}. ${x.hook}`)} className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-[12px] font-medium text-ink-2 hover:bg-soft hover:text-ink">
                <Clapperboard className="h-3.5 w-3.5" />{t('cnt.to_script')}
              </button>
            )}
          </li>
        ))}
      </ol>
    </div>
  )
}

// ---------------------------------------------------------------- baho doirasi

function ScoreRing({ score, max = 100 }: { score?: number | null; max?: number }) {
  const v = Math.max(0, Math.min(1, (score ?? 0) / max))
  const color = v >= .75 ? '#16a34a' : v >= .5 ? '#d97706' : '#e5161f'
  const r = 34, c = 2 * Math.PI * r
  return (
    <div className="relative grid h-24 w-24 shrink-0 place-items-center">
      <svg viewBox="0 0 80 80" className="absolute inset-0 -rotate-90">
        <circle cx="40" cy="40" r={r} fill="none" stroke="#eee" strokeWidth="8" />
        <circle cx="40" cy="40" r={r} fill="none" stroke={color} strokeWidth="8" strokeLinecap="round" strokeDasharray={`${c * v} ${c}`} />
      </svg>
      <span className="text-[24px] font-black tabular-nums" style={{ color }}>{score ?? '–'}</span>
    </div>
  )
}

function Bullets({ title, items, tone = '' }: { title: string; items?: string[]; tone?: 'pos' | '' }) {
  if (!items?.length) return null
  return (
    <section className="rounded-xl border border-line bg-white p-4">
      <div className="mb-2 text-[13px] font-bold">{title}</div>
      <ul className="space-y-1.5 text-[13.5px] leading-snug text-ink-2">
        {items.map((x, i) => (
          <li key={i} className="flex gap-2">
            {tone === 'pos' ? <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> : <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-soft text-[11px] font-bold">{i + 1}</span>}
            <span>{x}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

const PRIORITY_STYLE: Record<string, string> = { high: 'bg-brand-50 text-brand-700', medium: 'bg-amber-50 text-amber-800', low: 'bg-soft text-ink-3' }

function AuditView({ d }: { d: Data }) {
  const { t } = useI18n()
  const st = d.stats
  const tiles: [TKey, string | number | null | undefined][] = st ? [['cnt.st.likes', st.avg_likes], ['cnt.st.comments', st.avg_comments], ['cnt.st.er', st.engagement], ['cnt.st.ppw', st.posts_per_week]] : []
  return (
    <div className="space-y-3">
      <section className="rounded-xl border border-line bg-white flex items-center gap-4 p-4">
        <ScoreRing score={d.score} />
        <p className="text-[13.5px] leading-relaxed text-ink-2">{d.summary}</p>
      </section>
      {!!tiles.length && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {tiles.map(([k, v]) => <div key={k} className="rounded-xl border border-line bg-white p-3"><div className="text-[11.5px] text-ink-3">{t(k)}</div><div className="text-[20px] font-bold tabular-nums">{v === null || v === undefined || v === '' ? '–' : v}</div></div>)}
        </div>
      )}
      {!!d.issues?.length && (
        <section className="rounded-xl border border-line bg-white p-4">
          <div className="mb-2 text-[13px] font-bold">{t('cnt.issues')}</div>
          <ul className="space-y-2.5">
            {d.issues.map((x, i) => (
              <li key={i} className="rounded-xl border border-line p-3">
                <div className="flex items-start gap-2">
                  <span className={`chip shrink-0 py-0.5 text-[11px] ${PRIORITY_STYLE[x.priority] || ''}`}>{t(`cnt.pr.${x.priority}` as TKey)}</span>
                  <span className="text-[14px] font-semibold leading-snug">{x.problem}</span>
                </div>
                {x.fix && <div className="mt-1.5 text-[13px] text-ink-2">→ {x.fix}</div>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <Bullets title={t('cnt.strengths')} items={d.strengths} tone="pos" />
      {!!d.bio?.length && (
        <section className="rounded-xl border border-line bg-white p-4">
          <div className="mb-2 text-[13px] font-bold">{t('cnt.bio')}</div>
          <div className="space-y-2">{d.bio.map((b, i) => <div key={i} className="flex items-start gap-2 rounded-xl bg-soft/70 p-3"><p className="min-w-0 flex-1 whitespace-pre-wrap text-[13.5px]">{b}</p><CopyBtn text={b} /></div>)}</div>
        </section>
      )}
      {!!d.best?.length && <Bullets title={t('cnt.best')} items={d.best.map(x => `${x.post} — ${x.why}`)} tone="pos" />}
      <Bullets title={t('cnt.next')} items={d.next_steps} />
    </div>
  )
}

function ReviewView({ d }: { d: Data }) {
  const { t } = useI18n()
  return (
    <div className="space-y-3">
      <section className="rounded-xl border border-line bg-white flex items-center gap-4 p-4">
        <ScoreRing score={d.score} />
        <p className="text-[13.5px] leading-relaxed text-ink-2">{d.summary}</p>
      </section>
      {!!d.parts?.length && (
        <section className="rounded-xl border border-line bg-white space-y-3 p-4">
          {d.parts.map((x, i) => {
            const v = Math.max(0, Math.min(10, x.score ?? 0))
            return (
              <div key={i}>
                <div className="mb-1 flex items-center justify-between text-[13px]"><b>{x.name}</b><span className="font-bold tabular-nums">{x.score ?? '–'}/10</span></div>
                <div className="h-2 overflow-hidden rounded-full bg-soft"><div className={`h-full rounded-full ${v >= 7.5 ? 'bg-emerald-500' : v >= 5 ? 'bg-amber-500' : 'bg-brand-600'}`} style={{ width: `${v * 10}%` }} /></div>
                {x.comment && <p className="mt-1 text-[12.5px] leading-snug text-ink-3">{x.comment}</p>}
              </div>
            )
          })}
        </section>
      )}
      <Bullets title={t('cnt.improve')} items={d.improvements} />
      {!!d.hooks?.length && (
        <section className="rounded-xl border border-line bg-white p-4">
          <div className="mb-2 text-[13px] font-bold">{t('cnt.better_hooks')}</div>
          <div className="space-y-1.5">{d.hooks.map((h, i) => <div key={i} className="flex items-start gap-2 rounded-xl border border-line px-3 py-2"><span className="min-w-0 flex-1 text-[14px] font-semibold">{hookText(h)}</span><CopyBtn text={hookText(h)} /></div>)}</div>
        </section>
      )}
      {!!d.script?.length && <ReelsView d={{ title: d.title, scenes: d.script, hooks: [] }} />}
      <Caption d={d} />
    </div>
  )
}

// ---------------------------------------------------------------- videodan kadrlar (video serverga yuklanmaydi)

async function videoFrames(file: File): Promise<string[]> {
  const url = URL.createObjectURL(file)
  const v = document.createElement('video')
  v.muted = true; v.playsInline = true; v.preload = 'auto'; v.src = url
  try {
    await new Promise<void>((res, rej) => { v.onloadeddata = () => res(); v.onerror = () => rej(new Error('bad video')); setTimeout(() => rej(new Error('timeout')), 15000) })
    const dur = Math.min(v.duration || 0, 180)
    if (!dur || !v.videoWidth) throw new Error('bad video')
    // hook muhim: boshidan 3 ta kadr, qolgani butun video bo'ylab
    const times = [0.2, Math.min(1.2, dur * .1), Math.min(2.5, dur * .2)]
    for (let i = 1; i <= 5; i++) times.push(Math.min(dur - 0.1, 3 + (dur - 3) * i / 5))
    const scale = Math.min(1, 640 / Math.max(v.videoWidth, v.videoHeight))
    const cv = document.createElement('canvas')
    cv.width = Math.round(v.videoWidth * scale); cv.height = Math.round(v.videoHeight * scale)
    const ctx = cv.getContext('2d')!
    const out: string[] = []
    for (const tt of times) {
      await new Promise<void>(res => { v.onseeked = () => res(); v.currentTime = Math.max(0, tt) })
      ctx.drawImage(v, 0, 0, cv.width, cv.height)
      out.push(cv.toDataURL('image/jpeg', 0.72))
    }
    return out
  } finally { URL.revokeObjectURL(url) }
}

// ---------------------------------------------------------------- karusel / post (canvas → PNG, dizaynni AI tanlaydi)

/** Lucide ikonkasi (canvas bilan bir xil ma'lumotdan) */
function IconSvg({ name, className = 'h-4 w-4' }: { name: string; className?: string }) {
  const node = ICONS[name] || ICONS.sparkles
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className={className}>
      {node.map(([tag, a], k) => createElement(tag, { key: k, ...a }))}
    </svg>
  )
}

function IconPick({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const off = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', off)
    return () => document.removeEventListener('mousedown', off)
  }, [open])
  return (
    <div ref={ref} className="relative shrink-0">
      <button type="button" onClick={() => setOpen(o => !o)}
        className={`grid h-9 w-9 place-items-center rounded-lg border ${value ? 'border-ink/30 bg-soft text-ink' : 'border-line text-ink-4 hover:bg-soft'}`}>
        <IconSvg name={value || 'sparkles'} />
      </button>
      {open && (
        <div className="absolute left-0 top-10 z-30 grid w-[264px] grid-cols-8 gap-0.5 rounded-xl border border-line bg-white p-1.5 shadow-pop">
          {ICON_NAMES.map(n => (
            <button key={n} type="button" title={n} onClick={() => { onChange(n); setOpen(false) }}
              className={`grid h-7 w-7 place-items-center rounded-md ${value === n ? 'bg-brand-600 text-white' : 'text-ink-2 hover:bg-soft'}`}><IconSvg name={n} className="h-4 w-4" /></button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Rasm yuklash plitkasi (rasm, logo, slayd rasmi) */
function ImageTile({ url, label, onChange, small }: { url: string; label: string; onChange: (url: string) => void; small?: boolean }) {
  const { t } = useI18n()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const pick = async (file: File) => {
    setBusy(true)
    try { onChange((await uploadImage(file)).image_url) }
    catch (e) { toast(e instanceof ApiError && e.code === 'image_too_large' ? t('err.image_too_large') : t('common.error'), 'error') }
    finally { setBusy(false) }
  }
  const box = small ? 'h-14 w-14' : 'h-[72px] w-[72px]'
  return (
    <div className="flex flex-col items-center gap-1">
      <label className={`group relative grid ${box} cursor-pointer place-items-center overflow-hidden rounded-xl border border-dashed ${url ? 'border-line bg-[repeating-conic-gradient(#f1f1f4_0_25%,#fff_0_50%)] bg-[length:12px_12px]' : 'border-ink-4/50 bg-soft hover:border-brand-300 hover:bg-brand-50'}`}>
        {busy ? <Loader2 className="h-5 w-5 animate-spin text-ink-3" />
          : url ? <img src={url} alt="" className="h-full w-full object-contain" />
          : <Upload className="h-5 w-5 text-ink-3" />}
        <input type="file" accept="image/jpeg,image/png,image/webp" className="hidden" onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) pick(f) }} />
        {url && !busy && (
          <button type="button" onClick={e => { e.preventDefault(); onChange('') }}
            className="absolute right-0.5 top-0.5 grid h-5 w-5 place-items-center rounded-full bg-ink/70 text-white opacity-0 transition group-hover:opacity-100"><X className="h-3 w-3" /></button>
        )}
      </label>
      <span className="text-[11px] font-semibold text-ink-3">{label}</span>
    </div>
  )
}

function SlideCanvas({ s, i, total, style, handle, photo, register, className }: {
  s: Slide; i: number; total: number; style: Style; handle: string; photo: string
  register?: (i: number, el: HTMLCanvasElement | null) => void; className?: string
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let live = true
    const sample = [s.title, s.body, s.kicker || '', s.note || '', ...(s.items || []), ...(s.badges || []).map(b => b.text), s.big || ''].join(' ')
    const tpl = parseTemplate(style.template)
    if (tpl) {
      Promise.all([loadPremiumFonts(sample), loadStickers(stickerNames(tpl.design, [s])), loadImage(style.photo || ''), loadImage(style.logo || '')])
        .then(([, st, im, lo]) => { if (live) drawPremium(el, s, i, total, style, handle, { stickers: st, img: im, logo: lo }) })
      return () => { live = false }
    }
    const usesPhoto = PHOTO_LAYOUTS.includes(layoutOf(s, i, total))
    const img = usesPhoto ? loadImage(s.image || style.photo || photo) : Promise.resolve(null)
    const bg = style.bg === 'photo' && style.bg_image ? loadImage(style.bg_image) : Promise.resolve(null)
    const logo = loadImage(style.logo || '')
    drawSlide(el, s, i, total, style, handle)
    Promise.all([loadFonts(style, sample), img, bg, logo]).then(([, im, bi, lo]) => {
      if (live) drawSlide(el, s, i, total, style, handle, { img: im, bg: bi, logo: lo })
    })
    return () => { live = false }
  }, [s, i, total, style, handle, photo])
  useEffect(() => { if (!register) return; register(i, ref.current); return () => register(i, null) }, [i, register])
  return <canvas ref={ref} width={W} height={H} className={className || 'aspect-[4/5] w-full rounded-xl shadow-card'} />
}

function download(cv: HTMLCanvasElement, name: string) {
  cv.toBlob(b => {
    if (!b) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(b)
    a.download = name
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 2000)
  }, 'image/png')
}

const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <div><div className="mb-1 text-[11.5px] font-bold uppercase tracking-wide text-ink-4">{label}</div>{children}</div>
)

/** Tanlangan slayd maydonlari — shablonga qarab */
function SlideEditor({ s, lay, mainPhoto, onChange }: { s: Slide; lay: string; mainPhoto: string; onChange: (p: Partial<Slide>) => void }) {
  const { t } = useI18n()
  const badges = s.badges || []
  const setBadge = (k: number, p: Partial<Badge>) => onChange({ badges: badges.map((b, j) => (j === k ? { ...b, ...p } : b)) })
  const hasItems = ['list', 'steps', 'compare', 'poster'].includes(lay)
  const hasBadges = ['features', 'hero', 'poster'].includes(lay)
  return (
    <div className="space-y-3">
      <Field label={t('cnt.f.title')}>
        <div className="flex gap-2">
          <IconPick value={s.icon || ''} onChange={v => onChange({ icon: v })} />
          <input className="input text-[13.5px] font-semibold" value={s.title} maxLength={120} onChange={e => onChange({ title: e.target.value })} />
        </div>
      </Field>
      {!['list', 'steps', 'compare', 'features'].includes(lay) && (
        <Field label={t(lay === 'poster' || lay === 'hero' ? 'cnt.f.sub' : 'cnt.f.body')}>
          <textarea className="input resize-y text-[13px]" rows={lay === 'text' || lay === 'quote' ? 4 : 2} value={s.body} maxLength={400} onChange={e => onChange({ body: e.target.value })} />
        </Field>
      )}
      {lay === 'poster' && (
        <Field label={t('cnt.f.kicker')}>
          <input className="input text-[13px]" value={s.kicker || ''} maxLength={40} onChange={e => onChange({ kicker: e.target.value })} />
        </Field>
      )}
      {hasItems && (
        <Field label={t('cnt.f.items')}>
          {lay === 'list' && (
            <div className="mb-1.5 flex gap-1.5">
              {([['', '01'], ['pos', '✓'], ['neg', '✕']] as const).map(([v, l]) => (
                <button key={v} onClick={() => onChange({ tone: v })} className={`flex-1 rounded-lg border py-1 text-[12.5px] font-bold ${(s.tone || '') === v ? 'border-ink bg-ink text-white' : 'border-line hover:bg-soft'}`}>{l}</button>
              ))}
            </div>
          )}
          <textarea className="input resize-y text-[13px]" rows={lay === 'compare' ? 3 : 5} value={(s.items || []).join('\n')}
            onChange={e => onChange({ items: e.target.value.split('\n').slice(0, 7) })} />
        </Field>
      )}
      {lay === 'poster' && (
        <Field label={t('cnt.f.note')}>
          <div className="flex gap-2">
            <IconPick value={s.note_icon || ''} onChange={v => onChange({ note_icon: v })} />
            <input className="input text-[13px]" value={s.note || ''} maxLength={160} onChange={e => onChange({ note: e.target.value })} />
          </div>
        </Field>
      )}
      {['number', 'cta', 'poster'].includes(lay) && (
        <Field label={t(lay === 'number' ? 'cnt.f.number' : 'cnt.f.big')}>
          <input className="input text-[13px]" value={s.big || ''} maxLength={lay === 'poster' ? 40 : 16} placeholder={lay === 'number' ? '87%' : ''} onChange={e => onChange({ big: e.target.value })} />
        </Field>
      )}
      {hasBadges && (
        <Field label={t('cnt.f.badges')}>
          <div className="space-y-1.5">
            {badges.map((b, k) => (
              <div key={k} className="flex gap-2">
                <IconPick value={b.icon} onChange={v => setBadge(k, { icon: v })} />
                <input className="input text-[13px]" value={b.text} maxLength={60} onChange={e => setBadge(k, { text: e.target.value })} />
                <button onClick={() => onChange({ badges: badges.filter((_, j) => j !== k) })} className="shrink-0 rounded-lg px-1.5 text-ink-4 hover:bg-soft hover:text-brand-600"><X className="h-4 w-4" /></button>
              </div>
            ))}
            {badges.length < (lay === 'features' ? 6 : 4) && (
              <button onClick={() => onChange({ badges: [...badges, { icon: 'check', text: '' }] })}
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[12.5px] font-medium text-ink-2 hover:bg-soft hover:text-ink"><Plus className="h-3.5 w-3.5" />{t('cnt.add')}</button>
            )}
          </div>
        </Field>
      )}
      {PHOTO_LAYOUTS.includes(lay) && (
        <Field label={t('cnt.f.image')}>
          <div className="flex items-center gap-3">
            <ImageTile small url={s.image || ''} label="" onChange={u => onChange({ image: u })} />
            {!s.image && <span className="text-[12px] text-ink-4">{mainPhoto ? t('cnt.f.image_main') : t('cnt.photo_hint')}</span>}
          </div>
        </Field>
      )}
    </div>
  )
}

/** Premium shablon rasmchasi (namunaviy matn bilan) */
function TplThumb({ id, lang, on, onClick, label }: { id: string; lang: string; on: boolean; onClick: () => void; label: string }) {
  const [src, setSrc] = useState('')
  useEffect(() => { let live = true; templateThumb(id, lang).then(u => { if (live) setSrc(u) }); return () => { live = false } }, [id, lang])
  return (
    <button type="button" onClick={onClick} className={`group relative overflow-hidden rounded-lg ring-offset-2 transition ${on ? 'ring-2 ring-ink' : 'ring-1 ring-black/5 hover:ring-black/20'}`}>
      {src ? <img src={src} alt="" className="aspect-[4/5] w-full object-cover transition group-hover:scale-[1.02]" /> : <div className="aspect-[4/5] w-full animate-pulse bg-soft" />}
      <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent px-2 pb-1.5 pt-5 text-left text-[11px] font-semibold text-white">{label}</span>
      {on && <span className="absolute right-1.5 top-1.5 grid h-6 w-6 place-items-center rounded-md bg-ink text-white"><Check className="h-3.5 w-3.5" /></span>}
    </button>
  )
}

/** 50 ta tayyor shablon galereyasi: foydalanuvchi tanlaydi, AI shu shablonni to'ldiradi */
function TemplateGallery({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { t, lang } = useI18n()
  const [cat, setCat] = useState<string>('')
  const list = TEMPLATES.filter(id => !cat || DESIGN_CAT[parseTemplate(id)!.design] === cat)
  const chip = (on: boolean) => `shrink-0 rounded-md border px-2.5 py-1 text-[12.5px] font-medium transition ${on ? 'border-ink bg-ink text-white' : 'border-line text-ink-3 hover:border-ink/20 hover:text-ink'}`
  return (
    <div>
      <div className="mb-2.5 text-[13.5px] font-semibold tracking-tight text-ink">{t('cnt.tpl_title')}</div>
      <div className="scrollbar-thin mb-2.5 flex gap-1.5 overflow-x-auto pb-1">
        <button type="button" onClick={() => setCat('')} className={chip(!cat)}>{t('cnt.tpl_all')}</button>
        {CATEGORIES.map(c => <button type="button" key={c} onClick={() => setCat(c)} className={chip(cat === c)}>{t(`cnt.cat.${c}` as TKey)}</button>)}
      </div>
      <div className="scrollbar-thin grid max-h-[520px] grid-cols-3 gap-2 overflow-y-auto p-0.5 sm:grid-cols-4 lg:grid-cols-5">
        <button type="button" onClick={() => onChange('')}
          className={`flex aspect-[4/5] flex-col items-center justify-center gap-2 rounded-lg border border-dashed p-2 text-center transition ${!value ? 'border-ink bg-soft/60 ring-1 ring-ink' : 'border-ink/20 hover:bg-soft/50'}`}>
          <Sparkles className="h-5 w-5 text-ink-2" />
          <span className="text-[12.5px] font-semibold text-ink">{t('cnt.tpl_ai')}</span>
          <span className="text-[11px] leading-snug text-ink-3">{t('cnt.tpl_ai_d')}</span>
        </button>
        {list.map(id => <TplThumb key={id} id={id} lang={lang} on={value === id} onClick={() => onChange(id)} label={t(`cnt.dz.${parseTemplate(id)!.design}` as TKey)} />)}
      </div>
    </div>
  )
}

/** Premium shablon slaydi maydonlari */
function PremiumEditor({ s, lay, onChange }: { s: Slide; lay: string; onChange: (p: Partial<Slide>) => void }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const hasItems = ['list', 'steps', 'compare', 'cover'].includes(lay)
  const hasBig = ['stat', 'cta', 'cover'].includes(lay)
  return (
    <div className="space-y-3">
      <Field label={t('cnt.f.title')}>
        <div className="relative flex gap-2">
          <button type="button" onClick={() => setOpen(o => !o)} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-line hover:bg-soft" title={t('cnt.f.sticker')}>
            <img src={stickerUrl(s.sticker || 'sparkles')} alt="" className="h-6 w-6" />
          </button>
          {open && (
            <div className="absolute left-0 top-10 z-30 grid w-[272px] grid-cols-8 gap-0.5 rounded-xl border border-line bg-white p-1.5 shadow-pop">
              {STICKERS.map(n => <button key={n} type="button" onClick={() => { onChange({ sticker: n }); setOpen(false) }} className={`grid h-7 w-7 place-items-center rounded-md ${s.sticker === n ? 'bg-brand-100' : 'hover:bg-soft'}`}><img src={stickerUrl(n)} alt={n} className="h-5 w-5" /></button>)}
            </div>
          )}
          <input className="input text-[13.5px] font-semibold" value={s.title} maxLength={120} onChange={e => onChange({ title: e.target.value })} />
        </div>
      </Field>
      <Field label={t('cnt.f.highlight')}>
        <input className="input text-[13px]" value={s.highlight || ''} maxLength={60} onChange={e => onChange({ highlight: e.target.value })} />
      </Field>
      {['text', 'cover'].includes(lay) && (
        <Field label={t('cnt.f.kicker')}><input className="input text-[13px]" value={s.kicker || ''} maxLength={40} onChange={e => onChange({ kicker: e.target.value })} /></Field>
      )}
      {!['list', 'steps', 'compare'].includes(lay) && (
        <Field label={t('cnt.f.body')}>
          <textarea className="input resize-y text-[13px]" rows={lay === 'text' || lay === 'quote' ? 4 : 2} value={s.body} maxLength={400} onChange={e => onChange({ body: e.target.value })} />
        </Field>
      )}
      {hasItems && (
        <Field label={t('cnt.f.items')}>
          {lay === 'list' && (
            <div className="mb-1.5 flex gap-1.5">
              {([['', '01'], ['pos', '✓'], ['neg', '✕']] as const).map(([v, l]) => (
                <button key={v} onClick={() => onChange({ tone: v })} className={`flex-1 rounded-lg border py-1 text-[12.5px] font-bold ${(s.tone || '') === v ? 'border-ink bg-ink text-white' : 'border-line hover:bg-soft'}`}>{l}</button>
              ))}
            </div>
          )}
          <textarea className="input resize-y text-[13px]" rows={lay === 'compare' || lay === 'cover' ? 2 : 5} value={(s.items || []).join('\n')}
            onChange={e => onChange({ items: e.target.value.split('\n').slice(0, 6) })} />
        </Field>
      )}
      {hasBig && (
        <Field label={t(lay === 'cta' ? 'cnt.f.big' : 'cnt.f.number')}>
          <input className="input text-[13px]" value={s.big || ''} maxLength={20} onChange={e => onChange({ big: e.target.value })} />
        </Field>
      )}
    </div>
  )
}

function CarouselView({ draft, photo, onSaved }: { draft: Draft; photo: string; onSaved: (d: Draft) => void }) {
  const { t } = useI18n()
  const { account } = useAuth()
  const toast = useToast()
  const initStyle = (): Style => ({ ...DEFAULT_STYLE, ...(draft.data.style || {}) })
  const [slides, setSlides] = useState<Slide[]>(draft.data.slides || [])
  const [style, setStyle] = useState<Style>(initStyle)
  const [sel, setSel] = useState(0)
  const [tab, setTab] = useState<'slide' | 'design'>('slide')
  const [saving, setSaving] = useState(false)
  const canvases = useRef<(HTMLCanvasElement | null)[]>([])
  const register = useCallback((i: number, el: HTMLCanvasElement | null) => { canvases.current[i] = el }, [])
  useEffect(() => { setSlides(draft.data.slides || []); setStyle(initStyle()); setSel(0) }, [draft])  // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify({ slides, style }) !== JSON.stringify({ slides: draft.data.slides || [], style: initStyle() })
  const edit = (i: number, patch: Partial<Slide>) => setSlides(xs => xs.map((x, k) => (k === i ? { ...x, ...patch } : x)))
  const save = async () => {
    setSaving(true)
    try { onSaved(await api.put<Draft>(`/api/content/${draft.id}`, { data: { ...draft.data, slides, style } })); toast(t('common.saved')) }
    catch { toast(t('common.error')) } finally { setSaving(false) }
  }
  const name = (i: number) => slides.length === 1 ? `post-${draft.id}.png` : `carousel-${draft.id}-${i + 1}.png`
  const all = async () => {
    for (let i = 0; i < slides.length; i++) {
      const cv = canvases.current[i]
      if (cv) download(cv, name(i))
      await new Promise(r => setTimeout(r, 350))
    }
  }
  const cur = slides[sel] || slides[0]
  if (!cur) return null
  const ptpl = parseTemplate(style.template)
  const lay = ptpl ? pLayout(cur, sel, slides.length) : layoutOf(cur, sel, slides.length)
  const handle = account?.username || ''
  const mainPhoto = style.photo || photo
  const chip = (on: boolean) => `rounded-lg border px-2.5 py-1 text-[12px] font-semibold transition ${on ? 'border-ink bg-ink text-white' : 'border-line hover:bg-soft'}`
  const go = (d: number) => setSel(x => Math.min(slides.length - 1, Math.max(0, x + d)))
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        {/* ko'rinish */}
        <div className="min-w-0 space-y-3">
          <div className="relative mx-auto max-w-[440px]">
            <SlideCanvas s={cur} i={sel} total={slides.length} style={style} handle={handle} photo={photo} className="aspect-[4/5] w-full rounded-2xl shadow-[0_12px_40px_-12px_rgba(16,24,40,.35)]" />
            {slides.length > 1 && <>
              <button onClick={() => go(-1)} disabled={sel === 0} className="absolute -left-4 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full bg-white shadow-card disabled:opacity-0"><ChevronLeft className="h-5 w-5" /></button>
              <button onClick={() => go(1)} disabled={sel === slides.length - 1} className="absolute -right-4 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full bg-white shadow-card disabled:opacity-0"><ChevronRight className="h-5 w-5" /></button>
            </>}
          </div>
          {/* barcha slaydlar (yuklab olish shulardan) */}
          <div className={`scrollbar-thin flex gap-2 overflow-x-auto pb-1 ${slides.length === 1 ? 'hidden' : 'justify-center'}`}>
            {slides.map((s, i) => (
              <button key={i} onClick={() => setSel(i)} className={`relative w-[74px] shrink-0 overflow-hidden rounded-lg ring-2 transition ${sel === i ? 'ring-brand-500' : 'ring-transparent opacity-75 hover:opacity-100'}`}>
                <SlideCanvas s={s} i={i} total={slides.length} style={style} handle={handle} photo={photo} register={register} className="aspect-[4/5] w-full" />
                <span className="absolute bottom-0.5 left-1 rounded bg-black/55 px-1 text-[10px] font-bold text-white">{i + 1}</span>
              </button>
            ))}
          </div>
        </div>

        {/* tahrirlash */}
        <div className="rounded-xl border border-line bg-white flex min-w-0 flex-col self-start">
          <div className="flex gap-1 border-b border-line p-1.5">
            {(['slide', 'design'] as const).map(k => (
              <button key={k} onClick={() => setTab(k)} className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-2 text-[13px] font-semibold ${tab === k ? 'bg-ink text-white' : 'text-ink-3 hover:bg-soft'}`}>
                {k === 'slide' ? <PenLine className="h-4 w-4" /> : <Palette className="h-4 w-4" />}
                {k === 'slide' ? `${t('cnt.tab_slide')}${slides.length > 1 ? ` ${sel + 1}/${slides.length}` : ''}` : t('cnt.tab_design')}
              </button>
            ))}
          </div>
          <div className="space-y-4 p-4">
            {tab === 'slide' ? <>
              {ptpl && slides.length > 1 && (
                <Field label={t('cnt.layout')}>
                  <div className="grid grid-cols-3 gap-1">
                    {P_LAYOUTS.filter(l => sel === 0 ? l === 'cover' : l !== 'cover').map(l => (
                      <button key={l} onClick={() => edit(sel, { layout: l })} className={`truncate rounded-lg border px-1.5 py-1.5 text-[12px] font-semibold ${lay === l ? 'border-ink bg-ink text-white' : 'border-line text-ink-2 hover:bg-soft'}`}>{t(`cnt.l.${l}` as TKey)}</button>
                    ))}
                  </div>
                </Field>
              )}
              {!ptpl && slides.length > 1 && (
                <Field label={t('cnt.layout')}>
                  <div className="grid grid-cols-3 gap-1">
                    {EDIT_LAYOUTS.map(l => (
                      <button key={l} onClick={() => edit(sel, { layout: l })} className={`truncate rounded-lg border px-1.5 py-1.5 text-[12px] font-semibold ${lay === l ? 'border-ink bg-ink text-white' : 'border-line text-ink-2 hover:bg-soft'}`}>{t(`cnt.l.${l}` as TKey)}</button>
                    ))}
                  </div>
                </Field>
              )}
              {ptpl ? <PremiumEditor s={cur} lay={lay} onChange={p => edit(sel, p)} /> : <SlideEditor s={cur} lay={lay} mainPhoto={mainPhoto} onChange={p => edit(sel, p)} />}
            </> : ptpl ? <>
              <div className="flex gap-4">
                <ImageTile url={style.photo || ''} label={t('cnt.photo')} onChange={u => setStyle(s => ({ ...s, photo: u || undefined }))} />
                <ImageTile url={style.logo || ''} label={t('cnt.logo')} onChange={u => setStyle(s => ({ ...s, logo: u || undefined }))} />
              </div>
              <Field label={t('cnt.tpl_theme')}>
                <div className="flex flex-wrap gap-2">
                  {THEME_KEYS.map(k => {
                    const th = THEMES[k]
                    return <button key={k} title={k} onClick={() => setStyle(s => ({ ...s, template: `${ptpl.design}-${k}` }))}
                      className={`h-9 w-9 rounded-full border-2 transition ${ptpl.theme === k ? 'scale-110 border-ink' : 'border-line'}`}
                      style={{ background: `linear-gradient(135deg, ${th.bg[1]} 50%, ${th.grad[1]} 50%)` }} />
                  })}
                </div>
              </Field>
              <Field label={t('cnt.layout')}>
                <div className="grid grid-cols-2 gap-1">
                  {DESIGNS.map(d => <button key={d} onClick={() => setStyle(s => ({ ...s, template: `${d}-${ptpl.theme}` }))} className={`truncate rounded-lg border px-1.5 py-1.5 text-[12px] font-semibold ${ptpl.design === d ? 'border-ink bg-ink text-white' : 'border-line text-ink-2 hover:bg-soft'}`}>{t(`cnt.dz.${d}` as TKey)}</button>)}
                </div>
              </Field>
            </> : <>
              <div className="flex gap-4">
                <ImageTile url={style.photo || ''} label={t('cnt.photo')} onChange={u => setStyle(s => ({ ...s, photo: u || undefined }))} />
                <ImageTile url={style.logo || ''} label={t('cnt.logo')} onChange={u => setStyle(s => ({ ...s, logo: u || undefined }))} />
                <p className="min-w-0 flex-1 self-center text-[12px] leading-snug text-ink-4">{t('cnt.photo_hint')}</p>
              </div>
              <Field label={t('cnt.palette')}>
                <div className="flex flex-wrap gap-2">
                  {EDIT_PALETTES.map(k => {
                    const p = PALETTES[k]
                    return (
                      <button key={k} onClick={() => setStyle(s => ({ ...s, palette: k }))} title={k}
                        className={`h-9 w-9 rounded-full border-2 transition ${style.palette === k ? 'scale-110 border-ink' : 'border-line'}`}
                        style={{ background: `linear-gradient(135deg, ${p.bg[0]} 52%, ${p.accent} 52%)` }} />
                    )
                  })}
                </div>
              </Field>
              <Field label={t('cnt.font')}>
                <div className="flex flex-wrap gap-1.5">{EDIT_FONTS.map(k => <button key={k} onClick={() => setStyle(s => ({ ...s, font: k }))} className={chip(style.font === k)} style={{ fontFamily: FONTS[k].head }}>{FONTS[k].label}</button>)}</div>
              </Field>
            </>}
          </div>
          <div className="mt-auto flex gap-2 border-t border-line p-3">
            {dirty && <Button size="sm" variant="secondary" loading={saving} onClick={save} className="shrink-0">{t('common.save')}</Button>}
            {slides.length > 1 && (
              <Button size="sm" variant="secondary" title={`PNG ${sel + 1}`} onClick={() => { const cv = canvases.current[sel]; if (cv) download(cv, name(sel)) }} className="shrink-0 px-2.5"><Download className="h-4 w-4" />{sel + 1}</Button>
            )}
            <Button size="sm" onClick={slides.length > 1 ? all : () => { const cv = canvases.current[0]; if (cv) download(cv, name(0)) }} className="min-w-0 flex-1 whitespace-nowrap">
              <Download className="h-4 w-4 shrink-0" /><span className="truncate">{slides.length > 1 ? t('cnt.download_all') : t('cnt.download')}</span>
            </Button>
          </div>
        </div>
      </div>
      <Caption d={draft.data} />
    </div>
  )
}

// ---------------------------------------------------------------- sahifa

/* ---------------------------------------------------------------- AI chat */

function ChatBox({ draft, mode, chatUsed, chatLimit, onDraft, onAction }: {
  draft: Draft | null; mode: 'free' | 'refine'; chatUsed: number; chatLimit: number | null | undefined
  onDraft: (d: Draft, used: number) => void; onAction?: (a: { kind: Kind; topic: string }) => void
}) {
  const { t, lang } = useI18n()
  const { account } = useAuth()
  const toast = useToast()
  const [msgs, setMsgs] = useState<ChatMsg[]>([])
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)
  const taRef = useRef<HTMLTextAreaElement>(null)
  const did = draft?.id
  useEffect(() => {
    if (!did) { setMsgs([]); return }
    api.get<{ messages: ChatMsg[] }>(`/api/content/${did}/chat`).then(r => setMsgs(r.messages)).catch(() => setMsgs([]))
  }, [did])
  useEffect(() => { if (msgs.length) endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }) }, [msgs.length, sending])
  useEffect(() => { const el = taRef.current; if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight, 160)}px` } }, [text])

  const send = async (raw?: string) => {
    const v = (raw ?? text).trim()
    if (!v || sending || !account) return
    setSending(true)
    setMsgs(m => [...m, { id: -Date.now(), role: 'user', text: v, action: null, changed: false }])
    setText('')
    try {
      const r = await api.post<{ draft: Draft; messages: ChatMsg[]; chat_used: number }>('/api/content/chat', { account_id: account.id, draft_id: did || undefined, text: v, lang })
      setMsgs(r.messages)
      onDraft(r.draft, r.chat_used)
    } catch (e) {
      setMsgs(m => m.filter(x => x.id > 0))
      setText(v)
      const code = e instanceof ApiError ? e.code : ''
      toast(code === 'chat_limit' ? t('cnt.chat_limit') : code === 'too_fast' ? t('cnt.chat_fast') : code === 'too_long' ? t('cnt.chat_long')
        : code === 'thread_full' ? t('cnt.chat_full') : code === 'plan_locked' ? t('cnt.locked') : code === 'ai_unavailable' ? t('int.ai.unavailable')
        : `${t('cnt.failed')}`, 'error')
    } finally { setSending(false) }
  }
  const free = mode === 'free'
  const quick: TKey[] = free ? ['cnt.q.f1', 'cnt.q.f2', 'cnt.q.f3', 'cnt.q.f4'] : ['cnt.q.shorter', 'cnt.q.stronger', 'cnt.q.other', 'cnt.q.simpler']
  const left = chatLimit == null ? null : Math.max(0, chatLimit - chatUsed)
  return (
    <div className={`overflow-hidden rounded-xl border border-line bg-white ${free ? 'flex min-h-[600px] flex-col' : ''}`}>
      <div className="flex items-center gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <div className="text-[13.5px] font-semibold text-ink">{free ? t('cnt.k.chat') : t('cnt.refine')}</div>
          <div className="truncate text-[12px] text-ink-3">{free ? t('cnt.chat_hint') : t('cnt.refine_hint')}</div>
        </div>
        {left != null && chatLimit ? (
          <div className="flex items-center gap-2 text-[11.5px] tabular-nums text-ink-3">
            <span className="hidden sm:inline">{t('cnt.chat_left', { n: left })}</span>
            <span className="h-1 w-16 overflow-hidden rounded-full bg-soft"><span className={`block h-full rounded-full ${left <= 5 ? 'bg-amber-500' : 'bg-ink'}`} style={{ width: `${Math.min(100, chatUsed / chatLimit * 100)}%` }} /></span>
          </div>
        ) : null}
      </div>

      <div className={`scrollbar-thin overflow-y-auto px-4 sm:px-5 ${free ? 'flex-1 py-5' : msgs.length ? 'max-h-[440px] py-4' : 'py-0'}`}>
        {!msgs.length && free && (
          <div className="mx-auto max-w-xl py-6">
            <div className="text-[20px] font-semibold tracking-tight text-ink">{t('cnt.chat_hello')}</div>
            <div className="mt-1 text-[13.5px] leading-relaxed text-ink-3">{t('cnt.chat_hello_d')}</div>
            <div className="mt-5 grid gap-2 sm:grid-cols-2">
              {quick.map(k => (
                <button key={k} disabled={sending} onClick={() => send(t(k))}
                  className="group flex items-center justify-between gap-2 rounded-lg border border-line px-3.5 py-3 text-left text-[13px] text-ink-2 transition hover:border-ink/20 hover:bg-soft/50">
                  <span>{t(k)}</span><ChevronRight className="h-4 w-4 shrink-0 text-ink-4 transition group-hover:translate-x-0.5 group-hover:text-ink" />
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="space-y-5">
          {msgs.map(m => m.role === 'user' ? (
            <div key={m.id} className="flex justify-end">
              <div className="max-w-[80%] whitespace-pre-wrap rounded-xl bg-soft px-3.5 py-2 text-[13.5px] leading-relaxed text-ink">{m.text}</div>
            </div>
          ) : (
            <div key={m.id} className="flex gap-3">
              <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md bg-ink text-white"><Sparkles className="h-3.5 w-3.5" /></span>
              <div className="min-w-0 flex-1">
                <div className="whitespace-pre-wrap text-[13.5px] leading-[1.7] text-ink-2">{m.text}</div>
                {(m.changed || (m.action && onAction)) && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {m.changed && <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11.5px] font-medium text-emerald-700"><Check className="h-3 w-3" />{t('cnt.chat_updated')}</span>}
                    {m.action && onAction && (
                      <button onClick={() => onAction(m.action!)} className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1 text-[12.5px] font-medium text-ink hover:bg-soft">
                        {t('cnt.chat_open', { tool: t(`cnt.k.${m.action.kind}` as TKey) })}<ChevronRight className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}
          {sending && (
            <div className="flex items-center gap-3">
              <span className="grid h-6 w-6 place-items-center rounded-md bg-ink text-white"><Sparkles className="h-3.5 w-3.5" /></span>
              <span className="flex items-center gap-2 text-[12.5px] text-ink-3"><Loader2 className="h-3.5 w-3.5 animate-spin" />{t('cnt.chat_typing')}</span>
            </div>
          )}
        </div>
        <div ref={endRef} />
      </div>

      <div className="p-3">
        <div className="rounded-xl border border-line bg-white transition focus-within:border-ink/30 focus-within:ring-[3px] focus-within:ring-ink/[0.06]">
          <textarea ref={taRef} rows={1} maxLength={1000} value={text} onChange={e => setText(e.target.value)} disabled={left === 0}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
            placeholder={left === 0 ? t('cnt.chat_limit') : free ? t('cnt.chat_ph') : t('cnt.refine_ph')}
            className="block max-h-40 w-full resize-none bg-transparent px-3.5 pb-1 pt-3 text-[14px] text-ink outline-none placeholder:text-ink-4" />
          <div className="flex items-center gap-1.5 px-2 pb-2 pt-1">
            <div className="scrollbar-thin flex min-w-0 flex-1 gap-1 overflow-x-auto">
              {(!free || msgs.length > 0) && quick.map(k => (
                <button key={k} disabled={sending || left === 0} onClick={() => send(t(k))}
                  className="shrink-0 rounded-md px-2 py-1 text-[12px] font-medium text-ink-3 transition hover:bg-soft hover:text-ink disabled:opacity-40">{t(k)}</button>
              ))}
            </div>
            {text.length > 800 && <span className="text-[11px] tabular-nums text-ink-4">{text.length}/1000</span>}
            <button onClick={() => send()} disabled={sending || !text.trim() || left === 0} title={t('cnt.chat_send')}
              className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ink text-white transition hover:bg-ink/85 disabled:bg-soft disabled:text-ink-4">
              {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUp className="h-4 w-4" />}
            </button>
          </div>
        </div>
        <div className="mt-1.5 hidden px-1 text-[11px] text-ink-4 sm:block">{t('cnt.chat_keys')}</div>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- ChatGPT uslubidagi asosiy ekran */

type AskMsg = ChatMsg & { draft_id?: number | null; draft?: Draft | null }

function ResultCard({ draft, onScript, onOpen }: { draft: Draft; onScript: (s: string) => void; onOpen: (d: Draft) => void }) {
  const { t } = useI18n()
  const { account } = useAuth()
  const K = KINDS.find(x => x.k === draft.kind)
  const Icon = K?.icon || Sparkles
  const d = draft.data
  const style: Style = { ...DEFAULT_STYLE, ...(d.style || {}) }
  const slides = d.slides || []
  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-line bg-white">
      <div className="flex items-center gap-2.5 border-b border-line bg-soft/40 px-4 py-2.5">
        <Icon className="h-4 w-4 shrink-0 text-ink-3" />
        <span className="text-[12px] font-medium text-ink-3">{K ? t(K.label) : ''}</span>
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink">{draft.title}</span>
        {draft.kind === 'carousel' && <button onClick={() => onOpen(draft)} className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[12px] font-medium text-ink-2 hover:bg-white hover:text-ink"><PenLine className="h-3.5 w-3.5" />{t('cnt.open_editor')}</button>}
      </div>
      <div className="p-3 sm:p-4">
        {draft.kind === 'carousel' ? (
          <button onClick={() => onOpen(draft)} className="scrollbar-thin -mx-1 flex w-[calc(100%+8px)] gap-2 overflow-x-auto px-1 pb-1 text-left">
            {slides.map((s, i) => (
              <div key={i} className="w-[150px] shrink-0 sm:w-[170px]">
                <SlideCanvas s={s} i={i} total={slides.length} style={style} handle={account?.username || ''} photo={style.photo || ''} className="aspect-[4/5] w-full rounded-lg ring-1 ring-black/5" />
              </div>
            ))}
          </button>
        ) : draft.kind === 'hooks' ? <HooksView d={d} onScript={onScript} />
          : draft.kind === 'reels' ? <ReelsView d={d} />
          : draft.kind === 'plan' ? <PlanView d={d} onScript={onScript} />
          : draft.kind === 'audit' ? <AuditView d={d} />
          : draft.kind === 'review' ? <ReviewView d={d} /> : null}
      </div>
    </div>
  )
}

function Modal({ open, onClose, wide, children, title }: { open: boolean; onClose: () => void; wide?: boolean; title: string; children: ReactNode }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/40 p-3 backdrop-blur-[2px] sm:p-8" onClick={onClose}>
      <div className={`w-full ${wide ? 'max-w-6xl' : 'max-w-4xl'} overflow-hidden rounded-xl bg-white shadow-2xl`} onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1 truncate text-[14px] font-semibold">{title}</div>
          <button onClick={onClose} className="rounded-md p-1.5 text-ink-3 hover:bg-soft"><X className="h-4 w-4" /></button>
        </div>
        <div className="p-4 sm:p-5">{children}</div>
      </div>
    </div>
  )
}

export default function Content() {
  const { t, lang } = useI18n()
  const { account } = useAuth()
  const toast = useToast()
  const timeAgo = useTimeAgo()
  const [list, setList] = useState<ListResp | null>(null)
  const [thread, setThread] = useState<Draft | null>(null)      // joriy suhbat (kind=chat)
  const [legacy, setLegacy] = useState<Draft | null>(null)      // eski, suhbatsiz natija
  const [msgs, setMsgs] = useState<AskMsg[]>([])
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [tpl, setTpl] = useState('')
  const [frames, setFrames] = useState<string[]>([])
  const [videoName, setVideoName] = useState('')
  const [photo, setPhoto] = useState('')
  const [attachBusy, setAttachBusy] = useState(false)
  const [tplOpen, setTplOpen] = useState(false)
  const [editor, setEditor] = useState<Draft | null>(null)
  const [sideOpen, setSideOpen] = useState(false)
  const taRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const load = useCallback(() => {
    if (!account) return
    api.get<ListResp>(`/api/content?account_id=${account.id}`).then(setList).catch(() => setList({ items: [], used_today: 0, daily_limit: 0, ai_available: false }))
  }, [account])
  useEffect(load, [load])
  useEffect(() => { const el = taRef.current; if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight, 200)}px` } }, [text])
  useEffect(() => { if (msgs.length) endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs.length, sending])
  if (!account) return <Onboarding />

  const items = (list?.items || []).filter(d => !(d.params as { thread_id?: number }).thread_id)
  const newChat = () => { setThread(null); setLegacy(null); setMsgs([]); setText(''); setSideOpen(false); setTimeout(() => taRef.current?.focus(), 30) }
  const openItem = (d: Draft) => {
    setSideOpen(false)
    if (d.kind === 'chat') {
      setLegacy(null); setThread(d); setMsgs([])
      api.get<{ messages: AskMsg[] }>(`/api/content/${d.id}/chat`).then(r => setMsgs(r.messages)).catch(() => setMsgs([]))
    } else { setThread(null); setMsgs([]); setLegacy(d) }
  }
  const remove = async (d: Draft) => {
    if (!confirm(`${d.title}\n${t('common.confirm_delete')}`)) return
    await api.del(`/api/content/${d.id}`).catch(() => {})
    if (thread?.id === d.id || legacy?.id === d.id) newChat()
    load()
  }
  const clearAttach = () => { setTpl(''); setFrames([]); setVideoName(''); setPhoto('') }
  const send = async (raw?: string) => {
    const v = (raw ?? text).trim()
    if (!v || sending) return
    if (legacy) setLegacy(null)
    setSending(true)
    setMsgs(m => [...m, { id: -Date.now(), role: 'user', text: v, action: null, changed: false }])
    setText('')
    try {
      const r = await api.post<{ thread: Draft; messages: AskMsg[]; chat_used: number; used_today: number }>('/api/content/ask', {
        account_id: account.id, thread_id: thread?.id || undefined, text: v, lang,
        template: tpl || undefined, frames: frames.length ? frames : undefined, photo: photo || undefined,
      })
      setThread(r.thread); setMsgs(r.messages); clearAttach()
      setList(l => l ? { ...l, chat_used: r.chat_used, used_today: r.used_today, items: [r.thread, ...l.items.filter(x => x.id !== r.thread.id)] } : l)
    } catch (e) {
      setMsgs(m => m.filter(x => x.id > 0)); setText(v)
      const code = e instanceof ApiError ? e.code : ''
      const detail = e instanceof ApiError && e.detail ? `: ${e.detail}` : ''
      toast(code === 'chat_limit' ? t('cnt.chat_limit') : code === 'daily_limit' ? t('cnt.limit') : code === 'too_fast' ? t('cnt.chat_fast')
        : code === 'too_long' ? t('cnt.chat_long') : code === 'thread_full' ? t('cnt.chat_full') : code === 'plan_locked' ? t('cnt.locked')
        : code === 'ai_unavailable' ? t('int.ai.unavailable') : code === 'ig_error' ? t('cnt.ig_error') : code === 'need_media' ? t('cnt.need_photo')
        : `${t('cnt.failed')}${detail}`, 'error')
    } finally { setSending(false) }
  }
  const pickFile = async (f?: File) => {
    if (!f) return
    setAttachBusy(true)
    try {
      if (f.type.startsWith('video/')) { setFrames(await videoFrames(f)); setVideoName(f.name) }
      else {
        let url = (await uploadImage(f)).image_url
        const tp0 = parseTemplate(tpl)
        if (tp0 && PHOTO_DESIGNS.includes(tp0.design)) {
          try { url = (await api.post<{ image_url: string }>('/api/content/cutout', { image: url })).image_url } catch { toast(t('cnt.cut_fail')) }
        }
        setPhoto(url)
      }
    } catch { toast(t('cnt.video_bad'), 'error') }
    finally { setAttachBusy(false) }
  }
  const starters: { k: Kind; icon: typeof Film; label: TKey; run: () => void }[] = [
    { k: 'hooks', icon: Lightbulb, label: 'cnt.k.hooks', run: () => { setText(t('cnt.p.hooks')); taRef.current?.focus() } },
    { k: 'reels', icon: Clapperboard, label: 'cnt.k.reels', run: () => { setText(t('cnt.p.reels')); taRef.current?.focus() } },
    { k: 'carousel', icon: GalleryHorizontalEnd, label: 'cnt.k.carousel', run: () => { setText(t('cnt.p.carousel')); setTplOpen(true) } },
    { k: 'plan', icon: CalendarDays, label: 'cnt.k.plan', run: () => send(t('cnt.p.plan')) },
    { k: 'audit', icon: ScanSearch, label: 'cnt.k.audit', run: () => send(t('cnt.p.audit')) },
    { k: 'review', icon: Video, label: 'cnt.k.review', run: () => fileRef.current?.click() },
  ]
  const toScript = (s: string) => send(`${t('cnt.p.reels')}${s}`)
  const lastByDraft = new Map<number, number>()
  msgs.forEach((m, i) => { if (m.draft_id) lastByDraft.set(m.draft_id, i) })
  const locked = list?.daily_limit === 0
  const empty = !msgs.length && !legacy
  const tplInfo = parseTemplate(tpl)
  const chatLeft = list?.chat_limit ? Math.max(0, list.chat_limit - (list.chat_used || 0)) : null

  const composer = (
    <div className="w-full">
      <div className="rounded-2xl border border-line bg-white shadow-[0_1px_3px_rgba(16,24,40,.06)] transition focus-within:border-ink/25 focus-within:shadow-[0_4px_16px_-6px_rgba(16,24,40,.15)]">
        {(tplInfo || frames.length > 0 || photo || attachBusy) && (
          <div className="flex flex-wrap gap-2 px-3 pt-3">
            {tplInfo && <span className="inline-flex items-center gap-2 rounded-lg border border-line py-1 pl-1 pr-2 text-[12px] font-medium text-ink-2"><TplMini id={tpl} />{t(`cnt.dz.${tplInfo.design}` as TKey)}<button onClick={() => setTpl('')} className="text-ink-4 hover:text-ink"><X className="h-3.5 w-3.5" /></button></span>}
            {frames.length > 0 && <span className="inline-flex items-center gap-2 rounded-lg border border-line py-1 pl-1 pr-2 text-[12px] font-medium text-ink-2"><img src={frames[0]} className="h-8 w-6 rounded object-cover" /><span className="max-w-[160px] truncate">{videoName}</span><button onClick={() => { setFrames([]); setVideoName('') }} className="text-ink-4 hover:text-ink"><X className="h-3.5 w-3.5" /></button></span>}
            {photo && <span className="inline-flex items-center gap-2 rounded-lg border border-line py-1 pl-1 pr-2 text-[12px] font-medium text-ink-2"><img src={photo} className="h-8 w-8 rounded object-cover" />{t('cnt.photo')}<button onClick={() => setPhoto('')} className="text-ink-4 hover:text-ink"><X className="h-3.5 w-3.5" /></button></span>}
            {attachBusy && <span className="inline-flex items-center gap-1.5 px-1 text-[12px] text-ink-3"><Loader2 className="h-3.5 w-3.5 animate-spin" />{t('cnt.attaching')}</span>}
          </div>
        )}
        <textarea ref={taRef} rows={1} maxLength={1000} value={text} onChange={e => setText(e.target.value)} disabled={chatLeft === 0 || locked}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
          placeholder={locked ? t('cnt.locked') : chatLeft === 0 ? t('cnt.chat_limit') : t('cnt.ask_ph')}
          className="block max-h-[200px] w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[15px] leading-relaxed text-ink outline-none placeholder:text-ink-4" />
        <div className="flex items-center gap-1 px-2.5 pb-2.5 pt-1">
          <button onClick={() => fileRef.current?.click()} title={t('cnt.attach')} className="grid h-8 w-8 place-items-center rounded-lg text-ink-3 transition hover:bg-soft hover:text-ink"><Paperclip className="h-4 w-4" /></button>
          <button onClick={() => setTplOpen(true)} title={t('cnt.tpl_title')} className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2 text-[12.5px] font-medium text-ink-3 transition hover:bg-soft hover:text-ink"><LayoutTemplate className="h-4 w-4" /><span className="hidden sm:inline">{t('cnt.templates')}</span></button>
          <div className="flex-1" />
          {text.length > 800 && <span className="mr-1 text-[11px] tabular-nums text-ink-4">{text.length}/1000</span>}
          <button onClick={() => send()} disabled={sending || !text.trim() || chatLeft === 0 || locked} title={t('cnt.chat_send')}
            className="grid h-8 w-8 place-items-center rounded-lg bg-ink text-white transition hover:bg-ink/85 disabled:bg-soft disabled:text-ink-4">
            {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUp className="h-4 w-4" />}
          </button>
        </div>
      </div>
      <input ref={fileRef} type="file" accept="video/*,image/jpeg,image/png,image/webp" className="hidden" onChange={e => { pickFile(e.target.files?.[0]); e.target.value = '' }} />
    </div>
  )

  const sidebar = (
    <div className="flex h-full flex-col">
      <button onClick={newChat} className="mb-3 inline-flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-2 text-[13px] font-medium text-ink hover:bg-soft"><Plus className="h-4 w-4" />{t('cnt.new_chat')}</button>
      <div className="px-1 pb-1.5 text-[11px] font-medium uppercase tracking-[0.08em] text-ink-4">{t('cnt.history')}</div>
      <div className="scrollbar-thin -mx-1 min-h-0 flex-1 overflow-y-auto px-1">
        {!list ? <div className="p-4 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-ink-4" /></div>
          : !items.length ? <div className="px-1 py-3 text-[12.5px] text-ink-4">{t('cnt.history_empty')}</div>
          : items.map(d => {
            const on = thread?.id === d.id || legacy?.id === d.id
            const Icon = d.kind === 'chat' ? MessageCircle : (KINDS.find(x => x.k === d.kind)?.icon || Sparkles)
            return (
              <div key={d.id} className={`group flex items-center gap-1 rounded-lg ${on ? 'bg-soft' : 'hover:bg-soft/60'}`}>
                <button onClick={() => openItem(d)} className="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left">
                  <Icon className="h-3.5 w-3.5 shrink-0 text-ink-4" />
                  <span className="min-w-0"><span className={`block truncate text-[13px] ${on ? 'font-medium text-ink' : 'text-ink-2'}`}>{d.title}</span><span className="block text-[11px] text-ink-4">{timeAgo(d.created_at)}</span></span>
                </button>
                <button onClick={() => remove(d)} title={t('common.delete')} className="mr-1 rounded p-1 text-ink-4 opacity-0 hover:text-ink group-hover:opacity-100"><Trash2 className="h-3.5 w-3.5" /></button>
              </div>
            )
          })}
      </div>
      {list && (
        <div className="mt-3 space-y-1.5 border-t border-line pt-3 text-[11.5px] text-ink-3">
          {list.daily_limit ? <div className="flex justify-between"><span>{t('cnt.gen_today')}</span><span className="tabular-nums">{list.used_today} / {list.daily_limit}</span></div> : null}
          {list.chat_limit ? <div className="flex justify-between"><span>{t('cnt.msg_today')}</span><span className="tabular-nums">{list.chat_used || 0} / {list.chat_limit}</span></div> : null}
        </div>
      )}
    </div>
  )

  return (
    <>
      {list && !list.ai_available && <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-[13px] text-amber-800">{t('int.ai.unavailable')}</div>}
      {locked && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg bg-ink px-4 py-3 text-[13.5px] text-white">
          <Lock className="h-4 w-4 shrink-0 text-white/70" /><span className="min-w-0 flex-1">{t('cnt.locked')}</span>
          <Link to="/app/billing" className="rounded-lg bg-white px-3 py-1.5 text-[13px] font-semibold text-ink hover:bg-white/90">{t('cnt.locked_btn')}</Link>
        </div>
      )}
      <div className="grid min-h-[calc(100vh-140px)] grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
        <aside className="hidden lg:block"><div className="sticky top-6 h-[calc(100vh-120px)]">{sidebar}</div></aside>

        <section className="flex min-w-0 flex-col">
          <div className="mb-2 flex items-center gap-2 lg:hidden">
            <button onClick={() => setSideOpen(true)} className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-white px-2.5 py-1.5 text-[12.5px] font-medium"><History className="h-4 w-4" />{t('cnt.history')}</button>
            <button onClick={newChat} className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-white px-2.5 py-1.5 text-[12.5px] font-medium"><Plus className="h-4 w-4" />{t('cnt.new_chat')}</button>
          </div>

          {empty ? (
            <div className="flex flex-1 flex-col items-center justify-center py-10">
              <div className="mx-auto w-full max-w-2xl">
                <h1 className="text-center text-[26px] font-semibold tracking-tight text-ink sm:text-[30px]">{t('cnt.hero')}</h1>
                <p className="mx-auto mt-2 max-w-md text-center text-[14px] text-ink-3">{t('cnt.hero_d')}</p>
                <div className="mt-7">{composer}</div>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  {starters.map(({ k, icon: Icon, label, run }) => (
                    <button key={k} onClick={run} disabled={sending || locked} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white px-3 py-1.5 text-[12.5px] font-medium text-ink-2 transition hover:border-ink/20 hover:text-ink disabled:opacity-50">
                      <Icon className="h-3.5 w-3.5 text-ink-4" />{t(label)}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <>
              <div className="mx-auto w-full max-w-3xl flex-1 space-y-6 pb-6 pt-2">
                {legacy && (
                  <div>
                    <ResultCard draft={legacy} onScript={toScript} onOpen={setEditor} />
                    <div className="mt-4"><ChatBox draft={legacy} mode="refine" chatUsed={list?.chat_used ?? 0} chatLimit={list?.chat_limit} onDraft={(d, u) => { setLegacy(d); setList(l => l ? { ...l, chat_used: u } : l) }} /></div>
                  </div>
                )}
                {msgs.map((m, i) => m.role === 'user' ? (
                  <div key={m.id} className="flex justify-end">
                    <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl border border-line bg-white px-4 py-2.5 text-[14px] leading-relaxed text-ink shadow-[0_1px_2px_rgba(16,24,40,.04)]">{m.text}</div>
                  </div>
                ) : (
                  <div key={m.id} className="flex gap-3">
                    <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-ink text-white"><Sparkles className="h-3.5 w-3.5" /></span>
                    <div className="min-w-0 flex-1">
                      {m.text && <div className="whitespace-pre-wrap pt-0.5 text-[14px] leading-[1.75] text-ink-2">{m.text}</div>}
                      {m.changed && <div className="mt-1.5 inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11.5px] font-medium text-emerald-700"><Check className="h-3 w-3" />{t('cnt.chat_updated')}</div>}
                      {m.draft && m.draft_id && lastByDraft.get(m.draft_id) === i && <ResultCard draft={m.draft} onScript={toScript} onOpen={setEditor} />}
                    </div>
                  </div>
                ))}
                {sending && (
                  <div className="flex items-center gap-3">
                    <span className="grid h-7 w-7 place-items-center rounded-lg bg-ink text-white"><Sparkles className="h-3.5 w-3.5" /></span>
                    <span className="flex items-center gap-2 text-[13px] text-ink-3"><Loader2 className="h-3.5 w-3.5 animate-spin" />{t('cnt.thinking')}</span>
                  </div>
                )}
                <div ref={endRef} />
              </div>
              {!legacy && (
                <div className="sticky bottom-0 bg-gradient-to-t from-[#f7f7f9] via-[#f7f7f9] to-transparent pb-4 pt-6">
                  <div className="mx-auto max-w-3xl">{composer}<div className="mt-1.5 text-center text-[11px] text-ink-4">{t('cnt.ask_note')}</div></div>
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {/* mobil tarix */}
      {sideOpen && <div className="fixed inset-0 z-40 bg-ink/30" onClick={() => setSideOpen(false)} />}
      <aside className={`fixed inset-y-0 left-0 z-50 w-[280px] bg-white p-4 shadow-2xl transition-transform lg:hidden ${sideOpen ? 'translate-x-0' : '-translate-x-full'}`}>{sidebar}</aside>

      <Modal open={tplOpen} onClose={() => setTplOpen(false)} title={t('cnt.templates')}>
        <TemplateGallery value={tpl} onChange={id => { setTpl(id); setTplOpen(false); if (!text.trim()) setText(t('cnt.p.carousel')); setTimeout(() => taRef.current?.focus(), 30) }} />
      </Modal>
      <Modal open={!!editor} onClose={() => setEditor(null)} wide title={editor?.title || ''}>
        {editor && <CarouselView draft={editor} photo="" onSaved={d => { setEditor(d); setMsgs(ms => ms.map(m => m.draft?.id === d.id ? { ...m, draft: d } : m)); if (legacy?.id === d.id) setLegacy(d) }} />}
      </Modal>
    </>
  )
}

function TplMini({ id }: { id: string }) {
  const { lang } = useI18n()
  const [src, setSrc] = useState('')
  useEffect(() => { let on = true; templateThumb(id, lang).then(u => { if (on) setSrc(u) }).catch(() => {}); return () => { on = false } }, [id, lang])
  return src ? <img src={src} alt="" className="h-8 w-[26px] rounded object-cover" /> : <span className="h-8 w-[26px] rounded bg-soft" />
}
