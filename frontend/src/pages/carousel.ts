/** Karusel / post slaydlarini canvas'da chizish. AI dizaynni tanlaydi (layout, palitra, shrift, bezak, ikonlar) — chizish shu yerda. */

import { ICONS } from './icons'

export type Badge = { icon: string; text: string }
export type Slide = {
  layout?: string; title: string; body: string; items?: string[]; big?: string; highlight?: string; emoji?: string; tone?: string
  image?: string      // shu slayd rasmi (bo'lmasa — umumiy rasm)
  icon?: string       // slayd / blok ikonkasi
  kicker?: string     // poster: ro'yxat sarlavhasi ("Kurs dasturi")
  note?: string       // poster: qo'shimcha qator (jadval, manzil…)
  note_icon?: string
  badges?: Badge[]    // ikon + qisqa yozuv (afzalliklar)
  sticker?: string    // premium shablon: 3D stiker nomi
}
export type Style = { palette: string; font: string; decor: string; bg?: string; bg_image?: string; photo?: string; logo?: string; template?: string }

type Pal = { bg: [string, string]; text: string; body: string; accent: string; onAccent: string; muted: string; card: string; mark?: string }
export const PALETTES: Record<string, Pal> = {
  brand: { bg: ['#f8333b', '#b3121a'], text: '#ffffff', body: 'rgba(255,255,255,.9)', accent: '#ffe14d', onAccent: '#1b1b22', muted: 'rgba(255,255,255,.65)', card: 'rgba(255,255,255,.14)' },
  midnight: { bg: ['#14142b', '#2a1540'], text: '#ffffff', body: 'rgba(255,255,255,.82)', accent: '#ff5c93', onAccent: '#ffffff', muted: 'rgba(255,255,255,.5)', card: 'rgba(255,255,255,.08)' },
  royal: { bg: ['#f6f8fd', '#e2e9f8'], text: '#0c1a3a', body: '#33405e', accent: '#0f4fd1', onAccent: '#ffffff', muted: '#7d89a6', card: 'rgba(15,79,209,.08)' },
  forest: { bg: ['#f5f8f5', '#e0ebe1'], text: '#0f1f14', body: '#334a3a', accent: '#1f6b3a', onAccent: '#ffffff', muted: '#7d9585', card: 'rgba(31,107,58,.08)' },
  teal: { bg: ['#f3f9fa', '#dcedef'], text: '#0b2428', body: '#2f4d52', accent: '#0e7c86', onAccent: '#ffffff', muted: '#7a979b', card: 'rgba(14,124,134,.08)' },
  lavender: { bg: ['#f7f3ff', '#e4d9ff'], text: '#24164f', body: '#4b3d7a', accent: '#5b2fc9', onAccent: '#ffffff', muted: '#8d82b0', card: 'rgba(91,47,201,.09)' },
  cream: { bg: ['#fff8ef', '#ffeede'], text: '#1f1a17', body: '#4a423c', accent: '#e5161f', onAccent: '#ffffff', muted: '#9a8f86', card: 'rgba(31,26,23,.06)' },
  mint: { bg: ['#ecfcf5', '#cdf3e3'], text: '#0f3d2e', body: '#2d5a4a', accent: '#0f9d6c', onAccent: '#ffffff', muted: '#6b9486', card: 'rgba(15,61,46,.07)' },
  ocean: { bg: ['#0b3a75', '#0a2350'], text: '#ffffff', body: 'rgba(255,255,255,.86)', accent: '#ffd23f', onAccent: '#0a2350', muted: 'rgba(255,255,255,.55)', card: 'rgba(255,255,255,.1)' },
  sunset: { bg: ['#ff8a3d', '#ff3d7f'], text: '#ffffff', body: 'rgba(255,255,255,.93)', accent: '#2b0f3a', onAccent: '#ffffff', muted: 'rgba(255,255,255,.72)', card: 'rgba(255,255,255,.2)' },
  mono: { bg: ['#ffffff', '#f0f0f0'], text: '#0b0b0b', body: '#3a3a3a', accent: '#0b0b0b', onAccent: '#ffffff', muted: '#8a8a8a', card: 'rgba(0,0,0,.05)', mark: '#ffe14d' },
}
export const FONTS: Record<string, { label: string; head: string; headW: number; body: string; bodyW: number }> = {
  modern: { label: 'Montserrat', head: 'Montserrat', headW: 800, body: 'Montserrat', bodyW: 500 },
  bold: { label: 'Unbounded', head: 'Unbounded', headW: 700, body: 'Manrope', bodyW: 500 },
  elegant: { label: 'Playfair', head: 'Playfair Display', headW: 700, body: 'Inter', bodyW: 400 },
  playful: { label: 'Rubik', head: 'Rubik', headW: 800, body: 'Rubik', bodyW: 500 },
}
export const DECORS = ['blobs', 'halftone', 'grid', 'lines', 'none'] as const
export const BGS = ['gradient', 'solid', 'glow', 'split', 'mesh'] as const
export const LAYOUTS = ['poster', 'hero', 'cover', 'text', 'list', 'steps', 'features', 'number', 'quote', 'compare', 'photo', 'cta'] as const
/** Foydalanuvchiga ko'rsatiladigan qisqa tanlov (qolganlari — eski qoralamalar uchun) */
export const EDIT_LAYOUTS = ['hero', 'photo', 'features', 'list', 'text', 'cta'] as const
export const EDIT_PALETTES = ['royal', 'forest', 'teal', 'lavender', 'brand', 'midnight']
export const EDIT_FONTS = ['modern', 'bold', 'elegant']
/** Rasm ishlatadigan turlar */
export const PHOTO_LAYOUTS = ['poster', 'hero', 'photo']
export const DEFAULT_STYLE: Style = { palette: 'brand', font: 'modern', decor: 'blobs', bg: 'gradient' }
export const ICON_NAMES = Object.keys(ICONS)

export const W = 1080, H = 1350
const PAD = 96, CW = W - PAD * 2, TOP = 190, BOTTOM = H - 190
const FALLBACK = "'Segoe UI', system-ui, -apple-system, Roboto, sans-serif"

// ---------------------------------------------------------------- shriftlar

let fontsCss: Promise<void> | null = null
/** Google Fonts CSS'ni bir marta ulaydi; @font-face'lar paydo bo'lgach hal bo'ladi (aks holda fonts.load bo'sh qaytadi). */
export function ensureFontsCss(): Promise<void> {
  if (typeof document === 'undefined') return Promise.resolve()
  if (!fontsCss) {
    fontsCss = new Promise(res => {
      const l = document.createElement('link')
      l.rel = 'stylesheet'
      l.href = 'https://fonts.googleapis.com/css2?family=Montserrat:wght@500;600;700;800;900&family=Unbounded:wght@700&family=Manrope:wght@500;600;700;800&family=Playfair+Display:wght@700&family=Inter:wght@400;600;700;800&family=Rubik:wght@500;600;700;800&display=swap'
      l.onload = () => res()
      l.onerror = () => res()
      setTimeout(res, 5000)
      document.head.appendChild(l)
    })
  }
  return fontsCss
}

