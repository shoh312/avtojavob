/**
 * Premium karusel shablonlari: 10 dizayn × 5 rang mavzusi = 50 ta tayyor shablon.
 * Foydalanuvchi galereyadan tanlaydi, AI faqat matnni to'ldiradi; chizish shu yerda (canvas).
 * Shablon id: `${dizayn}-${mavzu}`, masalan "face-neon". Backend'dagi ro'yxat (app/content.py) bilan bir xil bo'lishi shart.
 */

import { fit, isCutout, loadImage, norm, rrect, coverImg, ensureFontsCss, W, H, type Slide, type Style } from './carousel'

type Ctx = CanvasRenderingContext2D

// ---------------------------------------------------------------- ro'yxatlar

export const DESIGNS = ['face', 'story', 'sales', 'edu', 'bold', 'glass', 'spheres', 'stickers', 'compare', 'promo'] as const
export type Design = typeof DESIGNS[number]
export const CATEGORIES = ['sales', 'edu', 'story', 'brand', 'promo'] as const
export const DESIGN_CAT: Record<Design, typeof CATEGORIES[number]> = {
  face: 'brand', story: 'story', sales: 'sales', edu: 'edu', bold: 'brand', glass: 'sales', spheres: 'edu', stickers: 'story', compare: 'edu', promo: 'promo',
}
/** Rasm (odam / mahsulot) kerak bo'ladigan dizaynlar */
export const PHOTO_DESIGNS: Design[] = ['face']

type Theme = {
  dark: boolean; bg: [string, string, string]; orbs: [string, string, string]; grad: [string, string, string]
  text: string; body: string; muted: string; accent: string; onAccent: string; card: string; stroke: string
}
export const THEMES: Record<string, Theme> = {
  neon: { dark: true, bg: ['#0a0416', '#26083a', '#5c0a28'], orbs: ['#e5161f', '#8c28ff', '#ff5a3c'], grad: ['#ffb03c', '#ff3c6e', '#aa50ff'],
    text: '#ffffff', body: 'rgba(255,255,255,.84)', muted: 'rgba(255,255,255,.55)', accent: '#ff2d55', onAccent: '#ffffff', card: 'rgba(255,255,255,.12)', stroke: 'rgba(255,255,255,.28)' },
  ocean: { dark: true, bg: ['#030b1a', '#072747', '#0b4a6e'], orbs: ['#00c2ff', '#2f6bff', '#00ffa3'], grad: ['#5ef2ff', '#3d8bff', '#8f5bff'],
    text: '#ffffff', body: 'rgba(255,255,255,.84)', muted: 'rgba(255,255,255,.55)', accent: '#2fd5ff', onAccent: '#031020', card: 'rgba(255,255,255,.11)', stroke: 'rgba(255,255,255,.26)' },
  sunset: { dark: true, bg: ['#140505', '#3a0f0a', '#6b1d0a'], orbs: ['#ff7a1a', '#ff2d55', '#ffcf3d'], grad: ['#ffe14d', '#ff8a1a', '#ff2d55'],
    text: '#ffffff', body: 'rgba(255,255,255,.86)', muted: 'rgba(255,255,255,.55)', accent: '#ff8a1a', onAccent: '#1a0703', card: 'rgba(255,255,255,.12)', stroke: 'rgba(255,255,255,.28)' },
  candy: { dark: false, bg: ['#fff4fb', '#ffe0f3', '#efe0ff'], orbs: ['#ff7ad9', '#b06bff', '#ffb3e6'], grad: ['#ff2d95', '#b03cff', '#6a3cff'],
    text: '#2a0f3a', body: '#56406c', muted: '#9b88ad', accent: '#d42fa0', onAccent: '#ffffff', card: 'rgba(255,255,255,.72)', stroke: 'rgba(120,40,160,.12)' },
  clean: { dark: false, bg: ['#ffffff', '#f5f5f7', '#ececf1'], orbs: ['#ff3b30', '#ffd23f', '#ff8a8a'], grad: ['#ff5a36', '#e5161f', '#a3101a'],
    text: '#0b0b10', body: '#3d3d47', muted: '#8d8d99', accent: '#e5161f', onAccent: '#ffffff', card: '#ffffff', stroke: 'rgba(0,0,0,.07)' },
}
export const THEME_KEYS = Object.keys(THEMES)
export const TEMPLATES = DESIGNS.flatMap(d => THEME_KEYS.map(t => `${d}-${t}`))

export const STICKERS = ['fire', 'rocket', 'chart', 'chat', 'star', 'sparkles', 'money', 'gem', 'bulb', 'target', 'trophy', 'gift', 'bags', 'phone',
  'clock', 'hundred', 'check', 'cross', 'heart', 'party', 'crown', 'megaphone', 'camera', 'books', 'grad', 'warning', 'eyes', 'lock', 'calendar',
  'bell', 'package', 'cash', 'bolt', 'pin', 'magnet', 'key', 'brain', 'hourglass', 'house', 'car']
export const stickerUrl = (n: string) => `/stickers/${STICKERS.includes(n) ? n : 'sparkles'}.png`

export function parseTemplate(id?: string): { design: Design; theme: string } | null {
  const [d, t] = (id || '').split('-')
  return (DESIGNS as readonly string[]).includes(d) && THEMES[t] ? { design: d as Design, theme: t } : null
}

/** Har dizayn o'z bezak stikerlarini ishlatadi (slayd stikeridan tashqari) */
const DECOR: Record<Design, string[]> = {
  face: ['chat', 'fire', 'chart'], story: ['eyes', 'sparkles'], sales: ['cross', 'check', 'money'], edu: ['chart', 'books', 'bulb'],
  bold: ['bolt', 'star'], glass: ['chat', 'fire', 'bell'], spheres: ['sparkles', 'star'], stickers: ['rocket', 'heart', 'fire', 'star', 'gem', 'party'],
  compare: ['cross', 'check'], promo: ['gift', 'party', 'clock'],
}
export function stickerNames(design: Design, slides: Slide[]) {
  return [...new Set([...DECOR[design], 'check', 'cross', ...slides.map(s => s.sticker || '').filter(Boolean)])]
}

// ---------------------------------------------------------------- shriftlar va rasmlar

