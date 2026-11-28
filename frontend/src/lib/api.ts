/**
 * Слой данных. Два режима:
 *  - VITE_API_URL пуст  → мок: JSON из Excel (public/data) + новые события в localStorage;
 *  - VITE_API_URL задан → бэкенд команды (FastAPI), адаптер в backend.ts.
 * Компоненты работают только через этот модуль и не знают, какой режим включён.
 */
import type { AnimalDetail, AnimalEvent, AnimalSummary, HerdStats, NewEvent, Warning } from './types'
import { ROLES } from './roles'
import { addDays, fmtDate } from './format'

import * as backend from './backend'
import { getSession, type Session } from './backend'
export { getSession, setSession, type Session } from './backend'

export const isMock = !backend.API

// ------------------------------------------------------------------ мок
const LOCAL_KEY = 'kp.events.v1'
type LocalStore = Record<string, AnimalEvent[]>
function loadLocal(): LocalStore {
  try { return JSON.parse(localStorage.getItem(LOCAL_KEY) || '{}') } catch { return {} }
}
function saveLocal(s: LocalStore) {
  try { localStorage.setItem(LOCAL_KEY, JSON.stringify(s)) } catch { /* ignore */ }
}
export function resetLocalEvents() { saveLocal({}); animalsCache = null }

let animalsCache: Promise<AnimalSummary[]> | null = null
let herdCache: Promise<HerdStats> | null = null

function mockAnimals(): Promise<AnimalSummary[]> {
  if (!animalsCache) animalsCache = fetch('/data/animals.json').then(r => r.json())
  return animalsCache.then(list => {
    const local = loadLocal()
    return list.map(a => (local[a.id]?.length ? applyEvents({ ...a, warnings: [...a.warnings] }, local[a.id]) : a))
  })
}

/** Пересчёт производных полей и снятие предупреждений после новых событий. */
export function applyEvents<T extends AnimalSummary>(a: T, evs: AnimalEvent[], allEvents?: AnimalEvent[]): T {
  for (const e of [...evs].sort((x, y) => x.date.localeCompare(y.date))) {
    switch (e.type) {
      case 'milk':
        if (!a.lastMilk || e.date >= a.lastMilk.date) a.lastMilk = { date: e.date, kg: Number(e.milk), scc: (e.scc as number) ?? null }
        a.warnings = a.warnings.filter(w => !(w.code === 'milk_gap' && w.month === e.date.slice(0, 7)))
        break
      case 'move':
        a.group = (e.toGroup as string) || a.group
        a.warnings = a.warnings.filter(w => w.code !== 'no_group' && w.code !== 'group_conflict')
        break
      case 'calving':
        a.lactation = (a.lactation || 0) + 1
        a.lastCalving = e.date
        a.lactating = true
        a.pregnant = false
        a.expectedCalving = null
        a.warnings = a.warnings.filter(w => w.code !== 'calving_overdue')
        break
      case 'insemination':
        a.lastInsemination = { date: e.date, uziResult: null, bull: (e.bull as string) ?? null }
        a.inseminationsSinceCalving += 1
        break
      case 'uzi': {
        const res = e.uziResult as string
        if (a.lastInsemination) a.lastInsemination.uziResult = res
        if (res === 'стельная' && a.lastInsemination) {
          a.pregnant = true
          a.expectedCalving = addDays(a.lastInsemination.date, 280)
        }
        a.warnings = a.warnings.filter(w => !(w.code === 'no_uzi' && (!e.refId || w.refId === e.refId)))
        if (allEvents && e.refId) {
          const ins = allEvents.find(x => x.id === e.refId)
          if (ins) { ins.uziResult = res; ins.uziDate = e.date }
        }
        break
      }
      case 'treatment': {
        const wait = Number(e.milkWithdrawalDays || 0)
        if (wait > 0) {
          const until = addDays(e.date, Number(e.courseDays || 0) + wait)
          if (!a.withdrawalUntil || until > a.withdrawalUntil) { a.withdrawalUntil = until; a.withdrawalDrug = e.drug as string }
        }
        break
      }
      case 'vet':
        a.warnings = a.warnings.filter(w => !(w.code === 'vet_overdue' && w.test === e.title))
        if (e.result === 'положительно') a.warnings.push({ code: 'positive_test', level: 'critical', text: `${e.title} ${fmtDate(e.date)}: ПОЛОЖИТЕЛЬНЫЙ результат` })
        break
      case 'disposal':
        a.inHerd = false
        a.status = String(e.kind || 'выбыло')
        a.departure = { date: e.date, kind: String(e.kind), reason: String(e.reason || '') }
        break
    }
  }
  return a
}

