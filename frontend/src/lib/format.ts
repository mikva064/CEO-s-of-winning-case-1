import { LANG, LOCALE, tr } from './i18n'

export function fmtDate(iso?: string | null): string {
  if (!iso) return '—'
  const [y, m, d] = iso.slice(0, 10).split('-')
  return `${d}.${m}.${y}`
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return '—'
  // сервер отдаёт время в UTC без пояса — считаем его UTC
  const dt = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z')
  return dt.toLocaleString(LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86400000)
}

export function addDays(iso: string, n: number): string {
  const d = new Date(iso + 'T00:00:00Z')
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

export function age(birth: string | null, asOf: string): string {
  if (!birth) return '—'
  const months = Math.floor(daysBetween(birth, asOf) / 30.44)
  if (months < 1) return tr('{n} дн.', { n: daysBetween(birth, asOf) })
  if (months < 24) return tr('{n} мес.', { n: months })
  const y = Math.floor(months / 12)
  const m = months % 12
  const years = LANG === 'kk' ? `${y} жас` : `${y} ${plural(y, 'год', 'года', 'лет')}`
  return years + (m ? ' ' + tr('{n} мес.', { n: m }) : '')
}

export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100
  const b = a % 10
  if (a > 10 && a < 20) return many
  if (b > 1 && b < 5) return few
  if (b === 1) return one
  return many
}

export const MONTHS_SHORT = LANG === 'kk'
  ? ['қаң', 'ақп', 'нау', 'сәу', 'мам', 'мау', 'шіл', 'там', 'қыр', 'қаз', 'қар', 'жел']
  : ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

export function fmtMonth(ym: string): string {
  const [y, m] = ym.split('-')
  return `${MONTHS_SHORT[Number(m) - 1]} ${y.slice(2)}`
}

export function todayIso(): string {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

export function animalLabel(a: { inv: number | null; name: string | null }): string {
  return `${a.name ?? tr('Без клички')} · ${tr('инв.')} ${a.inv ?? '—'}`
}