/** Kerakli shrift va harf to'plamini (kirill, lotin) yuklaydi; yuklanmasa ham chizish davom etadi. */
export async function loadFonts(style: Style, sample: string) {
  await ensureFontsCss()
  const f = FONTS[style.font] || FONTS.modern
  const text = sample.slice(0, 400) || 'Aa'
  await Promise.all([
    document.fonts.load(`${f.headW} 60px "${f.head}"`, text),
    document.fonts.load(`${f.bodyW} 40px "${f.body}"`, text),
    document.fonts.load(`600 30px "${f.body}"`, text),
    document.fonts.load(`700 30px "${f.body}"`, text),
    document.fonts.load(`800 30px "${f.body}"`, text),
  ]).catch(() => {})
}

// ---------------------------------------------------------------- rasm

const images = new Map<string, Promise<HTMLImageElement | null>>()
export function loadImage(url: string): Promise<HTMLImageElement | null> {
  if (!url) return Promise.resolve(null)
  if (!images.has(url)) {
    images.set(url, new Promise(res => {
      const img = new Image()
      img.crossOrigin = 'anonymous'  // boshqa domendagi rasm canvas'ni "bulg'amasin" (PNG yuklab olish ishlashi uchun)
      img.onload = () => res(img)
      img.onerror = () => res(null)
      img.src = url
    }))
  }
  return images.get(url)!
}

type Ctx = CanvasRenderingContext2D

const cutCache = new WeakMap<HTMLImageElement, boolean>()
/** Fonsiz (shaffof) PNG — odam/mahsulot "kesib olingan": shaklga solmasdan to'g'ridan-to'g'ri qo'yamiz. */
export function isCutout(img: HTMLImageElement): boolean {
  const known = cutCache.get(img)
  if (known !== undefined) return known
  let res = false
  try {
    const n = 40, c = document.createElement('canvas')
    c.width = n; c.height = n
    const x = c.getContext('2d')!
    x.drawImage(img, 0, 0, n, n)
    const d = x.getImageData(0, 0, n, n).data
    let t = 0, all = 0
    for (let i = 0; i < n; i++) {
      for (const [px, py] of [[i, 0], [0, i], [n - 1, i]]) { all++; if (d[(py * n + px) * 4 + 3] < 200) t++ }
    }
    res = t / all > 0.35
  } catch { res = false }
  cutCache.set(img, res)
  return res
}

/** Rasmni (x, y, w, h) maydonga "cover" qilib chizadi */
export function coverImg(ctx: Ctx, img: HTMLImageElement, x: number, y: number, w: number, h: number, focusY = 0.3) {
  const r = Math.max(w / img.width, h / img.height)
  const sw = w / r, sh = h / r
  ctx.drawImage(img, (img.width - sw) / 2, (img.height - sh) * focusY, sw, sh, x, y, w, h)
}

// ---------------------------------------------------------------- ikonlar (lucide, 24×24 chiziqli)

export function drawIcon(ctx: Ctx, name: string, cx: number, cy: number, size: number, color: string, lw = 2) {
  const node = ICONS[name] || ICONS.sparkles
  ctx.save()
  ctx.translate(cx - size / 2, cy - size / 2)
  ctx.scale(size / 24, size / 24)
  ctx.strokeStyle = color
  ctx.lineWidth = lw
  ctx.lineCap = 'round'; ctx.lineJoin = 'round'
  for (const [tag, a] of node) {
    const p = new Path2D()
    const n = (k: string) => Number(a[k] || 0)
    if (tag === 'path') p.addPath(new Path2D(a.d))
    else if (tag === 'circle') p.arc(n('cx'), n('cy'), n('r'), 0, Math.PI * 2)
    else if (tag === 'ellipse') p.ellipse(n('cx'), n('cy'), n('rx'), n('ry'), 0, 0, Math.PI * 2)
    else if (tag === 'line') { p.moveTo(n('x1'), n('y1')); p.lineTo(n('x2'), n('y2')) }
    else if (tag === 'rect') {
      const rr = (p as unknown as { roundRect?: (x: number, y: number, w: number, h: number, r: number) => void }).roundRect
      if (rr) rr.call(p, n('x'), n('y'), n('width'), n('height'), n('rx'))
      else p.rect(n('x'), n('y'), n('width'), n('height'))
    } else if (tag === 'polyline' || tag === 'polygon') {
      const pts = (a.points || '').trim().split(/[\s,]+/).map(Number)
      for (let i = 0; i + 1 < pts.length; i += 2) { if (i) p.lineTo(pts[i], pts[i + 1]); else p.moveTo(pts[i], pts[i + 1]) }
      if (tag === 'polygon') p.closePath()
    }
    ctx.stroke(p)
  }
  ctx.restore()
}

/** Doira ichida ikonka */
function iconDisc(ctx: Ctx, name: string, cx: number, cy: number, r: number, bg: string, fg: string, shadow = false) {
  ctx.save()
  if (shadow) { ctx.shadowColor = 'rgba(16,24,40,.16)'; ctx.shadowBlur = r * 0.5; ctx.shadowOffsetY = r * 0.12 }
  ctx.fillStyle = bg
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill()
  ctx.restore()
  drawIcon(ctx, name, cx, cy, r, fg, 2)
}

// ---------------------------------------------------------------- matn

export type Font = { family: string; weight: number; size: number; lh: number }
export const fontStr = (f: Font) => `${f.weight} ${f.size}px "${f.family}", ${FALLBACK}`
export const norm = (w: string) => w.toLowerCase().replace(/[^\p{L}\p{N}%]/gu, '')

export function lines(ctx: Ctx, text: string, f: Font, width: number): string[][] {
  ctx.font = fontStr(f)
  const out: string[][] = []
  for (const para of (text || '').split('\n')) {
    let cur: string[] = []
    for (const word of para.split(/\s+/).filter(Boolean)) {
      const test = [...cur, word].join(' ')
      if (cur.length && ctx.measureText(test).width > width) { out.push(cur); cur = [word] } else cur.push(word)
    }
    if (cur.length) out.push(cur)
  }
  return out
}

/** Matn maxLines qatorga sig'guncha (va bitta so'z kenglikdan oshmaguncha) shriftni kichraytiradi. */
export function fit(ctx: Ctx, text: string, family: string, weight: number, size: number, min: number, maxLines: number, width = CW, lh = 1.15) {
  let f: Font = { family, weight, size, lh }
  const over = (ls: string[][]) => ls.length > maxLines || ls.some(l => l.length === 1 && ctx.measureText(l[0]).width > width)
  let ls = lines(ctx, text, f, width)
  while (over(ls) && f.size > min) {
    f = { ...f, size: f.size - 2 }
    ls = lines(ctx, text, f, width)
  }
  return { f, ls, h: ls.length * f.size * f.lh }
}