const FAM = 'Montserrat'  // tojik harflari (ҳ ӯ ҷ қ ғ ӣ) bor
export async function loadPremiumFonts(sample: string) {
  await ensureFontsCss()
  const text = sample.slice(0, 400) || 'Aa'
  await Promise.all([900, 800, 700, 600].map(w => document.fonts.load(`${w} 60px "${FAM}"`, text))).catch(() => {})
}
export async function loadStickers(names: string[]) {
  const imgs = await Promise.all(names.map(n => loadImage(stickerUrl(n))))
  return Object.fromEntries(names.map((n, k) => [n, imgs[k]])) as Record<string, HTMLImageElement | null>
}

// ---------------------------------------------------------------- yordamchilar

type E = {
  ctx: Ctx; th: Theme; design: Design; i: number; total: number; s: Slide; handle: string
  img: HTMLImageElement | null; logo: HTMLImageElement | null; st: Record<string, HTMLImageElement | null>; hl: Set<string>
}
const PAD = 88, CW = W - PAD * 2

function rand(seed: number) {
  let x = seed * 9301 + 49297
  return () => { x = (x * 9301 + 49297) % 233280; return x / 233280 }
}
function hash(s: string) { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) | 0; return Math.abs(h) }

function orb(ctx: Ctx, x: number, y: number, r: number, color: string, a: number) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r)
  g.addColorStop(0, color); g.addColorStop(1, 'rgba(0,0,0,0)')
  ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = g; ctx.fillRect(x - r, y - r, r * 2, r * 2); ctx.restore()
}

/** Yaltiroq 3D shar (och mavzular uchun) */
function sphere(ctx: Ctx, x: number, y: number, r: number, color: string) {
  ctx.save()
  ctx.shadowColor = 'rgba(80,20,120,.25)'; ctx.shadowBlur = r * 0.6; ctx.shadowOffsetY = r * 0.25
  const g = ctx.createRadialGradient(x - r * 0.35, y - r * 0.4, r * 0.05, x, y, r)
  g.addColorStop(0, '#ffffff'); g.addColorStop(0.25, color); g.addColorStop(1, shade(color, -0.45))
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill()
  ctx.restore()
}
function shade(hex: string, k: number) {
  const n = parseInt(hex.slice(1), 16)
  const f = (v: number) => Math.max(0, Math.min(255, Math.round(k < 0 ? v * (1 + k) : v + (255 - v) * k)))
  return `rgb(${f(n >> 16)},${f((n >> 8) & 255)},${f(n & 255)})`
}

function background(e: E) {
  const { ctx, th, design, i } = e
  const r = rand(hash(design) + i * 7 + 3)
  const g = ctx.createLinearGradient(0, 0, W * 0.4, H)
  g.addColorStop(0, th.bg[0]); g.addColorStop(0.55, th.bg[1]); g.addColorStop(1, th.bg[2])
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H)
  const flip = i % 2 === 1
  if (th.dark) {
    orb(ctx, flip ? W * 0.12 : W * 0.88, H * (0.15 + r() * 0.1), 640, th.orbs[0], 0.55)
    orb(ctx, flip ? W * 0.9 : W * 0.1, H * (0.88 + r() * 0.08), 700, th.orbs[1], 0.45)
    orb(ctx, W * (0.3 + r() * 0.4), H * 0.55, 420, th.orbs[2], 0.18)
    ctx.save()
    for (let k = 0; k < 22; k++) {  // bokeh
      const x = r() * W, y = r() * H, rr = 4 + r() * 26
      ctx.globalAlpha = 0.08 + r() * 0.16; ctx.fillStyle = k % 3 ? '#ffffff' : th.orbs[0]
      ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fill()
    }
    ctx.restore()
    const v = ctx.createRadialGradient(W / 2, H / 2, H * 0.3, W / 2, H / 2, H * 0.85)  // vinyetka
    v.addColorStop(0, 'rgba(0,0,0,0)'); v.addColorStop(1, 'rgba(0,0,0,.45)')
    ctx.fillStyle = v; ctx.fillRect(0, 0, W, H)
  } else {
    orb(ctx, flip ? W * 0.1 : W * 0.9, H * 0.1, 620, th.orbs[0], 0.32)
    orb(ctx, flip ? W * 0.95 : W * 0.05, H * 0.92, 620, th.orbs[1], 0.26)
    const n = design === 'spheres' ? 7 : 3
    for (let k = 0; k < n; k++) {
      const big = design === 'spheres' ? 30 + r() * 70 : 18 + r() * 34
      const edge = design !== 'spheres' || r() < 0.5
      const x = edge ? (r() < 0.5 ? r() * 160 : W - r() * 160) : r() * W
      const y = edge ? r() * H : (r() < 0.5 ? 40 + r() * 140 : H - 40 - r() * 140)
      sphere(ctx, x, y, big, th.orbs[k % 3])
    }
  }
}

function sticker(e: E, name: string, cx: number, cy: number, size: number, rot = 0) {
  const img = e.st[name] || e.st.sparkles
  if (!img) return
  const { ctx } = e
  ctx.save()
  ctx.translate(cx, cy); ctx.rotate((rot * Math.PI) / 180)
  ctx.shadowColor = e.th.dark ? 'rgba(0,0,0,.45)' : 'rgba(60,20,90,.22)'; ctx.shadowBlur = size * 0.22; ctx.shadowOffsetY = size * 0.12
  ctx.drawImage(img, -size / 2, -size / 2, size, size)
  ctx.restore()
}

/** Shisha kartochka: orqa fonni xiralashtiradi (brauzer qo'llasa), ustiga oq parda va chegara */
function glass(e: E, x: number, y: number, w: number, h: number, r = 30) {
  const { ctx, th } = e
  ctx.save()
  rrect(ctx, x, y, w, h, r); ctx.clip()
  if (th.dark && 'filter' in ctx) {
    try { ctx.filter = 'blur(22px)'; ctx.drawImage(ctx.canvas, x, y, w, h, x, y, w, h); ctx.filter = 'none' } catch { ctx.filter = 'none' }
  }
  ctx.fillStyle = th.card; ctx.fillRect(x, y, w, h)
  ctx.restore()
  ctx.save()
  if (!th.dark) { ctx.shadowColor = 'rgba(40,20,80,.10)'; ctx.shadowBlur = 40; ctx.shadowOffsetY = 14 }
  rrect(ctx, x, y, w, h, r); ctx.strokeStyle = th.stroke; ctx.lineWidth = 2; ctx.stroke()
  ctx.restore()
}