export function titleFor(e: NewEvent): string {
  switch (e.type) {
    case 'milk': return `Контрольная дойка: ${e.milk} кг`
    case 'calving': return `Отёл, ${e.calfSex || 'пол не указан'}${e.calfWeight ? ` ${e.calfWeight} кг` : ''}`
    case 'insemination': return 'Осеменение'
    case 'uzi': return `УЗИ: ${e.uziResult}`
    case 'move': return `Перевод: ${e.fromGroup || '—'} → ${e.toGroup}`
    case 'treatment': return String(e.diagnosis || 'Лечение')
    case 'vet': return String(e.title || 'Ветмероприятие')
    case 'disposal': return `Выбытие: ${e.kind}`
    default: return e.type
  }
}

// ------------------------------------------------------------------ публичный API
export const api = {
  async listAnimals(): Promise<AnimalSummary[]> {
    if (!isMock) throw new Error('В режиме бэкенда полный список не загружается')
    return mockAnimals()
  },

  async search(q: string, limit = 30): Promise<AnimalSummary[]> {
    const s = q.trim().toLowerCase().replace(/\s+/g, '')
    if (!s) return []
    if (!isMock) return backend.search(q, limit)
    const list = await mockAnimals()
    const scored: [number, AnimalSummary][] = []
    for (const a of list) {
      let score = 0
      const inv = a.inv != null ? String(a.inv) : ''
      if (inv === s) score = 100
      else if (a.inzh && a.inzh.toLowerCase() === s) score = 95
      else if (a.inzh && a.inzh.toLowerCase().includes(s) && s.length >= 4) score = 70
      else if (a.inzhRaw && a.inzhRaw.toLowerCase().replace(/\s+/g, '').includes(s) && s.length >= 4) score = 65
      else if (a.name && a.name.toLowerCase() === s) score = 60
      else if (a.name && a.name.toLowerCase().startsWith(s)) score = 50
      else if (inv.startsWith(s)) score = 40
      if (score) scored.push([score + (a.inHerd ? 5 : 0), a])
    }
    return scored.sort((x, y) => y[0] - x[0] || (x[1].inv ?? 0) - (y[1].inv ?? 0)).slice(0, limit).map(x => x[1])
  },

  async getAnimal(id: string): Promise<AnimalDetail> {
    if (!isMock) return backend.passport(id)
    const d: AnimalDetail = await fetch(`/data/a/${encodeURIComponent(id)}.json`).then(r => {
      if (!r.ok) throw new Error('Животное не найдено')
      return r.json()
    })
    const local = loadLocal()[id] || []
    if (local.length) {
      d.events = [...d.events, ...local].sort((x, y) => x.date.localeCompare(y.date) || (x.createdAt ? 1 : 0) - (y.createdAt ? 1 : 0))
      applyEvents(d as unknown as AnimalSummary, local, d.events)
    }
    return d
  },

  async getHerd(): Promise<HerdStats> {
    if (!isMock) { if (!herdCache) herdCache = backend.herd(); return herdCache }
    if (!herdCache) herdCache = fetch('/data/herd.json').then(r => r.json())
    return herdCache
  },

  async addEvent(animalId: string, e: NewEvent, opts: { allowRelated?: boolean } = {}): Promise<AnimalEvent> {
    const s = getSession()
    if (s && !ROLES[s.role].adds.includes(e.type)) throw new Error('Эта роль не вносит такие события')
    if (!isMock) {
      await backend.addEvent(animalId, e, opts)
      herdCache = null
      return { ...e, id: 'new', title: titleFor(e), author: s?.name, createdAt: new Date().toISOString() } as AnimalEvent
    }
    const ev: AnimalEvent = {
      ...e,
      id: `L${Date.now()}`,
      title: titleFor(e),
      author: s?.name ?? null,
      role: s ? ROLES[s.role].label.toLowerCase() : null,
      source: 'Внесено в системе',
      createdAt: new Date().toISOString(),
      local: true,
    }
    const store = loadLocal()
    store[animalId] = [...(store[animalId] || []), ev]
    saveLocal(store)
    return ev
  },

  /** PDF паспорта: с бэкенда (с QR-подписью сервера) или печатная форма /print/:id */
  async openPassportPdf(id: string): Promise<void> {
    if (!isMock) return backend.openPdf(id)
    window.open(`/print/${encodeURIComponent(id)}?auto=1`, '_blank')
  },

  async login(username: string, password: string): Promise<Session> {
    return backend.login(username, password)
  },

  localEventsCount(): number {
    return Object.values(loadLocal()).reduce((n, l) => n + l.length, 0)
  },

  recentLocalEvents(): (AnimalEvent & { animalId: string })[] {
    const out: (AnimalEvent & { animalId: string })[] = []
    for (const [animalId, l] of Object.entries(loadLocal())) for (const e of l) out.push({ ...e, animalId })
    return out.sort((a, b) => (b.createdAt || '').localeCompare(a.createdAt || ''))
  },
}

export const LEVEL_ORDER: Record<Warning['level'], number> = { critical: 0, high: 1, medium: 2, info: 3 }
export function seriousWarnings(w: Warning[]) { return w.filter(x => x.level !== 'info') }