type Paint = { color: string; accent?: string; mark?: string; hl?: Set<string>; align?: 'left' | 'center' }
function drawLines(ctx: Ctx, ls: string[][], f: Font, x: number, y: number, p: Paint, width = CW) {
  ctx.font = fontStr(f)
  ctx.textBaseline = 'alphabetic'
  ctx.textAlign = 'left'
  const space = ctx.measureText(' ').width
  ls.forEach((words, i) => {
    const base = y + f.size * (i + 0.82) + (f.size * (f.lh - 1)) * i
    const total = ctx.measureText(words.join(' ')).width
    let cx = p.align === 'center' ? x + (width - total) / 2 : x
    for (const w of words) {
      const ww = ctx.measureText(w).width
      const on = p.hl?.has(norm(w))
      if (on && p.mark) {
        ctx.fillStyle = p.mark
        ctx.fillRect(cx - 6, base - f.size * 0.62, ww + 12, f.size * 0.72)
      }
      ctx.fillStyle = on && !p.mark && p.accent ? p.accent : p.color
      ctx.fillText(w, cx, base)
      cx += ww + space
    }
  })
}

export function rrect(ctx: Ctx, x: number, y: number, w: number, h: number, r: number) {
  r = Math.max(0, Math.min(r, w / 2, h / 2))
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

function lum(hex: string) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex)
  if (!m) return 1
  const n = parseInt(m[1], 16)
  return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255
}
/** Och fon (qora matn) palitrasimi */
const isLight = (pal: Pal) => lum(pal.text) < 0.5
/** Urg'u rangi fonda ko'rinmasa (masalan, mono) — matn rangi */
const acc = (pal: Pal) => (pal.accent === pal.text ? pal.text : pal.accent)

// ---------------------------------------------------------------- fon va bezak

function radial(ctx: Ctx, x: number, y: number, r: number, color: string, alpha: number) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r)
  ctx.save()
  ctx.globalAlpha = alpha
  g.addColorStop(0, color); g.addColorStop(1, 'rgba(0,0,0,0)')
  ctx.fillStyle = g
  ctx.fillRect(0, 0, W, H)
  ctx.restore()
}

/** Orqa fon turi: gradient | solid | glow | split | mesh; rasm bo'lsa — rasm + palitra rangidagi parda. */
function fill(ctx: Ctx, pal: Pal, bg: string, i: number, photo: HTMLImageElement | null) {
  if (photo) {
    coverImg(ctx, photo, 0, 0, W, H, 0.5)
    const g = ctx.createLinearGradient(0, 0, 0, H)
    g.addColorStop(0, pal.bg[1]); g.addColorStop(1, pal.bg[0])
    ctx.save(); ctx.globalAlpha = 0.78; ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore()
    return
  }
  if (bg === 'solid') {
    ctx.fillStyle = pal.bg[0]
    ctx.fillRect(0, 0, W, H)
  } else if (bg === 'glow') {
    ctx.fillStyle = pal.bg[1]
    ctx.fillRect(0, 0, W, H)
    const flip = i % 2 === 1
    radial(ctx, flip ? W * 0.15 : W * 0.85, H * 0.12, 820, pal.accent, 0.5)
    radial(ctx, flip ? W * 0.9 : W * 0.1, H * 0.95, 700, pal.bg[0], 0.9)
  } else if (bg === 'split') {
    ctx.fillStyle = pal.bg[0]
    ctx.fillRect(0, 0, W, H)
    ctx.fillStyle = pal.bg[1]
    const a = i % 2 ? H * 0.62 : H * 0.72, b = i % 2 ? H * 0.78 : H * 0.56
    ctx.beginPath(); ctx.moveTo(0, a); ctx.lineTo(W, b); ctx.lineTo(W, H); ctx.lineTo(0, H); ctx.closePath(); ctx.fill()
    ctx.fillStyle = pal.accent  // urg'u chizig'i faqat pastki chetda — matn ustidan o'tmaydi
    ctx.fillRect(0, H - 14, W, 14)
  } else if (bg === 'mesh') {
    ctx.fillStyle = pal.bg[0]
    ctx.fillRect(0, 0, W, H)
    const k = i % 3
    radial(ctx, W * [0.1, 0.9, 0.5][k], H * [0.2, 0.3, 0.1][k], 820, pal.bg[1], 0.95)
    radial(ctx, W * [0.95, 0.15, 0.85][k], H * [0.85, 0.9, 0.75][k], 700, pal.accent, 0.3)
    radial(ctx, W * 0.5, H * 0.55, 600, pal.bg[0], 0.5)
  } else {
    const g = ctx.createLinearGradient(0, 0, W * 0.6, H)
    g.addColorStop(0, pal.bg[0]); g.addColorStop(1, pal.bg[1])
    ctx.fillStyle = g
    ctx.fillRect(0, 0, W, H)
  }
}

/** Yarim ton (halftone) nuqtalar: burchakdan uzoqlashgan sari kichrayadi */
function halftone(ctx: Ctx, color: string, ox: number, oy: number, reach: number, alpha: number) {
  ctx.save()
  ctx.fillStyle = color
  ctx.globalAlpha = alpha
  const step = 24
  for (let x = 12; x < W; x += step) {
    for (let y = 12; y < H; y += step) {
      const r = 8.5 * (1 - Math.hypot(x - ox, y - oy) / reach)
      if (r > 0.8) { ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill() }
    }
  }
  ctx.restore()
}

function background(ctx: Ctx, pal: Pal, decor: string, i: number, bg: string, photo: HTMLImageElement | null) {
  fill(ctx, pal, bg, i, photo)
  ctx.save()
  if (decor === 'blobs') {
    ctx.fillStyle = pal.accent
    ctx.globalAlpha = 0.13
    const flip = i % 2 === 1
    ctx.beginPath(); ctx.arc(flip ? 90 : W - 90, 150 + (i % 3) * 40, 250, 0, Math.PI * 2); ctx.fill()
    ctx.globalAlpha = 0.09
    ctx.beginPath(); ctx.arc(flip ? W - 60 : 60, H - 170, 190, 0, Math.PI * 2); ctx.fill()
  } else if (decor === 'halftone') {
    const flip = i % 2 === 1, light = isLight(pal)
    halftone(ctx, light ? acc(pal) : pal.text, flip ? 0 : W, 0, 760, light ? 0.5 : 0.16)
    halftone(ctx, light ? acc(pal) : pal.text, flip ? W : 0, H, 380, light ? 0.22 : 0.08)
  } else if (decor === 'grid') {
    ctx.fillStyle = pal.muted
    ctx.globalAlpha = 0.28
    for (let x = 36; x < W; x += 54) for (let y = 36; y < H; y += 54) { ctx.beginPath(); ctx.arc(x, y, 2.6, 0, Math.PI * 2); ctx.fill() }
  } else if (decor === 'lines') {
    ctx.strokeStyle = pal.accent
    ctx.globalAlpha = 0.14
    ctx.lineWidth = 16
    ctx.beginPath(); ctx.rect(W - 380, 0, 380, 300); ctx.clip()
    for (let k = -300; k < 700; k += 46) { ctx.beginPath(); ctx.moveTo(W - 380 + k, 0); ctx.lineTo(W - 380 + k + 300, 300); ctx.stroke() }
  }
  ctx.restore()
}

