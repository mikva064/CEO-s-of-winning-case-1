/**
 * Русский и казахский интерфейс.
 *
 * Ключ — русский текст: tr('Главная'). Перевод лежит в i18n.kk.ts; если его нет, показывается русский.
 * Язык хранится в localStorage и уходит на сервер в Accept-Language (backend.ts), поэтому
 * ошибки, замечания паспорта, PDF и ассистент тоже приходят на выбранном языке.
 * При смене языка страница перезагружается — так все данные с сервера перезапрашиваются на новом языке.
 */
import { KK } from './i18n.kk'

export type Lang = 'ru' | 'kk'

function stored(): Lang {
  try { return localStorage.getItem('kp.lang') === 'kk' ? 'kk' : 'ru' } catch { return 'ru' }
}

export const LANG: Lang = stored()
export const LOCALE = LANG === 'kk' ? 'kk-KZ' : 'ru-RU'

if (typeof document !== 'undefined') document.documentElement.lang = LANG

export function tr(ru: string, params?: Record<string, unknown>): string {
  let text = LANG === 'kk' ? (KK[ru] ?? ru) : ru
  if (params) text = text.replace(/\{(\w+)\}/g, (m, key) => (key in params ? String(params[key] ?? '') : m))
  return text
}

export function setLang(lang: Lang) {
  try { localStorage.setItem('kp.lang', lang) } catch { /* приватный режим */ }
  location.reload()
}

if (typeof document !== 'undefined' && LANG === 'kk') document.title = 'ІҚМ цифрлық паспорты'