function gradient(ctx: Ctx, th: Theme, x0: number, x1: number) {
  const g = ctx.createLinearGradient(x0, 0, Math.max(x0 + 1, x1), 0)
  g.addColorStop(0, th.grad[0]); g.addColorStop(0.5, th.grad[1]); g.addColorStop(1, th.grad[2])
  return g
}

type RichOpt = { size: number; min: number; lines: number; width?: number; weight?: number; align?: 'left' | 'center'; upper?: boolean; color?: string; lh?: number; x?: number; allGrad?: boolean; glow?: boolean }
/** Sarlavha: urg'u so'zlar gradient rangda (porlash bilan). Balandlikni qaytaradi. */
function rich(e: E, text: string, y: number, d: boolean, o: RichOpt) {
  if (!text) return 0
  const { ctx, th } = e
  const width = o.width ?? CW, x = o.x ?? PAD, weight = o.weight ?? 900
  const t = fit(ctx, o.upper ? text.toUpperCase() : text, FAM, weight, o.size, o.min, o.lines, width, o.lh ?? 1.04)
  if (d) {
    ctx.font = `${weight} ${t.f.size}px "${FAM}", system-ui, sans-serif`
    ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left'
    ;(ctx as unknown as { letterSpacing: string }).letterSpacing = `${-t.f.size * 0.02}px`
    const space = ctx.measureText(' ').width
    t.ls.forEach((words, k) => {
      const base = y + t.f.size * (k + 0.82) + t.f.size * (t.f.lh - 1) * k
      const total = ctx.measureText(words.join(' ')).width
      let cx = o.align === 'center' ? x + (width - total) / 2 : x
      for (const w of words) {
        const ww = ctx.measureText(w).width
        const on = o.allGrad || e.hl.has(norm(w))
        ctx.save()
        if (on) {
          ctx.fillStyle = gradient(ctx, th, cx, cx + ww)
          if (o.glow !== false) { ctx.shadowColor = th.dark ? th.grad[1] : 'rgba(0,0,0,0)'; ctx.shadowBlur = t.f.size * 0.3 }
        } else ctx.fillStyle = o.color || th.text
        ctx.fillText(w, cx, base)
        ctx.restore()
        cx += ww + space
      }
    })
    ;(ctx as unknown as { letterSpacing: string }).letterSpacing = '0px'
  }
  return t.h
}

function para(e: E, text: string, y: number, d: boolean, size: number, lines: number, o: { align?: 'left' | 'center'; color?: string; width?: number; x?: number; weight?: number } = {}) {
  if (!text) return 0
  const { ctx } = e
  const width = o.width ?? CW, x = o.x ?? PAD
  const t = fit(ctx, text, FAM, o.weight ?? 600, size, Math.round(size * 0.7), lines, width, 1.36)
  if (d) {
    ctx.font = `${t.f.weight} ${t.f.size}px "${FAM}", system-ui, sans-serif`
    ctx.fillStyle = o.color || e.th.body; ctx.textBaseline = 'alphabetic'
    t.ls.forEach((ws, k) => {
      const line = ws.join(' ')
      ctx.textAlign = o.align === 'center' ? 'center' : 'left'
      ctx.fillText(line, o.align === 'center' ? x + width / 2 : x, y + t.f.size * (k + 0.82) + t.f.size * 0.36 * k)
    })
    ctx.textAlign = 'left'
  }
  return t.h
}

function pill(e: E, text: string, x: number, y: number, o: { size?: number; grad?: boolean; center?: boolean; bg?: string; fg?: string } = {}) {
  const { ctx, th } = e
  const size = o.size ?? 26
  ctx.font = `800 ${size}px "${FAM}", system-ui, sans-serif`
  const w = ctx.measureText(text).width + size * 1.6, h = size * 2
  const x0 = o.center ? x - w / 2 : x
  ctx.save()
  ctx.fillStyle = o.grad ? gradient(ctx, th, x0, x0 + w) : o.bg || th.accent
  if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = o.grad ? 30 : 0 }
  rrect(ctx, x0, y, w, h, h / 2); ctx.fill()
  ctx.restore()
  ctx.fillStyle = o.fg || th.onAccent; ctx.textBaseline = 'middle'; ctx.textAlign = 'center'
  ctx.fillText(text, x0 + w / 2, y + h / 2 + 1)
  ctx.textAlign = 'left'
  return { w, h }
}

function ring(e: E, cx: number, cy: number, r: number, frac: number, label: string) {
  const { ctx, th } = e
  ctx.save()
  ctx.lineWidth = r * 0.22; ctx.lineCap = 'round'
  ctx.strokeStyle = th.dark ? 'rgba(255,255,255,.14)' : 'rgba(0,0,0,.07)'
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke()
  ctx.strokeStyle = gradient(ctx, th, cx - r, cx + r)
  ctx.beginPath(); ctx.arc(cx, cy, r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.max(0.05, Math.min(1, frac))); ctx.stroke()
  ctx.restore()
  if (label) {
    const t = fit(ctx, label, FAM, 900, r * 0.62, r * 0.3, 1, r * 1.5, 1)
    ctx.font = `900 ${t.f.size}px "${FAM}", system-ui, sans-serif`
    ctx.fillStyle = th.text; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
    ctx.fillText(label, cx, cy + 2); ctx.textAlign = 'left'
  }
}