type ChromeOpt = { logo: HTMLImageElement | null; bar?: number; minimal?: boolean }
/** Yuqorida: logo yoki akkaunt nomi (pill) va "01 / 07"; pastda: progress chizig'i va "suring" o'qi. */
function chrome(ctx: Ctx, pal: Pal, body: string, i: number, total: number, handle: string, last: boolean, o: ChromeOpt) {
  ctx.textBaseline = 'middle'
  if (o.logo) {
    const r = Math.min(300 / o.logo.width, 84 / o.logo.height)
    ctx.drawImage(o.logo, PAD - 12, 108 - (o.logo.height * r) / 2, o.logo.width * r, o.logo.height * r)
  } else if (handle) {
    ctx.font = `600 29px "${body}", ${FALLBACK}`
    const tw = ctx.measureText(`@${handle}`).width
    ctx.fillStyle = pal.card
    rrect(ctx, PAD - 8, 78, tw + 78, 58, 29); ctx.fill()
    ctx.fillStyle = pal.accent === pal.text ? pal.muted : pal.accent
    ctx.beginPath(); ctx.arc(PAD + 22, 107, 9, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = pal.text
    ctx.fillText(`@${handle}`, PAD + 44, 108)
  }
  if (o.minimal || total < 2) return
  ctx.font = `700 28px "${body}", ${FALLBACK}`
  ctx.textAlign = 'right'
  ctx.fillStyle = pal.muted
  const two = (n: number) => String(n).padStart(2, '0')
  ctx.fillText(`${two(i + 1)} / ${two(total)}`, W - PAD, 108)
  ctx.textAlign = 'left'
  const y = H - 110, bw = o.bar ?? (last ? CW : CW - 120)
  ctx.fillStyle = pal.muted
  ctx.globalAlpha = 0.35
  rrect(ctx, PAD, y - 3, bw, 6, 3); ctx.fill()
  ctx.globalAlpha = 1
  ctx.fillStyle = pal.text
  rrect(ctx, PAD, y - 3, Math.max(12, bw * (i + 1) / total), 6, 3); ctx.fill()
  if (!last) {
    const cx = W - PAD - 36, cy = y
    ctx.save()
    ctx.shadowColor = 'rgba(0,0,0,.18)'; ctx.shadowBlur = 16
    ctx.fillStyle = pal.text
    ctx.beginPath(); ctx.arc(cx, cy, 36, 0, Math.PI * 2); ctx.fill()
    ctx.restore()
    ctx.strokeStyle = pal.bg[1]
    ctx.lineWidth = 6; ctx.lineCap = 'round'; ctx.lineJoin = 'round'
    ctx.beginPath(); ctx.moveTo(cx - 13, cy); ctx.lineTo(cx + 13, cy); ctx.moveTo(cx + 3, cy - 11); ctx.lineTo(cx + 14, cy); ctx.lineTo(cx + 3, cy + 11); ctx.stroke()
  }
}

// ---------------------------------------------------------------- slayd turlari
// Har bir tur avval o'lchanadi (draw=false). Masshtab k slayd maydonini to'ldiradigan eng katta qiymatga tanlanadi —
// qisqa matn katta va o'qishli, uzun matn sig'adi; bo'sh "teshik" qolmaydi.

type Env = { ctx: Ctx; pal: Pal; head: { f: string; w: number }; body: { f: string; w: number }; hl: Set<string>; img: HTMLImageElement | null; k: number; handle: string }
type Block = (e: Env, s: Slide, y: number, draw: boolean) => number
const Z = (e: Env, v: number) => Math.round(v * e.k)
const spacing = (ctx: Ctx, px: number) => { (ctx as unknown as { letterSpacing: string }).letterSpacing = `${px}px` }

function emojiLine(e: Env, s: Slide, y: number, draw: boolean, size: number, center = false) {
  if (!s.emoji) return 0
  const z = Z(e, size)
  if (draw) {
    e.ctx.font = `${z}px 'Segoe UI Emoji', 'Apple Color Emoji', 'Noto Color Emoji', ${FALLBACK}`
    e.ctx.textBaseline = 'top'
    e.ctx.textAlign = center ? 'center' : 'left'
    e.ctx.fillText(s.emoji, center ? W / 2 : PAD, y)
    e.ctx.textAlign = 'left'
  }
  return z * 1.2 + Z(e, 24)
}

function title(e: Env, text: string, y: number, draw: boolean, size: number, min: number, maxLines: number, align: 'left' | 'center' = 'left') {
  if (!text) return 0
  spacing(e.ctx, -Z(e, size) * 0.02)  // sarlavhalar zichroq — "jurnal" ko'rinishi
  const t = fit(e.ctx, text, e.head.f, e.head.w, Z(e, size), Z(e, min), maxLines, CW, 1.08)
  if (draw) drawLines(e.ctx, t.ls, t.f, PAD, y, { color: e.pal.text, accent: e.pal.accent, mark: e.pal.mark, hl: e.hl, align })
  spacing(e.ctx, 0)
  return t.h
}

function para(e: Env, text: string, y: number, draw: boolean, size: number, min: number, maxLines: number, align: 'left' | 'center' = 'left', color?: string) {
  if (!text) return 0
  const t = fit(e.ctx, text, e.body.f, e.body.w, Z(e, size), Z(e, min), maxLines, CW, 1.4)
  if (draw) drawLines(e.ctx, t.ls, t.f, PAD, y, { color: color || e.pal.body, align })
  return t.h
}

/** Sarlavha ustidagi belgi: ikonka bo'lsa — rangli doirada ikonka, bo'lmasa — urg'u chizig'i */
function mark(e: Env, s: Slide, y: number, draw: boolean, center = false) {
  if (s.icon) {
    const r = Z(e, 50)
    if (draw) iconDisc(e.ctx, s.icon, center ? W / 2 : PAD + r, y + r, r, e.pal.accent, e.pal.onAccent)
    return r * 2 + Z(e, 40)
  }
  if (draw) { e.ctx.fillStyle = e.pal.accent; rrect(e.ctx, center ? (W - Z(e, 96)) / 2 : PAD, y, Z(e, 96), Z(e, 12), Z(e, 6)); e.ctx.fill() }
  return Z(e, 12) + Z(e, 40)
}

const cover: Block = (e, s, y, d) => {
  let h = s.emoji ? emojiLine(e, s, y, d, 104) : mark(e, s, y, d)
  h += title(e, s.title, y + h, d, 118, 64, 6)
  if (s.body) h += Z(e, 44) + para(e, s.body, y + h + Z(e, 44), d, 46, 34, 4)
  return h
}

const text: Block = (e, s, y, d) => {
  let h = mark(e, s, y, d)
  h += title(e, s.title, y + h, d, 84, 50, 4)
  if (s.body) h += Z(e, 40) + para(e, s.body, y + h + Z(e, 40), d, 46, 34, 10)
  return h
}

/** list: tone pos — ✓, neg — ✕, bo'sh — 01, 02…; steps — raqamli doiralar va ular orasida chiziq. */
function itemsBlock(e: Env, s: Slide, y: number, d: boolean, kind: 'list' | 'steps') {
  const items = s.items || []
  const size = items.length > 4 ? 40 : 46
  const r = Z(e, 34), tx = PAD + Z(e, 112), tw = CW - Z(e, 112) - Z(e, 28)
  const gap = Z(e, kind === 'list' ? 20 : 28)
  let h = 0
  items.forEach((it, k) => {
    const t = fit(e.ctx, it, e.body.f, Math.max(e.body.w, 600), Z(e, size), Z(e, 30), 3, tw, 1.3)
    const ch = Math.max(t.h + Z(e, 56), Z(e, 112))
    if (d) {
      const cy = y + h + (kind === 'steps' ? Z(e, 56) : ch / 2)
      if (kind === 'list') { e.ctx.fillStyle = e.pal.card; rrect(e.ctx, PAD, y + h, CW, ch, Z(e, 28)); e.ctx.fill() }
      else if (k < items.length - 1) {
        e.ctx.fillStyle = e.pal.muted; e.ctx.globalAlpha = 0.5
        e.ctx.fillRect(PAD + Z(e, 56) - 2, cy + r + 8, 4, ch + gap - 2 * r - 16); e.ctx.globalAlpha = 1
      }
      const tone = kind === 'steps' ? 'num' : s.tone === 'pos' ? 'pos' : s.tone === 'neg' ? 'neg' : 'idx'
      const mx = PAD + Z(e, 56)
      e.ctx.textAlign = 'center'; e.ctx.textBaseline = 'middle'
      if (tone === 'idx') {  // 01, 02 — doirasiz, urg'u rangida
        e.ctx.fillStyle = e.pal.accent === e.pal.text ? e.pal.muted : e.pal.accent
        e.ctx.font = `800 ${Z(e, 40)}px "${e.head.f}", ${FALLBACK}`
        e.ctx.fillText(String(k + 1).padStart(2, '0'), mx, cy + 2)
      } else {
        e.ctx.fillStyle = tone === 'neg' ? e.pal.card : e.pal.accent
        e.ctx.beginPath(); e.ctx.arc(mx, cy, r, 0, Math.PI * 2); e.ctx.fill()
        e.ctx.fillStyle = tone === 'neg' ? acc(e.pal) : e.pal.onAccent
        e.ctx.font = `800 ${Z(e, 34)}px "${e.head.f}", ${FALLBACK}`
        e.ctx.fillText(tone === 'num' ? String(k + 1) : tone === 'pos' ? '✓' : '✕', mx, cy + 2)
      }
      e.ctx.textAlign = 'left'
      drawLines(e.ctx, t.ls, t.f, tx, y + h + (kind === 'steps' ? Z(e, 56) - t.f.size * 0.7 : (ch - t.h) / 2), { color: e.pal.text }, tw)
    }
    h += ch + gap
  })
  return h - gap
}

const listB: Block = (e, s, y, d) => {
  let h = s.icon ? mark(e, s, y, d) : 0
  h += title(e, s.title, y + h, d, 78, 46, 3)
  return h + Z(e, 48) + itemsBlock(e, s, y + h + Z(e, 48), d, 'list')
}
const stepsB: Block = (e, s, y, d) => {
  let h = s.icon ? mark(e, s, y, d) : 0
  h += title(e, s.title, y + h, d, 78, 46, 3)
  return h + Z(e, 52) + itemsBlock(e, s, y + h + Z(e, 52), d, 'steps')
}

/** features: ikonkali kartochkalar (≤3 — bir ustunda, 4+ — ikki ustunda) */
const featuresB: Block = (e, s, y, d) => {
  let h = title(e, s.title, y, d, 78, 46, 3) + Z(e, 48)
  const bs = (s.badges || []).slice(0, 6)
  const r = Z(e, 44), p = Z(e, 34), gap = Z(e, 22)
  if (bs.length <= 3) {
    const tw = CW - p * 2 - r * 2 - Z(e, 28)
    bs.forEach(b => {
      const t = fit(e.ctx, b.text, e.body.f, 600, Z(e, 42), Z(e, 30), 3, tw, 1.25)
      const ch = Math.max(t.h, r * 2) + p * 2
      if (d) {
        e.ctx.fillStyle = e.pal.card; rrect(e.ctx, PAD, y + h, CW, ch, Z(e, 32)); e.ctx.fill()
        iconDisc(e.ctx, b.icon, PAD + p + r, y + h + ch / 2, r, e.pal.accent, e.pal.onAccent)
        drawLines(e.ctx, t.ls, t.f, PAD + p + r * 2 + Z(e, 28), y + h + (ch - t.h) / 2, { color: e.pal.text }, tw)
      }
      h += ch + gap
    })
    return h - gap
  }
  const cw = (CW - gap) / 2, tw = cw - p * 2
  for (let k = 0; k < bs.length; k += 2) {
    const pair = bs.slice(k, k + 2).map(b => ({ b, t: fit(e.ctx, b.text, e.body.f, 600, Z(e, 36), Z(e, 26), 3, tw, 1.25) }))
    const ch = p * 2 + r * 2 + Z(e, 24) + Math.max(...pair.map(x => x.t.h))
    if (d) {
      pair.forEach(({ b, t }, j) => {
        const x = PAD + j * (cw + gap)
        e.ctx.fillStyle = e.pal.card; rrect(e.ctx, x, y + h, cw, ch, Z(e, 32)); e.ctx.fill()
        iconDisc(e.ctx, b.icon, x + p + r, y + h + p + r, r, e.pal.accent, e.pal.onAccent)
        drawLines(e.ctx, t.ls, t.f, x + p, y + h + p + r * 2 + Z(e, 24), { color: e.pal.text }, tw)
      })
    }
    h += ch + gap
  }
  return h - gap
}

const numberB: Block = (e, s, y, d) => {
  spacing(e.ctx, -Z(e, 300) * 0.03)
  const big = fit(e.ctx, s.big || '', e.head.f, e.head.w, Z(e, 300), 120, 1, CW, 1)
  if (d) drawLines(e.ctx, big.ls, big.f, PAD, y, { color: acc(e.pal) })
  spacing(e.ctx, 0)
  let h = big.h + Z(e, 36)
  h += title(e, s.title, y + h, d, 76, 46, 3)
  if (s.body) h += Z(e, 36) + para(e, s.body, y + h + Z(e, 36), d, 44, 32, 6)
  return h
}

const quoteB: Block = (e, s, y, d) => {
  if (d) {
    e.ctx.fillStyle = e.pal.accent
    e.ctx.font = `700 ${Z(e, 280)}px "Playfair Display", Georgia, serif`
    e.ctx.textBaseline = 'top'
    e.ctx.fillText('“', PAD - 10, y - Z(e, 40))
  }
  let h = Z(e, 170)
  spacing(e.ctx, -Z(e, 64) * 0.01)
  const q = fit(e.ctx, s.body || s.title, e.head.f, Math.min(e.head.w, 700), Z(e, 64), Z(e, 40), 8, CW, 1.25)
  if (d) drawLines(e.ctx, q.ls, q.f, PAD, y + h, { color: e.pal.text, accent: e.pal.accent, mark: e.pal.mark, hl: e.hl })
  spacing(e.ctx, 0)
  h += q.h
  if (s.body && s.title) h += Z(e, 44) + para(e, `— ${s.title}`, y + h + Z(e, 44), d, 38, 28, 2, 'left', e.pal.muted)
  return h
}

const compareB: Block = (e, s, y, d) => {
  let h = title(e, s.title, y, d, 78, 46, 3) + Z(e, 48)
  const [bad, good] = s.items || []
  const tx = PAD + Z(e, 130), tw = CW - Z(e, 130) - Z(e, 40)
  ;[bad, good].forEach((it, k) => {
    const t = fit(e.ctx, it || '', e.body.f, 600, Z(e, 44), Z(e, 30), 4, tw, 1.3)
    const ch = Math.max(t.h + Z(e, 72), Z(e, 150))
    if (d) {
      e.ctx.fillStyle = k ? e.pal.accent : e.pal.card
      rrect(e.ctx, PAD, y + h, CW, ch, Z(e, 32)); e.ctx.fill()
      e.ctx.fillStyle = k ? e.pal.onAccent : e.pal.muted
      e.ctx.font = `800 ${Z(e, 60)}px "${e.head.f}", ${FALLBACK}`
      e.ctx.textBaseline = 'middle'
      e.ctx.fillText(k ? '✓' : '✕', PAD + Z(e, 44), y + h + ch / 2 + 2)
      drawLines(e.ctx, t.ls, t.f, tx, y + h + (ch - t.h) / 2, { color: k ? e.pal.onAccent : e.pal.body }, tw)
    }
    h += ch + Z(e, 24)
  })
  return h - Z(e, 24)
}

const photoB: Block = (e, s, y, d) => {
  if (!e.img) return cover(e, s, y, d)
  const ih = Z(e, 620)
  if (d) {
    const img = e.img
    if (isCutout(img)) {  // fonsiz rasm: orqasida urg'u doirasi
      e.ctx.save(); e.ctx.globalAlpha = 0.9; e.ctx.fillStyle = e.pal.accent
      e.ctx.beginPath(); e.ctx.arc(W / 2, y + ih * 0.56, ih * 0.44, 0, Math.PI * 2); e.ctx.fill(); e.ctx.restore()
      const r = Math.min(CW / img.width, ih / img.height)
      e.ctx.drawImage(img, (W - img.width * r) / 2, y + ih - img.height * r, img.width * r, img.height * r)
    } else {
      e.ctx.save()
      rrect(e.ctx, PAD, y, CW, ih, Z(e, 40)); e.ctx.clip()
      coverImg(e.ctx, img, PAD, y, CW, ih)
      e.ctx.restore()
    }
  }
  let h = ih + Z(e, 52)
  h += title(e, s.title, y + h, d, 80, 46, 3)
  if (s.body) h += Z(e, 30) + para(e, s.body, y + h + Z(e, 30), d, 42, 30, 4)
  return h
}

const ctaB: Block = (e, s, y, d) => {
  let h = s.emoji ? emojiLine(e, s, y, d, 120, true) : mark(e, s, y, d, true)
  h += title(e, s.title, y + h, d, 92, 52, 4, 'center')
  if (s.body) h += Z(e, 36) + para(e, s.body, y + h + Z(e, 36), d, 44, 32, 5, 'center')
  if (s.big) {
    h += Z(e, 60)
    spacing(e.ctx, 2)
    const t = fit(e.ctx, s.big, e.head.f, e.head.w, Z(e, 72), Z(e, 40), 1, CW - 160, 1)
    const bw = Math.min(CW, e.ctx.measureText(s.big).width + Z(e, 140)), bh = t.f.size + Z(e, 70)
    if (d) {
      e.ctx.fillStyle = e.pal.accent
      rrect(e.ctx, (W - bw) / 2, y + h, bw, bh, bh / 2); e.ctx.fill()
      drawLines(e.ctx, t.ls, t.f, PAD, y + h + Z(e, 35), { color: e.pal.onAccent, align: 'center' })
    }
    spacing(e.ctx, 0)
    h += bh
  }
  if (e.handle) h += Z(e, 40) + para(e, `@${e.handle}`, y + h + Z(e, 40), d, 36, 28, 1, 'center', e.pal.muted)
  return h
}

// ---------------------------------------------------------------- to'liq kompozitsiyalar (rasm bilan)

/** Rasm: fonsiz PNG — doira ustida "kesilgan" holda; oddiy rasm — arka (yumaloq tepali) ramkada. */
function figure(e: Env, img: HTMLImageElement, x: number, y: number, w: number, h: number) {
  const { ctx, pal } = e
  if (isCutout(img)) {
    ctx.save()
    ctx.fillStyle = acc(pal); ctx.globalAlpha = isLight(pal) ? 0.14 : 0.22
    ctx.beginPath(); ctx.arc(x + w / 2, y + w * 0.55, w * 0.5, 0, Math.PI * 2); ctx.fill()
    ctx.restore()
    const r = Math.min((w * 1.35) / img.width, (H - y + 20) / img.height)
    ctx.drawImage(img, x + (w - img.width * r) / 2, H - img.height * r, img.width * r, img.height * r)
    return
  }
  ctx.save()
  ctx.fillStyle = isLight(pal) ? '#ffffff' : 'rgba(255,255,255,.16)'
  ctx.shadowColor = 'rgba(16,24,40,.18)'; ctx.shadowBlur = 40; ctx.shadowOffsetY = 14
  rrect(ctx, x - 12, y - 12, w + 24, h + 24, (w + 24) / 2); ctx.fill()
  ctx.restore()
  ctx.save()
  rrect(ctx, x, y, w, h, w / 2); ctx.clip()
  coverImg(ctx, img, x, y, w, h, 0.2)
  ctx.restore()
}

/** Ikon + yozuv ustuni (poster'da rasm yonida) */
function badgeColumn(e: Env, bs: Badge[], cx: number, top: number, bottom: number, labelW: number) {
  const { ctx, pal } = e
  if (!bs.length) return
  const light = isLight(pal)
  const r = 54, step = Math.min(240, (bottom - top) / bs.length)
  bs.forEach((b, k) => {
    const cy = top + step * k + r
    iconDisc(ctx, b.icon, cx, cy, r, light ? '#ffffff' : pal.accent, light ? acc(pal) : pal.onAccent, true)
    const t = fit(ctx, b.text.toUpperCase(), e.body.f, 700, 22, 16, 2, labelW - 20, 1.2)
    const ty = cy + r + 12
    ctx.save()
    ctx.fillStyle = light ? 'rgba(255,255,255,.9)' : 'rgba(0,0,0,.35)'
    rrect(ctx, cx - labelW / 2, ty - 7, labelW, t.h + 14, 14); ctx.fill()
    ctx.restore()
    drawLines(ctx, t.ls, t.f, cx - labelW / 2 + 10, ty, { color: pal.text, align: 'center' }, labelW - 20)
  })
}

/** Rasm bo'lmasa — katta ikonka (bo'sh joy qolmasin) */
function iconArt(e: Env, name: string, cx: number, cy: number, r: number) {
  const { ctx, pal } = e
  ctx.save(); ctx.fillStyle = acc(pal); ctx.globalAlpha = 0.12
  ctx.beginPath(); ctx.arc(cx, cy, r * 1.35, 0, Math.PI * 2); ctx.fill(); ctx.restore()
  iconDisc(ctx, name || 'sparkles', cx, cy, r, isLight(pal) ? '#ffffff' : pal.accent, isLight(pal) ? acc(pal) : pal.onAccent, true)
}

/** Sarlavha (urg'u so'zlar rangli) + qo'shimcha sarlavha chap chiziq bilan; balandlikni qaytaradi */
function headline(e: Env, s: Slide, y: number, d: boolean, size: number, width: number, upper: boolean) {
  const { ctx, pal } = e
  spacing(ctx, -Z(e, size) * 0.015)
  const t = fit(ctx, upper ? s.title.toUpperCase() : s.title, e.head.f, e.head.w, Z(e, size), Z(e, 48), 4, width, 1.05)
  if (d) drawLines(ctx, t.ls, t.f, PAD, y, { color: pal.text, accent: acc(pal), mark: pal.mark, hl: e.hl }, width)
  spacing(ctx, 0)
  let h = t.h
  if (s.body) {
    h += Z(e, 24)
    const b = fit(ctx, upper ? s.body.toUpperCase() : s.body, e.body.f, 700, Z(e, upper ? 34 : 40), Z(e, 24), 2, width - Z(e, 30), 1.25)
    if (d) {
      ctx.fillStyle = acc(pal)
      rrect(ctx, PAD, y + h + 4, Z(e, 7), b.h - 8, 3); ctx.fill()
      drawLines(ctx, b.ls, b.f, PAD + Z(e, 28), y + h, { color: upper ? acc(pal) : pal.body }, width - Z(e, 30))
    }
    h += b.h
  }
  return h
}

/** POSTER — bitta reklama posti: sarlavha, chapda rangli panel (dastur, jadval, tugma), o'ngda rasm va ikonkalar */
function posterDraw(e: Env, s: Slide, d: boolean): number {
  const { ctx, pal } = e
  const light = isLight(pal)
  const panel = light ? acc(pal) : 'rgba(255,255,255,.12)'
  const ink = light ? pal.onAccent : pal.text
  const disc = light ? acc(pal) : pal.bg[1]
  const bs = (s.badges || []).slice(0, 4)
  let y = 180
  y += headline(e, s, y, d, 96, CW, true)
  const pTop = y + Z(e, 48), PR = 640, R = 240
  if (d) {  // panel: o'ng tomoni yumaloq
    ctx.fillStyle = panel
    ctx.beginPath()
    ctx.moveTo(0, pTop); ctx.lineTo(PR - R, pTop); ctx.arcTo(PR, pTop, PR, pTop + R, R)
    ctx.lineTo(PR, H); ctx.lineTo(0, H); ctx.closePath(); ctx.fill()
    if (e.img) figure(e, e.img, bs.length ? 652 : 670, pTop - 10, bs.length ? 320 : 350, H - 70 - pTop)
    else iconArt(e, s.icon || 'sparkles', bs.length ? 800 : 860, pTop + 300, 140)
    badgeColumn(e, bs, W - 86, pTop, H - 110, 164)
  }
  // panel ichi
  const x = PAD - 24, cw = PR - 30 - x
  y = pTop + Z(e, 56)
  if (s.kicker) {
    const r = Z(e, 46)
    const t = fit(ctx, s.kicker.toUpperCase(), e.body.f, 800, Z(e, 28), 18, 1, cw - r * 2 - Z(e, 60), 1)
    if (d) {
      const tw = ctx.measureText(t.ls[0]?.join(' ') || '').width
      ctx.fillStyle = light ? 'rgba(0,0,0,.2)' : 'rgba(255,255,255,.1)'
      rrect(ctx, x + r, y + Z(e, 10), tw + r + Z(e, 50), r * 2 - Z(e, 20), r); ctx.fill()
      iconDisc(ctx, s.icon || 'sparkles', x + r, y + r, r, '#ffffff', disc)
      drawLines(ctx, t.ls, t.f, x + r * 2 + Z(e, 24), y + r - t.f.size * 0.55, { color: ink }, cw)
    }
    y += r * 2 + Z(e, 30)
  }
  for (const it of (s.items || []).slice(0, 7)) {
    const t = fit(ctx, it, e.body.f, e.body.w, Z(e, 34), Z(e, 24), 2, cw - Z(e, 36), 1.28)
    if (d) {
      ctx.fillStyle = ink; ctx.globalAlpha = 0.85
      ctx.beginPath(); ctx.arc(x + Z(e, 9), y + t.f.size * 0.6, Z(e, 6), 0, Math.PI * 2); ctx.fill(); ctx.globalAlpha = 1
      drawLines(ctx, t.ls, t.f, x + Z(e, 34), y, { color: ink }, cw - Z(e, 36))
    }
    y += t.h + Z(e, 14)
  }
  if (s.note) {
    y += Z(e, 16)
    if (d) {
      ctx.save(); ctx.strokeStyle = ink; ctx.globalAlpha = 0.35; ctx.lineWidth = 2; ctx.setLineDash([10, 8])
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + cw - 20, y); ctx.stroke(); ctx.restore()
    }
    y += Z(e, 30)
    const r = Z(e, 44), tw = cw - r * 2 - Z(e, 24)
    const t = fit(ctx, s.note, e.body.f, 600, Z(e, 30), 20, 3, tw, 1.3)
    const rowH = Math.max(r * 2, t.h)
    if (d) {
      iconDisc(ctx, s.note_icon || 'calendar-clock', x + r, y + rowH / 2, r, light ? 'rgba(0,0,0,.22)' : pal.accent, light ? ink : pal.onAccent)
      drawLines(ctx, t.ls, t.f, x + r * 2 + Z(e, 24), y + (rowH - t.h) / 2, { color: ink }, tw)
    }
    y += rowH + Z(e, 8)
  }
  if (s.big) {
    y += Z(e, 34)
    const r = Z(e, 38), bh = r * 2 + Z(e, 24)
    const t = fit(ctx, s.big.toUpperCase(), e.body.f, 800, Z(e, 30), 20, 2, cw - r * 2 - Z(e, 70), 1.15)
    if (d) {
      ctx.font = fontStr(t.f)
      const tw = Math.max(...t.ls.map(l => ctx.measureText(l.join(' ')).width))
      const bw = Math.min(cw, r * 2 + tw + Z(e, 76))
      ctx.save()
      ctx.fillStyle = 'rgba(255,255,255,.1)'
      rrect(ctx, x, y, bw, bh, bh / 2); ctx.fill()
      ctx.strokeStyle = ink; ctx.globalAlpha = 0.85; ctx.lineWidth = 3
      rrect(ctx, x, y, bw, bh, bh / 2); ctx.stroke()
      ctx.restore()
      iconDisc(ctx, 'send', x + Z(e, 12) + r, y + bh / 2, r, '#ffffff', disc)
      drawLines(ctx, t.ls, t.f, x + r * 2 + Z(e, 36), y + (bh - t.h) / 2, { color: ink }, cw)
    }
    y += bh
  }
  return y
}

