/** Karusel slaydlarini canvas'da chizish. AI dizaynni tanlaydi (layout, palitra, shrift, bezak) — chizish shu yerda. */

export type Slide = { layout?: string; title: string; body: string; items?: string[]; big?: string; highlight?: string; emoji?: string; tone?: string }
export type Style = { palette: string; font: string; decor: string; bg?: string; bg_image?: string }

type Pal = { bg: [string, string]; text: string; body: string; accent: string; onAccent: string; muted: string; card: string; mark?: string }
export const PALETTES: Record<string, Pal> = {
  brand: { bg: ['#f8333b', '#b3121a'], text: '#ffffff', body: 'rgba(255,255,255,.9)', accent: '#ffe14d', onAccent: '#1b1b22', muted: 'rgba(255,255,255,.65)', card: 'rgba(255,255,255,.14)' },
  midnight: { bg: ['#14142b', '#2a1540'], text: '#ffffff', body: 'rgba(255,255,255,.82)', accent: '#ff5c93', onAccent: '#ffffff', muted: 'rgba(255,255,255,.5)', card: 'rgba(255,255,255,.08)' },
  cream: { bg: ['#fff8ef', '#ffeede'], text: '#1f1a17', body: '#4a423c', accent: '#e5161f', onAccent: '#ffffff', muted: '#9a8f86', card: 'rgba(31,26,23,.06)' },
  mint: { bg: ['#ecfcf5', '#cdf3e3'], text: '#0f3d2e', body: '#2d5a4a', accent: '#0f9d6c', onAccent: '#ffffff', muted: '#6b9486', card: 'rgba(15,61,46,.07)' },
  ocean: { bg: ['#0b3a75', '#0a2350'], text: '#ffffff', body: 'rgba(255,255,255,.86)', accent: '#ffd23f', onAccent: '#0a2350', muted: 'rgba(255,255,255,.55)', card: 'rgba(255,255,255,.1)' },
  sunset: { bg: ['#ff8a3d', '#ff3d7f'], text: '#ffffff', body: 'rgba(255,255,255,.93)', accent: '#2b0f3a', onAccent: '#ffffff', muted: 'rgba(255,255,255,.72)', card: 'rgba(255,255,255,.2)' },
  mono: { bg: ['#ffffff', '#f0f0f0'], text: '#0b0b0b', body: '#3a3a3a', accent: '#0b0b0b', onAccent: '#ffffff', muted: '#8a8a8a', card: 'rgba(0,0,0,.05)', mark: '#ffe14d' },
  lavender: { bg: ['#f5f0ff', '#e2d6ff'], text: '#2a1a5e', body: '#4b3d7a', accent: '#7c4dff', onAccent: '#ffffff', muted: '#8d82b0', card: 'rgba(124,77,255,.1)' },
}
export const FONTS: Record<string, { label: string; head: string; headW: number; body: string; bodyW: number }> = {
  modern: { label: 'Montserrat', head: 'Montserrat', headW: 800, body: 'Montserrat', bodyW: 500 },
  bold: { label: 'Unbounded', head: 'Unbounded', headW: 700, body: 'Manrope', bodyW: 500 },
  elegant: { label: 'Playfair', head: 'Playfair Display', headW: 700, body: 'Inter', bodyW: 400 },
  playful: { label: 'Rubik', head: 'Rubik', headW: 800, body: 'Rubik', bodyW: 500 },
}
export const DECORS = ['blobs', 'grid', 'lines', 'none'] as const
export const BGS = ['gradient', 'solid', 'glow', 'split', 'mesh'] as const
export const LAYOUTS = ['cover', 'text', 'list', 'steps', 'number', 'quote', 'compare', 'photo', 'cta'] as const
export const DEFAULT_STYLE: Style = { palette: 'brand', font: 'modern', decor: 'blobs', bg: 'gradient' }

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
      l.href = 'https://fonts.googleapis.com/css2?family=Montserrat:wght@500;600;800&family=Unbounded:wght@700&family=Manrope:wght@500;600&family=Playfair+Display:wght@700&family=Rubik:wght@500;600;800&display=swap'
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
  ]).catch(() => {})
}