/** Yuqorida logo yoki @akkaunt, o'ngda "02 / 07"; pastda nuqtalar va "suring" o'qi */
function chrome(e: E) {
  const { ctx, th, i, total } = e
  if (e.logo) {
    const k = Math.min(260 / e.logo.width, 70 / e.logo.height)
    ctx.drawImage(e.logo, PAD - 8, 92 - (e.logo.height * k) / 2, e.logo.width * k, e.logo.height * k)
  } else if (e.handle) {
    ctx.font = `700 26px "${FAM}", system-ui, sans-serif`
    const tw = ctx.measureText(`@${e.handle}`).width
    ctx.save()
    ctx.fillStyle = th.dark ? 'rgba(255,255,255,.92)' : '#ffffff'
    if (!th.dark) { ctx.shadowColor = 'rgba(0,0,0,.08)'; ctx.shadowBlur = 20 }
    rrect(ctx, PAD - 8, 64, tw + 76, 56, 28); ctx.fill()
    ctx.restore()
    ctx.fillStyle = gradient(ctx, th, PAD, PAD + 30)
    ctx.beginPath(); ctx.arc(PAD + 22, 92, 13, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#0b0b10'; ctx.textBaseline = 'middle'
    ctx.fillText(`@${e.handle}`, PAD + 46, 93)
  }
  if (total < 2) return
  ctx.font = `800 26px "${FAM}", system-ui, sans-serif`
  ctx.fillStyle = th.muted; ctx.textAlign = 'right'; ctx.textBaseline = 'middle'
  ctx.fillText(`${String(i + 1).padStart(2, '0')} / ${String(total).padStart(2, '0')}`, W - PAD, 93)
  ctx.textAlign = 'left'
  const y = H - 84
  for (let k = 0; k < Math.min(total, 12); k++) {
    ctx.fillStyle = k === i ? gradient(ctx, th, PAD + k * 26, PAD + k * 26 + 40) : th.dark ? 'rgba(255,255,255,.3)' : 'rgba(0,0,0,.15)'
    rrect(ctx, PAD + k * 26 + (k > i ? 22 : 0), y - 6, k === i ? 40 : 12, 12, 6); ctx.fill()
  }
  if (i < total - 1) {
    const cx = W - PAD - 34
    ctx.save()
    ctx.fillStyle = gradient(ctx, th, cx - 34, cx + 34)
    if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = 24 }
    ctx.beginPath(); ctx.arc(cx, y, 34, 0, Math.PI * 2); ctx.fill()
    ctx.restore()
    ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 6; ctx.lineCap = 'round'; ctx.lineJoin = 'round'
    ctx.beginPath(); ctx.moveTo(cx - 12, y); ctx.lineTo(cx + 12, y); ctx.moveTo(cx + 2, y - 10); ctx.lineTo(cx + 13, y); ctx.lineTo(cx + 2, y + 10); ctx.stroke()
  }
}

/** Odam / mahsulot rasmi: fonsiz bo'lsa — pastga yopishgan holda, porlash bilan; oddiy bo'lsa — arka ramkada */
function person(e: E, cx: number, bottom: number, h: number, maxW: number) {
  const { ctx, th, img } = e
  if (!img) return
  if (isCutout(img)) {
    const k = Math.min(h / img.height, maxW / img.width)
    const w = img.width * k, ih = img.height * k
    orb(ctx, cx, bottom - ih * 0.55, ih * 0.6, th.orbs[0], th.dark ? 0.6 : 0.35)
    // rasm tepasi kesilgan bo'lishi mumkin (yelka/soch) — tepasini yumshoq yo'qotamiz
    const off = document.createElement('canvas')
    off.width = Math.ceil(w); off.height = Math.ceil(ih)
    const o = off.getContext('2d')!
    o.drawImage(img, 0, 0, w, ih)
    o.globalCompositeOperation = 'destination-in'
    const fg = o.createLinearGradient(0, 0, 0, ih * 0.16)
    fg.addColorStop(0, 'rgba(0,0,0,0)'); fg.addColorStop(1, 'rgba(0,0,0,1)')
    o.fillStyle = fg; o.fillRect(0, 0, w, ih)
    ctx.save()
    ctx.shadowColor = th.dark ? th.grad[1] : 'rgba(0,0,0,.2)'; ctx.shadowBlur = 40
    ctx.drawImage(off, cx - w / 2, bottom - ih)
    ctx.restore()
    return
  }
  const w = Math.min(maxW, h * 0.78), x = cx - w / 2, y = bottom - h
  ctx.save()
  ctx.shadowColor = th.dark ? th.grad[1] : 'rgba(0,0,0,.18)'; ctx.shadowBlur = 50
  rrect(ctx, x, y, w, h + 60, w / 2); ctx.fillStyle = th.card; ctx.fill()
  ctx.restore()
  ctx.save(); rrect(ctx, x + 10, y + 10, w - 20, h + 40, (w - 20) / 2); ctx.clip(); coverImg(ctx, img, x + 10, y + 10, w - 20, h + 40, 0.2); ctx.restore()
}

// ---------------------------------------------------------------- muqovalar (har dizayn o'zicha)

const TOPY = 190

function coverFace(e: E) {
  const { s } = e
  if (!e.img) return coverStickers(e)
  let y = TOPY
  if (s.kicker) { pill(e, s.kicker, PAD, y, { size: 24, grad: true }); y += 76 }
  y += rich(e, s.title, y, true, { size: 150, min: 76, lines: 3, upper: true })
  const titleEnd = y
  person(e, W * 0.66, H, Math.min(H * 0.62, H - y + 40), W * 0.8)
  const cardY = H - 420
  if (s.body) {
    glass(e, PAD - 20, cardY, 520, 150)
    sticker(e, s.sticker || 'fire', PAD + 44, cardY + 75, 84)
    para(e, s.body, cardY + 36, true, 30, 3, { x: PAD + 100, width: 390, color: e.th.text, weight: 700 })
  }
  if (s.items?.[0]) {
    glass(e, PAD - 20, cardY + 175, 380, 96, 48)
    sticker(e, 'chart', PAD + 34, cardY + 223, 62)
    para(e, s.items[0], cardY + 205, true, 28, 1, { x: PAD + 80, width: 270, color: e.th.text, weight: 800 })
  }
  sticker(e, 'chat', W - 130, titleEnd + 110, 110, 10)
}

function coverStory(e: E) {
  const { s } = e
  sticker(e, s.sticker || 'eyes', W / 2, 400, 230, -6)
  let y = 560
  if (s.kicker) { pill(e, s.kicker, W / 2, y, { size: 24, center: true, grad: true }); y += 80 }
  y += rich(e, s.title, y, true, { size: 120, min: 64, lines: 4, align: 'center', upper: true })
  para(e, s.body, y + 36, true, 38, 3, { align: 'center' })
}