function poster(e: Env, s: Slide) {
  for (let k = 1.25; ; k = Math.round((k - 0.05) * 100) / 100) {
    e.k = k
    if (posterDraw(e, s, false) <= H - 56 || k <= 0.7) break
  }
  posterDraw(e, s, true)
}

/** HERO — muqova + rasm: tepada katta sarlavha, pastda o'ngda rasm, chapda ikonkali afzalliklar */
function heroDraw(e: Env, s: Slide, d: boolean): number {
  const { ctx, pal } = e
  let y = TOP
  y += headline(e, s, y, d, 104, CW, false)
  const fTop = Math.max(y + Z(e, 60), 560), fw = 460, fx = W - fw - 64
  if (d) {
    if (e.img) figure(e, e.img, fx, fTop, fw, H - fTop + 60)
    else iconArt(e, s.icon || 'sparkles', fx + fw / 2, fTop + 250, 140)
  }
  const bs = (s.badges || []).slice(0, 4)
  const r = Z(e, 40), tw = fx - PAD - r * 2 - Z(e, 50)
  let by = fTop + Z(e, 24)
  for (const b of bs) {
    const t = fit(ctx, b.text, e.body.f, 600, Z(e, 32), 20, 2, tw, 1.22)
    const rowH = Math.max(r * 2, t.h)
    if (d) {
      iconDisc(ctx, b.icon, PAD + r, by + rowH / 2, r, pal.accent, pal.onAccent)
      drawLines(ctx, t.ls, t.f, PAD + r * 2 + Z(e, 22), by + (rowH - t.h) / 2, { color: pal.text }, tw)
    }
    by += rowH + Z(e, 28)
  }
  return Math.max(y, by)
}

