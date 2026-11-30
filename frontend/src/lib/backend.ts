/**
 * Адаптер к бэкенду команды (FastAPI, repo: backend/). Переводит его ответы
 * в модель фронтенда (types.ts), чтобы экраны не зависели от формата API.
 */
import type { AnimalDetail, AnimalEvent, AnimalSummary, Bull, GroupStat, HerdStats, NewEvent, Role, Warning } from './types'
import { daysBetween, fmtDate } from './format'
import { tr } from './i18n'

const RAW_API = (import.meta.env.VITE_API_URL as string | undefined) || ''
// «/» — бэкенд на том же адресе, что и страница (через прокси dev-сервера или nginx)
export const API = RAW_API === '/' ? window.location.origin : RAW_API.replace(/\/$/, '')

// ------------------------------------------------------------------ сессия
const SESSION_KEY = 'kp.session'
export interface Session { name: string; role: Role; title: string; token?: string; username?: string }
export function getSession(): Session | null {
  try { return JSON.parse(localStorage.getItem(SESSION_KEY) || 'null') } catch { return null }
}
export function setSession(s: Session | null) {
  try { s ? localStorage.setItem(SESSION_KEY, JSON.stringify(s)) : localStorage.removeItem(SESSION_KEY) } catch { /* приватный режим */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) { super(message) }
}

/** Дата «сегодня» для отчётов; если закреплена (демо на исторических данных) — формы подставляют её */
export async function meta(): Promise<{ as_of: string; as_of_fixed: boolean }> {
  return http('/api/meta')
}

