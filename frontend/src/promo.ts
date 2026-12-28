// Yangi yil aksiyasi: oylik obunaga −20%, 10-yanvar 2027 oxirigacha (Dushanbe vaqti).
// Muddat tugagach o'zi yashirinadi — kodni o'chirish shart emas.
export const PROMO_PCT = 20
const PROMO_END = new Date('2027-01-10T23:59:59+05:00')

export const promoActive = () => Date.now() < PROMO_END.getTime()
export const promoPrice = (price: number) => Math.round(price * (100 - PROMO_PCT) / 100)

const LABEL: Record<string, string> = {
  tj: `🎄 Соли нав: −${PROMO_PCT}% то 10 январ`,
  ru: `🎄 Новый год: −${PROMO_PCT}% до 10 января`,
  uz: `🎄 Yangi yil: 10-yanvargacha −${PROMO_PCT}%`,
  en: `🎄 New Year: −${PROMO_PCT}% until January 10`,
}
export const promoLabel = (lang: string) => LABEL[lang] ?? LABEL.ru