function hero(e: Env, s: Slide) {
  for (let k = 1.15; ; k = Math.round((k - 0.05) * 100) / 100) {
    e.k = k
    if (heroDraw(e, s, false) <= BOTTOM + 30 || k <= 0.7) break
  }
  heroDraw(e, s, true)
}

const BLOCKS: Record<string, Block> = { cover, text, list: listB, steps: stepsB, features: featuresB, number: numberB, quote: quoteB, compare: compareB, photo: photoB, cta: ctaB }
const FULL: Record<string, (e: Env, s: Slide) => void> = { poster, hero }
const MAX_K: Record<string, number> = { cover: 1.1, cta: 1.12, number: 1.12, photo: 1.1, quote: 1.15, features: 1.15 }

export function layoutOf(s: Slide, i: number, total: number) {
  if (s.layout && (BLOCKS[s.layout] || FULL[s.layout])) return s.layout
  if (total === 1) return 'poster'
  return i === 0 ? 'cover' : i === total - 1 ? 'cta' : (s.items?.length || 0) >= 2 ? 'list' : 'text'
}

export type Imgs = { img?: HTMLImageElement | null; bg?: HTMLImageElement | null; logo?: HTMLImageElement | null }

export function drawSlide(cv: HTMLCanvasElement, s: Slide, i: number, total: number, style: Style, handle: string, imgs: Imgs = {}) {
  const ctx = cv.getContext('2d')
  if (!ctx) return
  cv.width = W; cv.height = H
  const pal = PALETTES[style.palette] || PALETTES.brand
  const font = FONTS[style.font] || FONTS.modern
  const lay = layoutOf(s, i, total)
  const e: Env = { ctx, pal, head: { f: font.head, w: font.headW }, body: { f: font.body, w: font.bodyW }, img: imgs.img || null, k: 1, handle,
    hl: new Set((s.highlight || '').split(/\s+/).map(norm).filter(Boolean)) }
  // emoji faqat muqova va yakuniy slaydda — ichki slaydlarda "arzon" ko'rinadi
  const slide = lay === 'cover' || lay === 'cta' ? s : { ...s, emoji: '' }
  const full = lay in FULL ? FULL[lay] : null
  background(ctx, pal, style.decor, i, style.bg || 'gradient', full ? null : imgs.bg || null)
  const last = i === total - 1
  if (full) {
    full(e, slide)
    chrome(ctx, pal, font.body, i, total, handle, last, { logo: imgs.logo || null, minimal: lay === 'poster', bar: lay === 'hero' ? 300 : undefined })
    return
  }
  const block = BLOCKS[lay]
  const avail = BOTTOM - TOP
  let h = 0
  for (let k = MAX_K[lay] ?? 1.35; ; k = Math.round((k - 0.05) * 100) / 100) {
    e.k = k
    h = block(e, slide, TOP, false)
    if (h <= avail || k <= 0.75) break
  }
  const y = Math.max(TOP, TOP + (avail - h) / 2)
  block(e, slide, y, true)
  chrome(ctx, pal, font.body, i, total, handle, last, { logo: imgs.logo || null })
}