export async function http<T>(path: string, init: RequestInit = {}): Promise<T> {
  const s = getSession()
  const res = await fetch(API + path, {
    ...init,
    headers: {
      ...(init.body && !(init.body instanceof URLSearchParams) && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      'Accept-Language': localStorage.getItem('kp.lang') || 'ru',
      ...(s?.token ? { Authorization: `Bearer ${s.token}` } : {}),
      ...init.headers,
    },
  })
  if (res.status === 401 && s) { setSession(null); location.href = '/login' }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`
    let code: string | undefined
    try {
      const j = await res.json()
      const d = j.detail
      if (typeof d === 'string') msg = d
      else if (d?.message) { msg = d.message; code = d.code }
      else if (Array.isArray(d)) msg = d.map((x: { msg: string; loc?: string[] }) => `${x.loc?.slice(-1)[0] ?? ''}: ${x.msg}`).join('; ')
    } catch { /* не JSON */ }
    throw new ApiError(res.status, msg, code)
  }
  const ct = res.headers.get('content-type') || ''
  return (ct.includes('json') ? res.json() : res.blob()) as Promise<T>
}

// ------------------------------------------------------------------ роли
const ROLE_FROM: Record<string, Role> = { zootechnician: 'zootech', veterinarian: 'vet', operator: 'operator', manager: 'manager', admin: 'manager' }
export const LOGIN_FOR: Record<Role, string> = { zootech: 'zootech', vet: 'vet', operator: 'operator', manager: 'manager' }

export async function login(username: string, password: string): Promise<Session> {
  const body = new URLSearchParams({ username, password })
  const r = await http<{ access_token: string; user: { full_name: string; role: string; username: string } }>('/api/auth/token', { method: 'POST', body })
  return { name: r.user.full_name, role: ROLE_FROM[r.user.role] ?? 'manager', title: r.user.role, token: r.access_token, username: r.user.username }
}

// ------------------------------------------------------------------ формы ответов бэкенда
interface BGroup { id: number; name: string }
interface BAnimal {
  id: number; inv_number: number | null; inzh: string | null; name: string | null; sex: 'female' | 'male'; status: string
  breed?: string | null; birth_date?: string | null; origin?: string | null; origin_country_number?: string | null
  arrival_date?: string | null; group?: BGroup | null; note?: string | null; mother_id?: number | null
}
interface BBull { id: number; code: string | null; name: string; breed?: string | null; supplier?: string | null; country?: string | null }
interface BIssue { code: string; severity: 'error' | 'warning' | 'info'; message: string }

const STATUS_RU: Record<string, [string, string]> = {
  in_herd: [tr('в стаде'), tr('в стаде')], sold: [tr('продана'), tr('продан')], culled: [tr('выбракована'), tr('выбракован')],
  dead: [tr('пала'), tr('пал')], disposed: [tr('выбыла'), tr('выбыл')],
}
const LEVEL: Record<string, Warning['level']> = { error: 'high', warning: 'medium', info: 'info' }
const KIND_RU: Record<string, string> = { sale: 'продажа', cull: 'выбраковка', death: 'гибель' }
const KIND_TO: (ru: string) => string = ru => (ru.includes('гибель') ? 'death' : ru.includes('выбраков') ? 'cull' : 'sale')
const UZI_RU: Record<string, string> = { pregnant: 'стельная', open: 'яловая' }  // значения формы; на экран — через tr()
const SEX_RU: Record<string, string> = { female: 'тёлочка', male: 'бычок' }

export function toSummary(a: BAnimal, extra: Partial<AnimalSummary> = {}): AnimalSummary {
  return {
    id: String(a.id), inv: a.inv_number, inzh: a.inzh, inzhRaw: null, name: a.name, sex: a.sex,
    breed: a.breed ?? null, birth: a.birth_date ?? null, origin: a.origin ?? null,
    group: a.group?.name ?? null, category: a.group ? categoryOf(a.group.name) : null,
    status: (STATUS_RU[a.status] ?? [a.status, a.status])[a.sex === 'female' ? 0 : 1], inHerd: a.status === 'in_herd',
    lactation: 0, lactating: false, dim: null, lastCalving: null, lastMilk: null, pregnant: false, expectedCalving: null,
    withdrawalUntil: null, inseminationsSinceCalving: 0, lastInsemination: null, mother: null, fatherName: null,
    departure: null, warnings: [], ...extra,
  }
}

export function categoryOf(g: string): string {
  const s = g.toLowerCase()
  if (s.includes('профилакт') || s.includes('телята')) return 'Телята'
  if (s.includes('тёлк') || s.includes('телк')) return 'Ремонтные тёлки'
  if (s.includes('нетел') || s.includes('сухост') || s.includes('родильн')) return 'Нетели и сухостойные'
  if (s.includes('дойн') || s.includes('раздой') || s.includes('новотел')) return 'Дойные коровы'
  if (s.includes('госпит')) return 'Госпиталь'
  if (s.includes('карант')) return 'Карантин'
  return 'Прочее'
}

// ------------------------------------------------------------------ животные
export async function search(q: string, limit: number): Promise<AnimalSummary[]> {
  const r = await http<{ items: BAnimal[] }>(`/api/animals?q=${encodeURIComponent(q.trim())}&limit=${Math.min(limit, 500)}`)
  return r.items.map(a => toSummary(a)).sort((x, y) => Number(y.inHerd) - Number(x.inHerd))
}

/* eslint-disable @typescript-eslint/no-explicit-any */
export async function passport(id: string): Promise<AnimalDetail & { asOf: string }> {
  const p = await http<any>(`/api/animals/${encodeURIComponent(id)}/passport`)
  const a: BAnimal = p.animal
  const ev: AnimalEvent[] = []
  const push = (e: Omit<AnimalEvent, 'id'> & { id: string }) => ev.push(e as AnimalEvent)

  if (a.birth_date) push({ id: `birth-${a.id}`, date: a.birth_date, type: 'birth', title: tr('Рождение'), source: tr('Реестр'), origin: a.origin, motherInv: p.mother?.inv_number, fatherName: p.father?.name })
  if (a.arrival_date) push({ id: `arrival-${a.id}`, date: a.arrival_date, type: 'arrival', title: tr('Поступление на комплекс'), source: tr('Реестр'), origin: a.origin, countryNo: a.origin_country_number })
  for (const i of p.inseminations) push({
    id: `inseminations-${i.id}`, entityId: i.id, date: i.date, type: 'insemination', title: tr('Осеменение'), author: i.technician, role: tr('техник-осеменатор'), source: tr('Журнал осеменений'),
    bull: i.bull?.name ?? i.bull_raw, bullCode: i.bull?.code, sexed: !!i.sexed_semen, method: i.detection_method,
    uziDate: i.ultrasound_date, uziResult: i.ultrasound_result ? UZI_RU[i.ultrasound_result] : null,
  })
  for (const c of p.calvings) push({
    id: `calvings-${c.id}`, date: c.date, type: 'calving', role: tr('оператор'), source: tr('Журнал отёлов'),
    title: tr('Отёл') + ', ' + (SEX_RU[c.calf_sex] ? tr(SEX_RU[c.calf_sex]) : tr('пол не указан')) + (c.calf_weight_kg ? ` ${c.calf_weight_kg} ${tr('кг')}` : ''),
    lactation: c.lactation_number, course: c.ease, calfSex: SEX_RU[c.calf_sex], calfWeight: c.calf_weight_kg,
    calfInv: c.calf?.inv_number, calfId: c.calf_id != null ? String(c.calf_id) : null, note: c.note,
  })
  for (const l of p.lactations) for (const t of l.tests) push({
    id: `milk_tests-${t.id}`, date: t.date, type: 'milk', title: tr('Контрольная дойка: {n} кг', { n: t.milk_kg }), role: tr('оператор'), source: tr('Система доения + лаборатория'),
    milk: t.milk_kg, fat: t.fat_pct, protein: t.protein_pct, scc: t.scc_thousand, dim: t.dim, lactation: l.number,
  })
  for (const t of p.treatments) push({
    id: `treatments-${t.id}`, date: t.date, type: 'treatment', title: tr(t.diagnosis), author: t.veterinarian, role: tr('ветврач'), source: tr('Ветжурнал'),
    diagnosis: t.diagnosis, drug: t.drug, dose: t.dose, route: t.route, courseDays: t.course_days, milkWithdrawalDays: t.milk_withdrawal_days, withdrawalUntil: t.milk_withdrawal_until,
  })
  for (const v of p.vet_events) push({
    id: `vet_events-${v.id}`, date: v.date, type: 'vet', title: tr(v.event), author: v.performed_by, role: tr('ветврач'), source: tr('Ветмероприятия'),
    drug: v.product, series: v.batch, result: v.result,
  })
  for (const m of p.movements) push({
    id: `movements-${m.id}`, date: m.date, type: 'move', title: tr('Перевод: {from} → {to}', { from: m.from_group?.name ?? '—', to: m.to_group?.name ?? '—' }), role: tr('бригадир'), source: tr('Перемещения'),
    fromGroup: m.from_group?.name, toGroup: m.to_group?.name, reason: m.reason,
  })
  if (p.disposal) push({
    id: `disposals-${p.disposal.id}`, date: p.disposal.date, type: 'disposal', title: tr('Выбытие: {kind}', { kind: tr(KIND_RU[p.disposal.kind] ?? p.disposal.kind) }), source: tr('Акт выбытия'),
    kind: KIND_RU[p.disposal.kind], reason: p.disposal.reason, weight: p.disposal.live_weight_kg, act: p.disposal.act_number,
  })
  // журнал изменений: кто и когда внёс запись через систему
  for (const h of p.history ?? []) {
    const e = ev.find(x => x.id === `${h.entity}-${h.entity_id}`)
    if (e && h.action === 'create') { e.author = h.user_name; e.createdAt = h.created_at; e.source = tr('Внесено в системе'); e.local = daysBetween(h.created_at.slice(0, 10), new Date().toISOString().slice(0, 10)) < 1 }
  }
  ev.sort((x, y) => x.date.localeCompare(y.date) || (x.createdAt ? 1 : 0) - (y.createdAt ? 1 : 0))

  const lacts = p.lactations as any[]
  const last = lacts[lacts.length - 1]
  const lastTest = last?.tests?.[last.tests.length - 1]
  const lastIns = (p.inseminations as any[]).slice(-1)[0]
  const inHerd = a.status === 'in_herd'
  const lactating = !!(inHerd && last && !last.end_date)
  const base = toSummary(a)
  return {
    ...base,
    asOf: p.as_of,
    hiddenSections: p.hidden_sections ?? [],
    originCountryNo: a.origin_country_number ?? null, arrival: a.arrival_date ?? null,
    registryGroup: a.group?.name ?? null, registryStatus: a.status, note: a.note ?? null,
    mother: p.mother ? { id: String(p.mother.id), inv: p.mother.inv_number, inzh: p.mother.inzh, name: p.mother.name } : null,
    father: p.father as Bull | null, fatherName: p.father?.name ?? null,
    lactation: lacts.length ? last.number : 0, lactating, lastCalving: (p.calvings as any[]).slice(-1)[0]?.date ?? null,
    dim: lactating ? daysBetween(last.start_date, p.as_of) : null,
    lastMilk: lastTest ? { date: lastTest.date, kg: lastTest.milk_kg, scc: lastTest.scc_thousand } : null,
    pregnant: p.repro_state === 'pregnant', expectedCalving: p.expected_calving_date, withdrawalUntil: p.milk_withdrawal_until,
    lastInsemination: lastIns ? { date: lastIns.date, uziResult: lastIns.ultrasound_result ? UZI_RU[lastIns.ultrasound_result] : null, bull: lastIns.bull?.name ?? null } : null,
    departure: p.disposal ? { date: p.disposal.date, kind: KIND_RU[p.disposal.kind] ?? p.disposal.kind, reason: p.disposal.reason ?? '' } : null,
    events: ev,
    warnings: (p.issues as BIssue[]).map(i => ({ code: i.code, level: LEVEL[i.severity] ?? 'info', text: i.message })),
  }
}

// ------------------------------------------------------------------ стадо
let refCache: Promise<{ groups: BGroup[]; bulls: BBull[] }> | null = null
export function refs() {
  if (!refCache) refCache = Promise.all([http<BGroup[]>('/api/groups'), http<BBull[]>('/api/bulls')]).then(([groups, bulls]) => ({ groups, bulls }))
  return refCache
}

type BMilkMonth = { month: string; tests: number; avg_milk_kg: number | null; avg_scc: number | null; high_scc_share: number | null; lab_tests: number }

export async function herd(): Promise<HerdStats> {
  const [s, r, overview, imp, trend] = await Promise.all([
    http<any>('/api/herd/summary'),
    refs(),
    http<any>('/api/analytics/overview').catch(() => null),
    http<any>('/api/import/last').catch(() => null),
    http<{ months: BMilkMonth[] }>('/api/herd/milk-trend').catch(() => null),
  ])
  // Месяцы совсем без контрольных доек на графике не показываем (как в автономном режиме)
  const milkTrend = (trend?.months ?? []).filter(m => m.tests > 0).map(m => ({
    month: m.month, tests: m.tests, avgMilk: m.avg_milk_kg ?? 0, avgScc: m.avg_scc,
    highSccShare: m.high_scc_share, labTests: m.lab_tests,
  }))
  const groups: GroupStat[] = (s.by_group as any[])
    .map(g => ({ group: g.group_name, category: categoryOf(g.group_name), count: g.total, female: g.females, pregnant: g.pregnant, withWarnings: g.incomplete, withdrawal: 0, avgMilk: null }))
    .sort((x, y) => CAT_ORDER.indexOf(x.category) - CAT_ORDER.indexOf(y.category))
  const importReport = imp ? Object.entries(imp.sheets as Record<string, { rows: number; imported: number; skipped: number }>).map(([sheet, v]) => ({
    sheet, rows: v.rows, linked: v.imported, unlinked: v.skipped, fixed: 0, notes: {} as Record<string, number>,
  })) : []
  if (imp && importReport[0]) importReport[0].notes = { ...(imp.fixes as Record<string, number>) }
  return {
    asOf: s.as_of,
    totals: {
      inHerd: s.total_in_herd,
      female: groups.reduce((n, g) => n + g.female, 0),
      male: groups.reduce((n, g) => n + (g.count - g.female), 0),
      lactating: groups.filter(g => g.category === 'Дойные коровы').reduce((n, g) => n + g.count, 0),
      pregnant: s.repro.pregnant, withdrawal: s.under_milk_withdrawal, incomplete: s.incomplete_animals,
      totalEver: Object.values(s.by_status as Record<string, number>).reduce((n, x) => n + x, 0),
    },
    groups, milkTrend, disposals12m: [], warningCounts: s.issues_by_code,
    importReport,
    unresolved: imp ? ((imp.problems?.['Кличка неоднозначна — нужен номер']?.examples ?? []) as any[]).map(e => ({ sheet: e.sheet, date: '', animal: e.message, what: '', author: '', candidates: [] })) : [],
    importProblems: imp ? Object.entries(imp.problems as Record<string, { count: number; examples: { message: string }[] }>).map(([title, v]) => ({ title, count: v.count, examples: v.examples.slice(0, 5).map(x => x.message) })) : [],
    importFixes: imp?.fixes ?? null,
    restored: imp?.restored_animals ?? null,
    bulls: r.bulls, staff: [],
    groupsRef: r.groups,
    analytics: overview,
  } as HerdStats
}
const CAT_ORDER = ['Телята', 'Ремонтные тёлки', 'Нетели и сухостойные', 'Дойные коровы', 'Госпиталь', 'Карантин', 'Прочее']

export async function incomplete(code?: string | null): Promise<AnimalSummary[]> {
  const r = await http<{ items: { animal: BAnimal; group_name: string | null; issues: BIssue[] }[] }>(`/api/herd/incomplete?limit=200${code ? `&code=${code}` : ''}`)
  return r.items.map(i => toSummary(i.animal, { group: i.group_name, warnings: i.issues.map(x => ({ code: x.code, level: LEVEL[x.severity] ?? 'info', text: x.message })) }))
}

// ------------------------------------------------------------------ задачи по ролям
export interface WLItem { a: AnimalSummary; sub: string; alert?: boolean }
export interface WLData { key: string; title: string; hint: string; icon: string; tone: string; items: WLItem[] }

export async function workLists(role: Role): Promise<WLData[]> {
  const brief = (x: { animal: BAnimal; group_name?: string | null }, extra: Partial<AnimalSummary> = {}) => toSummary(x.animal, { group: x.group_name ?? null, ...extra })
  const withdrawal = async (): Promise<WLData> => {
    const r = await http<any[]>('/api/herd/milk-withdrawal')
    return {
      key: 'wd', title: tr('Молоко — не в общий танк'), hint: tr('Срок ожидания после лечения'), icon: 'drop', tone: 'bg-[#fbe8eb] text-stamp',
      items: r.map(x => ({ a: brief(x, { withdrawalUntil: x.until }), sub: tr('до {date} · {what}', { date: fmtDate(x.until), what: x.drug ?? x.diagnosis }), alert: true })),
    }
  }
  const tasks = async (days: number) => http<any[]>(`/api/herd/tasks?horizon_days=${days}`)
  const taskList = (all: any[], kind: string, key: string, title: string, hint: string, icon: string, tone: string): WLData => ({
    key, title, hint, icon, tone,
    items: all.filter(t => t.kind === kind).sort((x, y) => x.due_date.localeCompare(y.due_date))
      .map(t => ({ a: brief(t), sub: `${t.overdue ? tr('просрочено · ') : ''}${fmtDate(t.due_date)} · ${t.message}`, alert: t.overdue })),
  })
  const mastitis = async (): Promise<WLData> => {
    const r = await http<any>('/api/analytics/mastitis-risk')
    return {
      key: 'mast', title: tr('Риск мастита — доить последними'), hint: tr('Соматика выше {n} тыс. или выше 200 две дойки подряд', { n: r.thresholds?.high ?? 400 }), icon: 'alert', tone: 'bg-[#fdf3dc] text-warn',
      items: (r.items as any[]).filter(x => x.level === 'high').map(x => ({ a: brief(x), sub: x.reason, alert: true })),
    }
  }
  const repeat = async (): Promise<WLData> => {
    const r = await http<any>('/api/analytics/repeat-breeders')
    return {
      key: 'rep', title: tr('3+ неудачных осеменения подряд'), hint: tr('Кандидатов на выбраковку: {n}', { n: r.cull_candidates }), icon: 'calendar', tone: 'bg-[#fdf3dc] text-warn',
      items: (r.items as any[]).map(x => ({ a: brief(x), sub: x.recommendation, alert: x.cull_candidate })),
    }
  }
  const hospital = async (): Promise<WLData> => {
    const { groups } = await refs()
    const g = groups.find(x => x.name.toLowerCase().includes('госпит'))
    const r = g ? await http<{ items: BAnimal[] }>(`/api/animals?group_id=${g.id}&status=in_herd&limit=200`) : { items: [] }
    return { key: 'hosp', title: tr('В госпитале'), hint: tr('Текущая группа «Госпиталь»'), icon: 'hospital', tone: 'bg-[#fbe8eb] text-stamp', items: r.items.map(a => ({ a: toSummary(a), sub: a.breed ?? '' })) }
  }
  switch (role) {
    case 'operator': {
      const t = await tasks(14)
      return Promise.all([withdrawal(), mastitis(), Promise.resolve(taskList(t, 'expected_calving', 'calv', tr('Отёл в ближайшие 14 дней'), tr('Перевести в родильное отделение'), 'baby', 'bg-[#fbe9f1] text-[#d0679a]'))])
    }
    case 'zootech': {
      const t = await tasks(30)
      return Promise.all([
        taskList(t, 'expected_calving', 'calv', tr('Отёл в ближайшие 30 дней'), tr('По осеменению и УЗИ'), 'baby', 'bg-[#fbe9f1] text-[#d0679a]'),
        taskList(t, 'pregnancy_check', 'uzi', tr('Ждут УЗИ на стельность'), tr('После осеменения'), 'scan', 'bg-[#eeeafc] text-[#6a4ce2]'),
        taskList(t, 'dry_off', 'dry', tr('Запуск в сухостой'), tr('За 60 дней до отёла'), 'calendar', 'bg-sky-50 text-sky-600'),
        repeat(),
      ])
    }
    case 'vet': return Promise.all([withdrawal(), mastitis(), hospital(), repeat()])
    default: return []
  }
}

// ------------------------------------------------------------------ запись событий
export async function addEvent(animalId: string, e: NewEvent, opts: { allowRelated?: boolean } = {}): Promise<void> {
  const s = getSession()
  const id = Number(animalId)
  const n = (k: string) => (e[k] === '' || e[k] == null ? null : Number(e[k]))
  const { groups, bulls } = await refs()
  const post = (path: string, body: object) => http(path, { method: 'POST', body: JSON.stringify({ animal_id: id, date: e.date, ...body }) })
  switch (e.type) {
    case 'milk': await post('/api/milk-tests', { milk_kg: n('milk'), fat_pct: n('fat'), protein_pct: n('protein'), scc_thousand: n('scc') }); break
    case 'calving': await post('/api/calvings', {
      lactation_number: n('lactation'), ease: e.course, calf_sex: e.calfSex === 'тёлочка' ? 'female' : e.calfSex === 'бычок' ? 'male' : null,
      calf_weight_kg: n('calfWeight'), calf_inv_number: n('calfInv'), note: e.note || null,
    }); break
    case 'insemination': await post('/api/inseminations', {
      bull_id: bulls.find(b => b.code === e.bullCode)?.id ?? null, bull_raw: e.bullCode ? null : e.bull, sexed_semen: !!e.sexed,
      technician: s?.name, detection_method: e.method, allow_related: !!opts.allowRelated,
    }); break
    case 'uzi': {
      const ref = String(e.refId || '').replace('inseminations-', '')
      if (!ref) throw new Error(tr('Не найдено осеменение для УЗИ'))
      await http(`/api/inseminations/${ref}`, { method: 'PATCH', body: JSON.stringify({ ultrasound_date: e.date, ultrasound_result: e.uziResult === 'стельная' ? 'pregnant' : 'open' }) })
      break
    }
    case 'move': {
      const to = groups.find(g => g.name === e.toGroup)
      const from = groups.find(g => g.name === e.fromGroup)
      if (!to) throw new Error(tr('Группа «{group}» не найдена в справочнике', { group: e.toGroup }))
      await post('/api/movements', { to_group_id: to.id, from_group_id: from?.id ?? null, reason: e.reason || null }); break
    }
    case 'treatment': await post('/api/treatments', {
      diagnosis: e.diagnosis, drug: e.drug, dose: e.dose, route: e.route, course_days: n('courseDays'), milk_withdrawal_days: n('milkWithdrawalDays'), veterinarian: s?.name,
    }); break
    case 'vet': await post('/api/vet-events', { event: e.title, product: e.drug, batch: e.series || null, result: e.result || null, performed_by: s?.name }); break
    case 'disposal': await post('/api/disposals', { kind: KIND_TO(String(e.kind)), reason: e.reason, live_weight_kg: n('weight'), act_number: e.act || null }); break
  }
}

// ------------------------------------------------------------------ подбор быка
export interface BullOption { id?: number; code: string | null; name: string; breed?: string | null; allowed: boolean; recommended: boolean; note: string; risk?: string }
export async function bullOptions(animalId: string): Promise<BullOption[]> {
  const r = await http<any>(`/api/breeding/animals/${encodeURIComponent(animalId)}/bulls`)
  const recCode = r.recommended?.bull?.code
  return (r.options as any[]).map(o => ({
    id: o.bull.id, code: o.bull.code, name: o.bull.name, breed: o.bull.breed, allowed: o.allowed, recommended: o.bull.code === recCode, risk: o.risk,
    note: [o.relation ? tr('родство: {rel}, инбридинг {pct}%', { rel: o.relation_label ?? o.relation, pct: o.inbreeding_pct }) : null, o.conception_rate_pct != null ? tr('стельность {pct}%', { pct: o.conception_rate_pct }) : null,
      o.daughters_milk_diff_kg != null ? tr('дочери {diff} кг', { diff: `${o.daughters_milk_diff_kg > 0 ? '+' : ''}${o.daughters_milk_diff_kg}` }) : null, o.beef_bull ? tr('мясная порода') : null].filter(Boolean).join(' · '),
  }))
}

// ------------------------------------------------------------------ PDF и журнал
export async function openPdf(id: string): Promise<void> {
  const w = window.open('', '_blank')
  const blob = await http<Blob>(`/api/animals/${encodeURIComponent(id)}/passport.pdf`)
  const url = URL.createObjectURL(blob)
  if (w) w.location.href = url
  else location.href = url
}

export async function audit(): Promise<{ id: number; createdAt: string; author: string; role: string; action: string; entity: string; animalId: string | null; changes: Record<string, unknown> }[]> {
  const r = await http<any[]>('/api/audit?limit=200')
  return r.map(x => ({ id: x.id, createdAt: x.created_at, author: x.user_name, role: x.user_role ?? '', action: x.action, entity: x.entity, animalId: x.animal_id != null ? String(x.animal_id) : null, changes: x.changes }))
}
