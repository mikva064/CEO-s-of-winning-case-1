// Единая модель данных паспорта. Тот же контракт описан для бэкенда в API.md.

export type Role = 'zootech' | 'vet' | 'operator' | 'manager'

export type EventType =
  | 'birth' | 'arrival' | 'move' | 'insemination' | 'uzi' | 'calving'
  | 'milk' | 'treatment' | 'vet' | 'disposal'

export type WarningLevel = 'critical' | 'high' | 'medium' | 'info'

export interface Warning {
  code: string
  level: WarningLevel
  text: string
  month?: string
  refId?: string
  test?: string
}

export interface AnimalRef { id: string; inv: number | null; inzh: string | null; name: string | null }

export interface Bull { code: string | null; name: string; breed?: string | null; supplier?: string | null; country?: string | null }

export interface Departure { date: string; kind: string; reason: string; weight?: number | null; act?: string | null }

export interface AnimalSummary {
  id: string
  inv: number | null
  inzh: string | null
  inzhRaw: string | null
  name: string | null
  sex: 'female' | 'male'
  breed: string | null
  birth: string | null
  origin: string | null
  group: string | null
  category: string | null
  status: string
  inHerd: boolean
  lactation: number
  lactating: boolean
  dim: number | null
  lastCalving: string | null
  lastMilk: { date: string; kg: number; scc?: number | null } | null
  pregnant: boolean
  expectedCalving: string | null
  withdrawalUntil: string | null
  withdrawalDrug?: string | null
  inseminationsSinceCalving: number
  lastInsemination: { date: string; uziResult: string | null; bull: string | null } | null
  mother: AnimalRef | null
  fatherName: string | null
  departure: Departure | null
  restored?: boolean
  warnings: Warning[]
}

export interface AnimalEvent {
  id: string
  date: string
  type: EventType
  title: string
  author?: string | null
  role?: string | null
  source?: string | null
  createdAt?: string        // для событий, внесённых в системе
  local?: boolean           // внесено в прототипе (ещё не на сервере)
  duplicate?: boolean
  inferred?: boolean
  [k: string]: unknown
}

export interface AnimalDetail extends Omit<AnimalSummary, 'warnings'> {
  /** Журналы, которые сервер скрыл для роли (inseminations, vet_events) */
  hiddenSections?: string[]
  originCountryNo: string | null
  arrival: string | null
  registryGroup: string | null
  registryStatus: string | null
  note: string | null
  father: Bull | null
  events: AnimalEvent[]
  warnings: Warning[]
}

export interface GroupStat {
  group: string; category: string; count: number; female: number; pregnant: number
  withWarnings: number; withdrawal: number; avgMilk: number | null
}

export interface ImportRow { sheet: string; rows: number; linked: number; unlinked: number; fixed: number; notes: Record<string, number> }

export interface Staff { name: string; role: Role; title: string }

export interface HerdStats {
  asOf: string
  totals: { inHerd: number; female: number; male: number; lactating: number; pregnant: number; withdrawal: number; incomplete: number; totalEver: number }
  groups: GroupStat[]
  milkTrend: { month: string; tests: number; avgMilk: number; avgScc: number | null; highSccShare: number | null; labTests: number }[]
  disposals12m: { kind: string; reason: string; count: number }[]
  warningCounts: Record<string, number>
  importReport: ImportRow[]
  unresolved: { sheet: string; date: string; animal: string; what: string; author: string; candidates: { id: string; inv: number; group: string | null }[] }[]
  bulls: Bull[]
  staff: Staff[]
  // есть только при работе с бэкендом
  importProblems?: { title: string; count: number; examples: string[] }[]
  importFixes?: Record<string, number> | null
  restored?: number | null
  groupsRef?: { id: number; name: string }[]
  analytics?: {
    reproduction: { rate_pct: number; heifers_rate_pct: number; cows_rate_pct: number; inseminations_per_pregnancy: number; days_open_median: number; missed_heat_pct: number }
    repeat_breeders: number; cull_candidates: number; mastitis_high: number; mastitis_medium: number
    insights: { code: string; severity: string; text: string }[]
  } | null
}

/** То, что отправляет форма быстрого ввода */
export interface NewEvent {
  type: EventType
  date: string
  [k: string]: unknown
}