function coverSales(e: E) {
  const { s, th } = e
  let y = TOPY + 10
  y += rich(e, s.title, y, true, { size: 132, min: 70, lines: 4, upper: true }) + 56
  const [bad, good] = s.items || []
  if (bad) {
    glass(e, PAD, y, CW, 150); sticker(e, 'cross', PAD + 80, y + 75, 92, -8)
    para(e, bad, y + 50, true, 36, 2, { x: PAD + 150, width: CW - 180, color: th.muted, weight: 700 })
    y += 172
  }
  if (good) {
    const { ctx } = e
    ctx.save(); ctx.fillStyle = gradient(ctx, th, PAD, PAD + CW)
    if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = 40 }
    rrect(ctx, PAD, y, CW, 150, 30); ctx.fill(); ctx.restore()
    sticker(e, 'check', PAD + 80, y + 75, 92, 8)
    para(e, good, y + 50, true, 36, 2, { x: PAD + 150, width: CW - 180, color: '#ffffff', weight: 800 })
    y += 190
  }
  if (s.big) pill(e, s.big, PAD, Math.min(y + 10, H - 250), { size: 40, bg: th.dark ? '#ffffff' : '#0b0b10', fg: th.dark ? '#0b0b10' : '#ffffff' })
  sticker(e, s.sticker || 'money', W - 170, H - 300, 170, 12)
}

function coverEdu(e: E) {
  const { s, th } = e
  let y = TOPY
  y += rich(e, s.title, y, true, { size: 124, min: 66, lines: 4, upper: true }) + 30
  if (s.body) y += para(e, s.body, y, true, 34, 2) + 30
  const cardY = Math.max(y + 10, 760)
  glass(e, PAD, cardY, 440, 340)
  para(e, s.items?.[0] || '', cardY + 34, true, 26, 1, { x: PAD + 34, width: 380, color: th.muted, weight: 700 })
  ring(e, PAD + 220, cardY + 200, 92, 0.72, s.big || '')
  if (s.kicker || s.items?.[1]) {
    glass(e, PAD + 280, cardY + 230, 360, 250)
    para(e, s.items?.[1] || '', cardY + 262, true, 24, 1, { x: PAD + 310, width: 300, color: th.muted, weight: 700 })
    ring(e, PAD + 460, cardY + 385, 66, 0.55, s.kicker || '')
  }
  if (e.img) person(e, W - 200, H, 640, 520)
  else sticker(e, s.sticker || 'chart', W - 220, cardY + 220, 230, -10)
}

function coverBold(e: E) {
  const { s } = e
  const big = s.big || s.highlight || ''
  const run = (y: number, d: boolean) => {
    y += rich(e, s.title, y, d, { size: 76, min: 44, lines: 2, upper: true }) + 24
    y += rich(e, big, y, d, { size: 340, min: 120, lines: 2, upper: true, allGrad: true, lh: 0.95 }) + 44
    return y + para(e, s.body, y, d, 44, 3)
  }
  run(Math.max(260, (H - run(0, false)) / 2), true)
  sticker(e, s.sticker || 'bolt', W - 190, 230, 170, 14)
  sticker(e, 'star', 150, H - 260, 90, -12)
}

function coverGlass(e: E) {
  const { s, th } = e
  const rows = (s.items || []).slice(0, 2)
  const head = (y: number, d: boolean) => {
    y += rich(e, s.title, y, d, { size: 128, min: 64, lines: 4, align: 'center', upper: true }) + 30
    return y + para(e, s.body, y, d, 40, 2, { align: 'center' }) + 80
  }
  const total = head(0, false) + rows.length * 215
  let y = head(Math.max(TOPY, (H - total) / 2), true)
  rows.forEach((it, k) => {
    const x = k ? PAD + 120 : PAD, w = CW - 120, yy = y + k * 215
    glass(e, x, yy, w, 175, 38)
    sticker(e, k ? 'fire' : (s.sticker || 'chat'), x + 84, yy + 88, 96, k ? 8 : -6)
    para(e, it, yy + 56, true, 38, 2, { x: x + 156, width: w - 186, color: th.text, weight: 800 })
  })
}

function coverSpheres(e: E) {
  const { s, th } = e
  let y = 420
  y += rich(e, s.title, y, true, { size: 120, min: 64, lines: 4, align: 'center', upper: true }) + 36
  para(e, s.body, y, true, 40, 3, { align: 'center', color: th.accent, weight: 700 })
  sticker(e, s.sticker || 'sparkles', W / 2, 290, 150)
}

function coverStickers(e: E) {
  const { s } = e
  const spots: [number, number, number, number][] = [[170, 270, 150, -14], [W - 170, 300, 170, 12], [150, H - 300, 160, 10], [W - 160, H - 330, 150, -10], [W / 2, H - 210, 110, 0]]
  const names = [s.sticker || 'rocket', 'heart', 'fire', 'star', 'gem']
  spots.forEach(([x, y, z, r], k) => sticker(e, names[k], x, y, z, r))
  let y = 470
  y += rich(e, s.title, y, true, { size: 118, min: 62, lines: 4, align: 'center', upper: true }) + 34
  para(e, s.body, y, true, 38, 3, { align: 'center' })
}

function coverCompare(e: E) {
  const { s, th, ctx } = e
  let y = TOPY + 10
  y += rich(e, s.title, y, true, { size: 112, min: 60, lines: 3, align: 'center', upper: true }) + 60
  const [a, b] = s.items || []
  const w = (CW - 30) / 2, h = Math.max(420, H - y - 190)
  glass(e, PAD, y, w, h, 36)
  ctx.save(); ctx.fillStyle = gradient(ctx, th, PAD + w + 30, PAD + CW)
  if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = 40 }
  rrect(ctx, PAD + w + 30, y, w, h, 36); ctx.fill(); ctx.restore()
  sticker(e, 'cross', PAD + w / 2, y + 120, 130, -8)
  sticker(e, 'check', PAD + w + 30 + w / 2, y + 120, 130, 8)
  para(e, a || '', y + 250, true, 46, 6, { x: PAD + 24, width: w - 48, align: 'center', color: th.muted, weight: 800 })
  para(e, b || '', y + 250, true, 46, 6, { x: PAD + w + 54, width: w - 48, align: 'center', color: '#ffffff', weight: 800 })
}

function coverPromo(e: E) {
  const { s } = e
  let y = 250
  y += rich(e, s.title, y, true, { size: 76, min: 44, lines: 2, align: 'center', upper: true }) + 10
  y += rich(e, s.big || '', y, true, { size: 340, min: 140, lines: 1, align: 'center', allGrad: true, lh: 1 }) + 30
  y += para(e, s.body, y, true, 40, 3, { align: 'center' }) + 40
  if (s.kicker) pill(e, `⏰ ${s.kicker}`, W / 2, y, { size: 32, center: true, grad: true })
  sticker(e, s.sticker || 'gift', 180, H - 270, 180, -10)
  sticker(e, 'party', W - 180, H - 290, 170, 12)
}