// ---------------------------------------------------------------- rasm

const images = new Map<string, Promise<HTMLImageElement | null>>()
export function loadImage(url: string): Promise<HTMLImageElement | null> {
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

// ---------------------------------------------------------------- matn

type Ctx = CanvasRenderingContext2D
type Font = { family: string; weight: number; size: number; lh: number }
const fontStr = (f: Font) => `${f.weight} ${f.size}px "${f.family}", ${FALLBACK}`
const norm = (w: string) => w.toLowerCase().replace(/[^\p{L}\p{N}%]/gu, '')

function lines(ctx: Ctx, text: string, f: Font, width: number): string[][] {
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

/** Matn maxLines qatorga sig'guncha shriftni kichraytiradi. */
function fit(ctx: Ctx, text: string, family: string, weight: number, size: number, min: number, maxLines: number, width = CW, lh = 1.15) {
  let f: Font = { family, weight, size, lh }
  let ls = lines(ctx, text, f, width)
  while (ls.length > maxLines && f.size > min) {
    f = { ...f, size: f.size - 4 }
    ls = lines(ctx, text, f, width)
  }
  return { f, ls, h: ls.length * f.size * f.lh }
}

type Paint = { color: string; accent?: string; mark?: string; hl?: Set<string>; align?: 'left' | 'center' }
function drawLines(ctx: Ctx, ls: string[][], f: Font, x: number, y: number, p: Paint, width = CW) {
  ctx.font = fontStr(f)
  ctx.textBaseline = 'alphabetic'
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

function rrect(ctx: Ctx, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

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
    const r = Math.max(W / photo.width, H / photo.height)
    const sw = W / r, sh = H / r
    ctx.drawImage(photo, (photo.width - sw) / 2, (photo.height - sh) / 2, sw, sh, 0, 0, W, H)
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

/** Yuqorida: akkaunt nomi (pill) va "01 / 07"; pastda: progress chizig'i va "suring" o'qi. */
function chrome(ctx: Ctx, pal: Pal, body: string, i: number, total: number, handle: string, last: boolean) {
  ctx.textBaseline = 'middle'
  if (handle) {
    ctx.font = `600 29px "${body}", ${FALLBACK}`
    const tw = ctx.measureText(`@${handle}`).width
    ctx.fillStyle = pal.card
    rrect(ctx, PAD - 8, 78, tw + 78, 58, 29); ctx.fill()
    ctx.fillStyle = pal.accent === pal.text ? pal.muted : pal.accent
    ctx.beginPath(); ctx.arc(PAD + 22, 107, 9, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = pal.text
    ctx.fillText(`@${handle}`, PAD + 44, 108)
  }
  ctx.font = `700 28px "${body}", ${FALLBACK}`
  ctx.textAlign = 'right'
  ctx.fillStyle = pal.muted
  const two = (n: number) => String(n).padStart(2, '0')
  ctx.fillText(`${two(i + 1)} / ${two(total)}`, W - PAD, 108)
  ctx.textAlign = 'left'
  const y = H - 110, bw = last ? CW : CW - 120
  ctx.fillStyle = pal.muted
  ctx.globalAlpha = 0.35
  rrect(ctx, PAD, y - 3, bw, 6, 3); ctx.fill()
  ctx.globalAlpha = 1
  ctx.fillStyle = pal.text
  rrect(ctx, PAD, y - 3, Math.max(12, bw * (i + 1) / total), 6, 3); ctx.fill()
  if (!last) {
    const cx = W - PAD - 36, cy = y
    ctx.fillStyle = pal.text
    ctx.beginPath(); ctx.arc(cx, cy, 36, 0, Math.PI * 2); ctx.fill()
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

function bar(e: Env, y: number, draw: boolean, center = false) {
  if (draw) { e.ctx.fillStyle = e.pal.accent; rrect(e.ctx, center ? (W - Z(e, 96)) / 2 : PAD, y, Z(e, 96), Z(e, 12), Z(e, 6)); e.ctx.fill() }
  return Z(e, 12) + Z(e, 40)
}

const cover: Block = (e, s, y, d) => {
  let h = s.emoji ? emojiLine(e, s, y, d, 104) : bar(e, y, d)
  h += title(e, s.title, y + h, d, 118, 64, 6)
  if (s.body) h += Z(e, 44) + para(e, s.body, y + h + Z(e, 44), d, 46, 34, 4)
  return h
}

const text: Block = (e, s, y, d) => {
  let h = bar(e, y, d)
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
        e.ctx.fillStyle = tone === 'neg' ? (e.pal.accent === e.pal.text ? e.pal.text : e.pal.accent) : e.pal.onAccent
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
  const h = title(e, s.title, y, d, 78, 46, 3)
  return h + Z(e, 48) + itemsBlock(e, s, y + h + Z(e, 48), d, 'list')
}
const stepsB: Block = (e, s, y, d) => {
  const h = title(e, s.title, y, d, 78, 46, 3)
  return h + Z(e, 52) + itemsBlock(e, s, y + h + Z(e, 52), d, 'steps')
}

const numberB: Block = (e, s, y, d) => {
  spacing(e.ctx, -Z(e, 300) * 0.03)
  const big = fit(e.ctx, s.big || '', e.head.f, e.head.w, Z(e, 300), 120, 1, CW, 1)
  if (d) drawLines(e.ctx, big.ls, big.f, PAD, y, { color: e.pal.accent === e.pal.text ? e.pal.text : e.pal.accent })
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
  const ih = 600
  if (d) {
    const img = e.img
    const r = Math.max(CW / img.width, ih / img.height)
    const sw = CW / r, sh = ih / r
    e.ctx.save()
    rrect(e.ctx, PAD, y, CW, ih, 40); e.ctx.clip()
    e.ctx.drawImage(img, (img.width - sw) / 2, (img.height - sh) / 2, sw, sh, PAD, y, CW, ih)
    e.ctx.restore()
  }
  let h = ih + Z(e, 52)
  h += title(e, s.title, y + h, d, 80, 46, 3)
  if (s.body) h += Z(e, 30) + para(e, s.body, y + h + Z(e, 30), d, 42, 30, 4)
  return h
}

const ctaB: Block = (e, s, y, d) => {
  let h = s.emoji ? emojiLine(e, s, y, d, 120, true) : bar(e, y, d, true)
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

const BLOCKS: Record<string, Block> = { cover, text, list: listB, steps: stepsB, number: numberB, quote: quoteB, compare: compareB, photo: photoB, cta: ctaB }
const MAX_K: Record<string, number> = { cover: 1.1, cta: 1.12, number: 1.12, photo: 1.1, quote: 1.15 }

export function layoutOf(s: Slide, i: number, total: number) {
  if (s.layout && BLOCKS[s.layout]) return s.layout
  return i === 0 ? 'cover' : i === total - 1 ? 'cta' : (s.items?.length || 0) >= 2 ? 'list' : 'text'
}

export function drawSlide(cv: HTMLCanvasElement, s: Slide, i: number, total: number, style: Style, handle: string, img: HTMLImageElement | null, bgImg: HTMLImageElement | null = null) {
  const ctx = cv.getContext('2d')
  if (!ctx) return
  cv.width = W; cv.height = H
  const pal = PALETTES[style.palette] || PALETTES.brand
  const font = FONTS[style.font] || FONTS.modern
  const lay = layoutOf(s, i, total)
  const e: Env = { ctx, pal, head: { f: font.head, w: font.headW }, body: { f: font.body, w: font.bodyW }, img, k: 1, handle,
    hl: new Set((s.highlight || '').split(/\s+/).map(norm).filter(Boolean)) }
  // emoji faqat muqova va yakuniy slaydda — ichki slaydlarda "arzon" ko'rinadi
  const slide = lay === 'cover' || lay === 'cta' ? s : { ...s, emoji: '' }
  background(ctx, pal, style.decor, i, style.bg || 'gradient', bgImg)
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
  chrome(ctx, pal, font.body, i, total, handle, i === total - 1)
}
