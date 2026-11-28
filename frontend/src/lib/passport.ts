import type { AnimalDetail, AnimalEvent } from './types'
import { addDays } from './format'
import { VET_ACTIONS } from './presets'

/** Сводка ветеринарного благополучия для PDF и страницы проверки по QR */
export function vetStatus(a: AnimalDetail, asOf: string) {
  const vets = a.events.filter(e => e.type === 'vet')
  const rows = VET_ACTIONS.map(v => {
    const last = vets.filter(e => e.title === v.title).slice(-1)[0] as AnimalEvent | undefined
    const due = last ? addDays(last.date, v.isTest ? 365 : 365) : null
    return {
      title: v.title, isTest: v.isTest, last: last?.date ?? null,
      result: (last?.result as string | undefined) ?? (last ? (v.isTest ? '—' : 'проведена') : null),
      series: (last?.series as string | undefined) ?? null,
      overdue: !last || (due !== null && due < asOf),
    }
  })
  const positive = vets.filter(e => e.result === 'положительно')
  const treatments12m = a.events.filter(e => e.type === 'treatment' && e.date >= addDays(asOf, -365))
  return { rows, positive, treatments12m }
}

export function verifyUrl(id: string) {
  return `${window.location.origin}/verify/${encodeURIComponent(id)}`
}