const COVERS: Record<Design, (e: E) => void> = {
  face: coverFace, story: coverStory, sales: coverSales, edu: coverEdu, bold: coverBold, glass: coverGlass,
  spheres: coverSpheres, stickers: coverStickers, compare: coverCompare, promo: coverPromo,
}

// ---------------------------------------------------------------- ichki slaydlar (o'lchab, markazga)

type Block = (e: E, y: number, d: boolean, k: number) => number
const center = (e: E) => e.design === 'story' || e.design === 'spheres' || e.design === 'stickers'

const textB: Block = (e, y, d, k) => {
  const { s } = e, c = center(e)
  let h = 0
  const num = s.kicker || String(e.i).padStart(2, '0')
  if (d) pill(e, num, c ? W / 2 : PAD, y, { size: 24 * k, grad: true, center: c })
  h += 48 * k + 44
  h += rich(e, s.title, y + h, d, { size: 104 * k, min: 56, lines: 4, align: c ? 'center' : 'left' })
  if (s.body) h += 40 + para(e, s.body, y + h + 40, d, 44 * k, 9, { align: c ? 'center' : 'left' })
  return h
}

function rowsBlock(e: E, y: number, d: boolean, k: number, steps: boolean) {
  const { s, th, ctx } = e
  let h = rich(e, s.title, y, d, { size: 88 * k, min: 50, lines: 3 }) + 48
  const items = (s.items || []).slice(0, 6)
  items.forEach((it, j) => {
    const t = fit(ctx, it, FAM, 700, 40 * k, 28, 3, CW - 170, 1.3)
    const rh = Math.max(t.h + 56, 120 * Math.min(1, k))
    if (d) {
      const yy = y + h
      if (!steps) glass(e, PAD, yy, CW, rh, 28)
      const cx = PAD + 66, cy = yy + rh / 2
      if (steps) {
        if (j < items.length - 1) {
          ctx.save(); ctx.strokeStyle = th.dark ? 'rgba(255,255,255,.22)' : 'rgba(0,0,0,.12)'; ctx.lineWidth = 4; ctx.setLineDash([10, 10])
          ctx.beginPath(); ctx.moveTo(cx, cy + 46); ctx.lineTo(cx, cy + rh + 18 - 46); ctx.stroke(); ctx.restore()
        }
        ctx.save(); ctx.fillStyle = gradient(ctx, th, cx - 44, cx + 44)
        if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = 26 }
        ctx.beginPath(); ctx.arc(cx, cy, 44, 0, Math.PI * 2); ctx.fill(); ctx.restore()
        ctx.font = `900 40px "${FAM}", system-ui, sans-serif`; ctx.fillStyle = '#ffffff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
        ctx.fillText(String(j + 1), cx, cy + 2); ctx.textAlign = 'left'
      } else if (s.tone === 'pos' || s.tone === 'neg') {
        sticker(e, s.tone === 'pos' ? 'check' : 'cross', cx, cy, 70)
      } else {
        ctx.font = `900 44px "${FAM}", system-ui, sans-serif`; ctx.fillStyle = gradient(ctx, th, cx - 30, cx + 30)
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(String(j + 1).padStart(2, '0'), cx, cy + 2); ctx.textAlign = 'left'
      }
      ctx.font = `700 ${t.f.size}px "${FAM}", system-ui, sans-serif`; ctx.fillStyle = th.text; ctx.textBaseline = 'alphabetic'
      t.ls.forEach((ws, q) => ctx.fillText(ws.join(' '), PAD + 140, yy + (rh - t.h) / 2 + t.f.size * (q + 0.82) + t.f.size * 0.3 * q))
    }
    h += rh + 18
  })
  return h - 18
}
const listB: Block = (e, y, d, k) => rowsBlock(e, y, d, k, false)
const stepsB: Block = (e, y, d, k) => rowsBlock(e, y, d, k, true)

const statB: Block = (e, y, d, k) => {
  const { s } = e
  let h = rich(e, s.big || '', y, d, { size: 300 * k, min: 120, lines: 1, allGrad: true, lh: 1 }) + 30
  h += rich(e, s.title, y + h, d, { size: 84 * k, min: 48, lines: 3 })
  if (s.body) h += 34 + para(e, s.body, y + h + 34, d, 42 * k, 6)
  return h
}

const compareB: Block = (e, y, d, k) => {
  const { s, th, ctx } = e
  let h = rich(e, s.title, y, d, { size: 88 * k, min: 50, lines: 3 }) + 48
  ;(s.items || []).slice(0, 2).forEach((it, j) => {
    const t = fit(ctx, it, FAM, 800, 42 * k, 28, 4, CW - 190, 1.3)
    const rh = Math.max(t.h + 80, 170)
    if (d) {
      const yy = y + h
      if (j) {
        ctx.save(); ctx.fillStyle = gradient(ctx, th, PAD, PAD + CW)
        if (th.dark) { ctx.shadowColor = th.grad[1]; ctx.shadowBlur = 36 }
        rrect(ctx, PAD, yy, CW, rh, 32); ctx.fill(); ctx.restore()
      } else glass(e, PAD, yy, CW, rh, 32)
      sticker(e, j ? 'check' : 'cross', PAD + 80, yy + rh / 2, 90, j ? 8 : -8)
      ctx.font = `800 ${t.f.size}px "${FAM}", system-ui, sans-serif`; ctx.fillStyle = j ? '#ffffff' : th.muted; ctx.textBaseline = 'alphabetic'
      t.ls.forEach((ws, q) => ctx.fillText(ws.join(' '), PAD + 160, yy + (rh - t.h) / 2 + t.f.size * (q + 0.82) + t.f.size * 0.3 * q))
    }
    h += rh + 24
  })
  return h - 24
}

const quoteB: Block = (e, y, d, k) => {
  const { s, th, ctx } = e
  if (d) {
    ctx.font = `900 ${300 * k}px Georgia, serif`; ctx.fillStyle = gradient(ctx, th, PAD, PAD + 160)
    ctx.textBaseline = 'top'; ctx.fillText('“', PAD - 10, y - 50)
  }
  let h = 190 * k
  h += rich(e, s.body || s.title, y + h, d, { size: 64 * k, min: 40, lines: 8, weight: 800, lh: 1.22 })
  if (s.body && s.title) h += 40 + para(e, `— ${s.title}`, y + h + 40, d, 36, 2, { color: th.muted, weight: 700 })
  return h
}

