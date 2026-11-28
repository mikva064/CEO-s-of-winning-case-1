import { Link } from 'react-router-dom'
import { AlertOctagon, AlertTriangle, Info, CircleAlert, Droplets, Baby } from 'lucide-react'
import type { AnimalSummary, Warning, WarningLevel } from '../lib/types'
import { LEVEL_ORDER } from '../lib/api'
import { fmtDate } from '../lib/format'
import { LANG, setLang, tr } from '../lib/i18n'


export const LEVEL: Record<WarningLevel, { label: string; cls: string; Icon: typeof Info }> = {
  critical: { label: tr("Критично"), cls: 'bg-stamp text-white', Icon: AlertOctagon },
  high: { label: tr("Пропуск"), cls: 'bg-[#fbe8eb] text-stamp', Icon: AlertTriangle },
  medium: { label: tr("Проверить"), cls: 'bg-[#fdf3dc] text-warn', Icon: CircleAlert },
  info: { label: tr("Справка"), cls: 'bg-paper-2 text-ink-2', Icon: Info },
}

export function WarningItem({ w }: { w: Warning }) {
  const L = LEVEL[w.level]
  return (
    <li className="flex items-start gap-3 py-2.5">
      <span className={`chip shrink-0 ${L.cls}`}><L.Icon size={13} />{L.label}</span>
      <span className="text-sm leading-snug pt-0.5">{w.text}</span>
    </li>
  )
}

export function WarningList({ warnings, showInfo = true }: { warnings: Warning[]; showInfo?: boolean }) {
  const list = [...warnings].filter(w => showInfo || w.level !== 'info').sort((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level])
  if (!list.length) return <p className="text-sm text-ok font-medium py-2">{tr("Пропусков и противоречий не найдено")}</p>
  return <ul className="divide-y divide-line">{list.map((w, i) => <WarningItem key={i} w={w} />)}</ul>
}

export function StatusBadge({ a }: { a: Pick<AnimalSummary, 'status' | 'inHerd'> }) {
  return (
    <span className={`chip ${a.inHerd ? 'bg-[#e3f5e7] text-ok' : 'bg-paper-2 text-ink-3'}`}>{a.status}</span>
  )
}

export function AnimalRow({ a, right, sub }: { a: AnimalSummary; right?: React.ReactNode; sub?: React.ReactNode }) {
  const serious = a.warnings.filter(w => w.level !== 'info')
  return (
    <Link to={`/a/${encodeURIComponent(a.id)}`}
      className="flex items-center gap-3 px-4 py-3 hover:bg-paper transition border-b border-line last:border-0">
      <div className="w-14 shrink-0 text-center">
        <div className="font-mono font-bold text-lg leading-none">{a.inv ?? '—'}</div>
        <div className="text-[10px] uppercase tracking-wide text-ink-3 mt-1">{tr("инв. №")}</div>
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-semibold truncate">{a.name ?? <span className="text-ink-3 font-normal">{tr("без клички")}</span>}</span>
          {!a.inHerd && <StatusBadge a={a} />}
          {a.withdrawalUntil && <span className="chip bg-[#fbe8eb] text-stamp"><Droplets size={12} />{tr("молоко до")} {fmtDate(a.withdrawalUntil).slice(0, 5)}</span>}
          {a.pregnant && <span className="chip bg-[#eeeafc] text-[#6a4ce2]"><Baby size={12} />{tr("стельная")}</span>}
        </div>
        <div className="text-xs text-ink-3 mt-0.5 truncate">
          <span className="font-mono">{a.inzh ?? a.inzhRaw ?? tr("ИНЖ нет")}</span>
          {a.group && <> · {a.group}</>}
          {sub && <> · {sub}</>}
        </div>
      </div>
      {right ?? (serious.length > 0 && (
        <span className="chip bg-[#fbe8eb] text-stamp shrink-0"><AlertTriangle size={12} />{serious.length}</span>
      ))}
    </Link>
  )
}

export function Section({ title, eyebrow, action, children, className = '' }:
  { title: React.ReactNode; eyebrow?: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={`card overflow-hidden ${className}`}>
      <header className="flex items-end justify-between gap-3 px-5 pt-4 pb-3">
        <div>
          {eyebrow && <div className="eyebrow mb-1">{eyebrow}</div>}
          <h2 className="font-bold text-lg leading-tight">{title}</h2>
        </div>
        {action}
      </header>
      {children}
    </section>
  )
}

export function Stat({ label, value, hint, tone = 'ink' }: { label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: 'ink' | 'stamp' | 'sky' | 'ok' }) {
  const c = { ink: 'text-ink', stamp: 'text-stamp', sky: 'text-sky-600', ok: 'text-ok' }[tone]
  return (
    <div className="card p-4">
      <div className="text-xs font-semibold text-ink-3">{label}</div>
      <div className={`text-3xl font-extrabold tracking-tight mt-1 ${c}`}>{value}</div>
      {hint && <div className="text-xs text-ink-3 mt-1">{hint}</div>}
    </div>
  )
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="px-5 py-8 text-center text-sm text-ink-3">{children}</div>
}

export function Loading() {
  return <div className="p-10 text-center text-ink-3 text-sm">{tr("Загрузка…")}</div>
}

export function Mrz({ inzh, inv }: { inzh: string | null; inv: number | null }) {
  const fill = ' <'.repeat(40)
  return (
    <div className="bg-sky-50 px-5 py-3 text-[13px] sm:text-sm leading-7">
      <div className="mrz">{tr("ИНЖ")} {inzh ?? '—————————'}{fill}</div>
      <div className="mrz">{tr("ИНВ. №")} {inv ?? '—'}{fill}</div>
    </div>
  )
}

export function LangSwitch({ dark = false }: { dark?: boolean }) {
  const base = dark ? 'text-white/60 hover:text-white' : 'text-ink-3 hover:text-ink'
  const on = dark ? 'bg-white/15 text-white' : 'bg-ink text-white'
  return (
    <div className={`inline-flex rounded-lg p-0.5 text-[11px] font-bold ${dark ? 'bg-white/5' : 'bg-paper'}`} role="group" aria-label="Язык / Тіл">
      {([['ru', 'RU'], ['kk', 'ҚАЗ']] as const).map(([code, label]) => (
        <button key={code} type="button" onClick={() => code !== LANG && setLang(code)}
          className={`px-2 h-7 rounded-md transition ${LANG === code ? on : base}`}>{label}</button>
      ))}
    </div>
  )
}