const ctaB: Block = (e, y, d, k) => {
  const { s, th, ctx } = e
  let h = 0
  if (e.img && e.design === 'face') {
    if (d) {
      ctx.save(); ctx.beginPath(); ctx.arc(W / 2, y + 110, 110, 0, Math.PI * 2); ctx.fillStyle = gradient(ctx, th, W / 2 - 110, W / 2 + 110); ctx.fill()
      ctx.beginPath(); ctx.arc(W / 2, y + 110, 100, 0, Math.PI * 2); ctx.clip(); coverImg(ctx, e.img, W / 2 - 100, y + 10, 200, 200, 0.1); ctx.restore()
    }
    h += 260
  } else {
    if (d) sticker(e, s.sticker || 'rocket', W / 2, y + 100, 200 * Math.min(1, k))
    h += 230
  }
  h += rich(e, s.title, y + h, d, { size: 100 * k, min: 54, lines: 4, align: 'center', upper: true })
  if (s.body) h += 30 + para(e, s.body, y + h + 30, d, 40 * k, 4, { align: 'center' })
  if (s.big) {
    h += 60
    if (d) pill(e, s.big, W / 2, y + h, { size: 46 * Math.min(1, k), grad: true, center: true })
    h += 92 * Math.min(1, k)
  }
  if (e.handle) h += 30 + para(e, `@${e.handle}`, y + h + 30, d, 32, 1, { align: 'center', color: th.muted, weight: 700 })
  return h
}

const BLOCKS: Record<string, Block> = { text: textB, list: listB, steps: stepsB, stat: statB, compare: compareB, quote: quoteB, cta: ctaB }
export const P_LAYOUTS = ['cover', 'text', 'list', 'steps', 'stat', 'compare', 'quote', 'cta'] as const

export function pLayout(s: Slide, i: number, total: number) {
  if (s.layout && (s.layout === 'cover' || BLOCKS[s.layout])) return s.layout
  return i === 0 ? 'cover' : i === total - 1 ? 'cta' : (s.items?.length || 0) >= 2 ? 'list' : 'text'
}

export type PImgs = { img?: HTMLImageElement | null; logo?: HTMLImageElement | null; stickers?: Record<string, HTMLImageElement | null> }

/** Premium slaydni chizadi. style.template — shablon id. */
export function drawPremium(cv: HTMLCanvasElement, s: Slide, i: number, total: number, style: Style, handle: string, imgs: PImgs = {}) {
  const ctx = cv.getContext('2d')
  const tpl = parseTemplate(style.template)
  if (!ctx || !tpl) return
  if (cv.width !== W) { cv.width = W; cv.height = H }
  const e: E = { ctx, th: THEMES[tpl.theme], design: tpl.design, i, total, s, handle, img: imgs.img || null, logo: imgs.logo || null,
    st: imgs.stickers || {}, hl: new Set((s.highlight || '').split(/\s+/).map(norm).filter(Boolean)) }
  ctx.save()
  background(e)
  const lay = pLayout(s, i, total)
  if (lay === 'cover') COVERS[tpl.design](e)
  else {
    const block = BLOCKS[lay]
    const top = 180, avail = H - 180 - top
    let k = 1.55, h = 0
    for (; ; k = Math.round((k - 0.05) * 100) / 100) {
      h = block(e, top, false, k)
      if (h <= avail || k <= 0.6) break
    }
    if (lay !== 'cta' && s.sticker && lay !== 'stat') sticker(e, s.sticker, W - 150, 250, 130, 10)
    block(e, top + Math.max(0, (avail - h) / 2), true, k)
  }
  chrome(e)
  ctx.restore()
}

// ---------------------------------------------------------------- galereya uchun namunaviy matnlar

type Sample = Partial<Slide>
const S: Record<string, Record<Design, Sample>> = {
  tj: {
    face: { kicker: 'ChatFlow AI', title: 'Instagram худаш мефурӯшад', highlight: 'худаш', body: 'Бот шабу рӯз ба мизоҷон ҷавоб медиҳад', items: ['+38 дархост'] },
    story: { kicker: 'Қисми 1', title: 'Чӣ тавр ман 3 моҳ пулро гум кардам', highlight: 'гум', body: 'Ва як иштибоҳ, ки ҳама мекунанд' },
    sales: { title: 'Мизоҷон ҷавоб намегиранд?', highlight: 'ҷавоб', items: ['Шаб паём меояд — шумо хобед', 'Бот дар 2 сония ҷавоб медиҳад'], big: '159 сомонӣ' },
    edu: { title: 'Стратегияи карусели вирусӣ', highlight: 'вирусӣ', body: 'Дар рақамҳои воқеӣ', big: '263K', items: ['Намоишҳо', 'Фаро'], kicker: '164K' },
    bold: { title: 'Сирри фурӯши зиёд', big: 'ОДДӢ', body: '5 қоидае, ки ҳар мағоза бояд донад' },
    glass: { title: 'Ҳар паём — мизоҷи нав', highlight: 'мизоҷи', body: 'Ҳамааш автоматӣ', items: ['Нархаш чанд? → 200 сомонӣ', 'Дархости нав: +992 93…'] },
    spheres: { title: 'Карусел дар 5 дақиқа?', highlight: '5 дақиқа', body: 'Усули пинҳонии мутахассисони SMM' },
    stickers: { title: '7 идея барои Reels', highlight: 'Reels', body: 'Барои блогерони танбал' },
    compare: { title: 'Хато ва дуруст', highlight: 'дуруст', items: ['Ҷавоб баъди 5 соат', 'Ҷавоб дар 2 сония'] },
    promo: { title: 'Тахфифи Соли нав', big: '−20%', body: 'Ба ҳамаи тарифҳо', kicker: 'То 10 январ' },
  },
  ru: {
    face: { kicker: 'ChatFlow AI', title: 'Instagram продаёт сам', highlight: 'сам', body: 'Бот отвечает клиентам днём и ночью', items: ['+38 заявок'] },
    story: { kicker: 'Часть 1', title: 'Как я 3 месяца терял деньги', highlight: 'терял', body: 'И одна ошибка, которую делают все' },
    sales: { title: 'Клиенты не получают ответ?', highlight: 'ответ', items: ['Пишут ночью — вы спите', 'Бот отвечает за 2 секунды'], big: '159 сомони' },
    edu: { title: 'Стратегия вирусной карусели', highlight: 'вирусной', body: 'На реальных цифрах', big: '263K', items: ['Показы', 'Охват'], kicker: '164K' },
    bold: { title: 'Секрет больших продаж', big: 'ПРОСТО', body: '5 правил, которые должен знать каждый магазин' },
    glass: { title: 'Каждое сообщение — новый клиент', highlight: 'клиент', body: 'Всё автоматически', items: ['Сколько стоит? → 200 сомони', 'Новая заявка: +992 93…'] },
    spheres: { title: 'Карусель за 5 минут?', highlight: '5 минут', body: 'Секретный метод топовых SMM-щиков' },
    stickers: { title: '7 идей для Reels', highlight: 'Reels', body: 'Для ленивых блогеров' },
    compare: { title: 'Ошибка и правильно', highlight: 'правильно', items: ['Ответ через 5 часов', 'Ответ за 2 секунды'] },
    promo: { title: 'Новогодняя скидка', big: '−20%', body: 'На все тарифы', kicker: 'До 10 января' },
  },
  uz: {
    face: { kicker: 'ChatFlow AI', title: "Instagram o'zi sotadi", highlight: "o'zi", body: 'Bot mijozlarga kechayu kunduz javob beradi', items: ['+38 ariza'] },
    story: { kicker: '1-qism', title: "Qanday qilib 3 oy pul yo'qotdim", highlight: "yo'qotdim", body: 'Va hamma qiladigan bitta xato' },
    sales: { title: 'Mijozlar javob olmayaptimi?', highlight: 'javob', items: ['Kechasi yozishadi — siz uxlaysiz', 'Bot 2 soniyada javob beradi'], big: '159 somoni' },
    edu: { title: 'Viral karusel strategiyasi', highlight: 'Viral', body: 'Haqiqiy raqamlarda', big: '263K', items: ["Ko'rishlar", 'Qamrov'], kicker: '164K' },
    bold: { title: "Ko'p sotuv siri", big: 'ODDIY', body: "Har bir do'kon bilishi kerak bo'lgan 5 qoida" },
    glass: { title: 'Har xabar — yangi mijoz', highlight: 'mijoz', body: 'Hammasi avtomatik', items: ['Narxi qancha? → 200 somoni', 'Yangi ariza: +992 93…'] },
    spheres: { title: '5 daqiqada karusel?', highlight: '5 daqiqada', body: 'Top SMM mutaxassislarining sirli usuli' },
    stickers: { title: "Reels uchun 7 g'oya", highlight: 'Reels', body: 'Dangasa blogerlar uchun' },
    compare: { title: "Xato va to'g'ri", highlight: "to'g'ri", items: ['5 soatdan keyin javob', '2 soniyada javob'] },
    promo: { title: 'Yangi yil chegirmasi', big: '−20%', body: 'Barcha tariflarga', kicker: '10-yanvargacha' },
  },
  en: {
    face: { kicker: 'ChatFlow AI', title: 'Your Instagram sells by itself', highlight: 'itself', body: 'The bot replies to customers day and night', items: ['+38 leads'] },
    story: { kicker: 'Part 1', title: 'How I lost money for 3 months', highlight: 'lost', body: 'And one mistake everyone makes' },
    sales: { title: 'Customers never get a reply?', highlight: 'reply', items: ['They write at night — you sleep', 'The bot replies in 2 seconds'], big: '159 TJS' },
    edu: { title: 'Viral carousel strategy', highlight: 'Viral', body: 'On real numbers', big: '263K', items: ['Impressions', 'Reach'], kicker: '164K' },
    bold: { title: 'The secret of big sales', big: 'SIMPLE', body: '5 rules every shop should know' },
    glass: { title: 'Every message is a new customer', highlight: 'customer', body: 'All automatic', items: ['How much? → 200 TJS', 'New lead: +992 93…'] },
    spheres: { title: 'A carousel in 5 minutes?', highlight: '5 minutes', body: 'A secret method top SMM experts use' },
    stickers: { title: '7 Reels ideas', highlight: 'Reels', body: 'For lazy bloggers' },
    compare: { title: 'Wrong vs right', highlight: 'right', items: ['Reply after 5 hours', 'Reply in 2 seconds'] },
    promo: { title: 'New Year sale', big: '−20%', body: 'On all plans', kicker: 'Until 10 January' },
  },
}
export function sampleCover(design: Design, lang: string): Slide {
  const x = (S[lang] || S.tj)[design]
  return { layout: 'cover', title: '', body: '', ...x }
}
export const SAMPLE_PHOTO = '/tpl/person.webp'

const thumbs = new Map<string, Promise<string>>()
let shared: HTMLCanvasElement | null = null
let queue: Promise<unknown> = Promise.resolve()
/** Galereya rasmchasi (JPEG data URL), navbat bilan bitta canvas'da chiziladi va keshlanadi */
export function templateThumb(id: string, lang: string): Promise<string> {
  const key = `${id}:${lang}`
  if (!thumbs.has(key)) {
    const job = queue.then(async () => {
      const tpl = parseTemplate(id)!
      const s = sampleCover(tpl.design, lang)
      const [st, img] = await Promise.all([loadStickers(stickerNames(tpl.design, [s])), PHOTO_DESIGNS.includes(tpl.design) || tpl.design === 'edu' ? loadImage(SAMPLE_PHOTO) : Promise.resolve(null),
        loadPremiumFonts([s.title, s.body, s.big, s.kicker, ...(s.items || [])].join(' '))])
      shared = shared || document.createElement('canvas')
      drawPremium(shared, s, 0, 1, { palette: 'brand', font: 'modern', decor: 'none', template: id }, '', { stickers: st, img: tpl.design === 'edu' ? null : img })
      const small = document.createElement('canvas')
      small.width = 324; small.height = 405
      small.getContext('2d')!.drawImage(shared, 0, 0, 324, 405)
      return small.toDataURL('image/jpeg', 0.85)
    })
    queue = job.catch(() => '')
    thumbs.set(key, job)
  }
  return thumbs.get(key)!
}
