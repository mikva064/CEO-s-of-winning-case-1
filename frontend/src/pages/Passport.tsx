import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { FileDown, Plus, Droplets, Baby, ArrowLeft, Users } from 'lucide-react'
import { api, seriousWarnings } from '../lib/api'
import { useSession } from '../lib/session'
import type { AnimalDetail } from '../lib/types'
import { age, fmtDate } from '../lib/format'
import { Loading, Mrz, Section, WarningList } from '../components/ui'
import Timeline from '../components/Timeline'
import MilkChart from '../components/MilkChart'
import { tr } from '../lib/i18n'


function Fact({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-ink-3 font-semibold">{k}</div>
      <div className="font-semibold mt-0.5 break-words">{children ?? '—'}</div>
    </div>
  )
}

export function CowPortrait({ a, size = 'lg' }: { a: Pick<AnimalDetail, 'status' | 'inHerd' | 'sex'>; size?: 'lg' | 'sm' }) {
  return (
    <div className={`relative bg-sky rounded-2xl grid place-items-center ${size === 'lg' ? 'w-full aspect-[4/5] max-w-[220px]' : 'w-24 h-28'}`}>
      <svg viewBox="0 0 64 64" className="w-3/4">
        <path d="M14 18c4 0 6 3 8 5h20c2-2 4-5 8-5-1 5-3 8-6 9v13c0 8-5 12-12 12s-12-4-12-12V27c-3-1-5-4-6-9z" fill="#fff" />
        <path d="M32 23h10c2 3 2 9 0 14H32z" fill="#0f2440" />
        <circle cx="27" cy="33" r="2.4" fill="#0f2440" /><circle cx="37" cy="33" r="2.4" fill="#fff" />
        <ellipse cx="32" cy="44" rx="8" ry="5" fill="#cdeefb" />
        <rect x="11" y="24" width="6" height="7" rx="1.5" fill="#ffc72c" />
        {a.sex === 'male' && <path d="M22 18c-1-4 1-7 3-8M42 18c1-4-1-7-3-8" stroke="#dfe5ec" strokeWidth="3" fill="none" strokeLinecap="round" />}
      </svg>
      <div className={`absolute -bottom-4 -right-4 stamp-round grid place-items-center bg-white font-extrabold uppercase tracking-wide text-center leading-none rotate-[-14deg]
        ${size === 'lg' ? 'w-24 h-24 text-sm' : 'w-14 h-14 text-[9px]'} ${a.inHerd ? 'text-stamp' : 'text-ink-2'}`}>
        <span className="px-2">{a.status}</span>
      </div>
    </div>
  )
}

export default function Passport() {
  const { id = '' } = useParams()
  const [a, setA] = useState<AnimalDetail | null>(null)
  const [asOf, setAsOf] = useState('2026-10-31')
  const [err, setErr] = useState('')
  const [pdfBusy, setPdfBusy] = useState(false)
  const { can, session } = useSession()

  useEffect(() => {
    setA(null); setErr('')
    api.getAnimal(id).then(d => { setA(d); const x = (d as { asOf?: string }).asOf; if (x) setAsOf(x) }).catch(e => setErr(String(e.message || e)))
    api.getHerd().then(h => setAsOf(h.asOf)).catch(() => {})
  }, [id])

  if (err) return <div className="card p-8 text-center"><p className="font-semibold">{err}</p><Link to="/search" className="btn-ghost mt-4">{tr("К поиску")}</Link></div>
  if (!a) return <Loading />

  const serious = seriousWarnings(a.warnings)
  const calves = a.events.filter(e => e.type === 'calving' && e.calfInv && !e.duplicate)
  const canAddAny = session && ['milk', 'calving', 'insemination', 'uzi', 'move', 'treatment', 'vet', 'disposal'].some(t => can(t as never))
  const openPdf = async () => {
    setPdfBusy(true)
    try { await api.openPassportPdf(a.id) } catch (e) { alert(tr('PDF не получен: {error}', { error: (e as Error).message })) } finally { setPdfBusy(false) }
  }

  return (
    <div className="space-y-5">
      <button onClick={() => history.back()} className="text-sm text-ink-3 hover:text-ink inline-flex items-center gap-1"><ArrowLeft size={16} />{tr("Назад")}</button>

      {/* ------- шапка паспорта ------- */}
      <section className="card overflow-hidden">
        <div className="guilloche p-5 sm:p-7 grid sm:grid-cols-[200px_1fr] gap-6 sm:gap-8">
          <div className="flex sm:block gap-4 items-start">
            <CowPortrait a={a} />
          </div>
          <div className="min-w-0">
            <div className="eyebrow">{tr("Цифровой паспорт животного")}</div>
            <div className="flex flex-wrap items-end gap-x-4 gap-y-1 mt-1">
              <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight">{a.name ?? tr("Без клички")}</h1>
              <span className="text-2xl font-mono font-bold text-ink-2">{tr("инв. №")} {a.inv ?? '—'}</span>
            </div>
            <div className="font-mono text-ink-2 mt-1">{tr("ИНЖ")} {a.inzh ?? <span className="text-stamp">{tr("не указан")}</span>}
              {a.inzhRaw && <span className="text-xs text-ink-3"> {tr("(в реестре: «")}{a.inzhRaw}»)</span>}
            </div>

            <div className="flex flex-wrap gap-2 mt-3">
              {a.withdrawalUntil && <span className="chip bg-stamp text-white"><Droplets size={13} />{tr("Молоко не сдавать до")} {fmtDate(a.withdrawalUntil)} · {a.withdrawalDrug}</span>}
              {a.pregnant && <span className="chip bg-[#eeeafc] text-[#6a4ce2]"><Baby size={13} />{tr("Стельная · отёл ≈")} {fmtDate(a.expectedCalving)}</span>}
              {a.lactating && <span className="chip bg-sky-50 text-sky-600">{a.lactation}{tr("-я лактация ·")} {a.dim} {tr("дн.")}</span>}
              {a.restored && <span className="chip bg-[#fdf3dc] text-warn">{tr("Нет в реестре — восстановлено")}</span>}
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-x-5 gap-y-4 mt-5">
              <Fact k={tr("Пол")}>{a.sex === 'female' ? tr("Самка") : tr("Самец")}</Fact>
              <Fact k={tr("Порода")}>{a.breed}</Fact>
              <Fact k={tr("Дата рождения")}>{fmtDate(a.birth)}<span className="block text-xs text-ink-3 font-normal">{age(a.birth, a.departure?.date ?? asOf)}</span></Fact>
              <Fact k={tr("Группа")}>{a.group ?? (a.inHerd ? '—' : tr("выбыла"))}</Fact>
              <Fact k={tr("Происхождение")}>{a.origin}{a.originCountryNo && <span className="block text-xs font-mono text-ink-3 font-normal">{a.originCountryNo}</span>}</Fact>
              <Fact k={tr("Мать")}>
                {a.mother
                  ? <Link className="text-sky-600 hover:underline" to={`/a/${encodeURIComponent(a.mother.id)}`}>{a.mother.name ?? tr("без клички")} {tr("· инв.")} {a.mother.inv}</Link>
                  : <span className="text-ink-3 font-normal">{a.origin?.startsWith('импорт') ? tr("импорт — нет данных") : tr("не указана")}</span>}
              </Fact>
              <Fact k={tr("Отец")}>
                {a.father ? <>{a.father.name}<span className="block text-xs font-mono text-ink-3 font-normal">{[a.father.code, a.father.supplier].filter(Boolean).join(' · ')}</span></> : <span className="text-ink-3 font-normal">{a.origin?.startsWith('импорт') ? tr("импорт — нет данных") : tr("не указан")}</span>}
              </Fact>
              <Fact k={a.inHerd ? tr('Поступление') : tr('Выбытие')}>
                {a.inHerd ? fmtDate(a.arrival ?? a.birth) : <>{fmtDate(a.departure?.date)}<span className="block text-xs text-ink-3 font-normal">{a.departure?.kind}: {a.departure?.reason}</span></>}
              </Fact>
            </div>

            <div className="flex flex-wrap gap-2 mt-6 no-print">
              {canAddAny && a.inHerd && <Link to={`/entry?a=${encodeURIComponent(a.id)}`} className="btn-sky"><Plus size={18} />{tr("Внести событие")}</Link>}
              <button onClick={openPdf} disabled={pdfBusy} className="btn-primary"><FileDown size={18} />{pdfBusy ? tr("Формирую PDF…") : tr("Скачать паспорт PDF")}</button>
            </div>
          </div>
        </div>
        <Mrz inzh={a.inzh} inv={a.inv} />
      </section>

      {/* ------- пропуски ------- */}
      <section className={`card p-5 ${serious.length ? 'border-stamp/40' : ''}`}>
        <div className="flex items-center justify-between gap-3 mb-1">
          <h2 className="font-bold text-lg">{tr("Пропуски и противоречия")}</h2>
          {serious.length > 0
            ? <span className="stamp px-3 py-1 text-sm font-bold uppercase tracking-wide">{tr("требует внимания:")} {serious.length}</span>
            : <span className="chip bg-[#e3f5e7] text-ok">{tr("история полная")}</span>}
        </div>
        <WarningList warnings={a.warnings} />
      </section>

      <div className="grid lg:grid-cols-[1.25fr_1fr] gap-5 items-start">
        <Section eyebrow={tr("История")} title={tr("Таймлайн: от рождения до сегодня")}>
          <Timeline events={a.events} hiddenSections={a.hiddenSections} />
        </Section>
        <div className="space-y-5 lg:sticky lg:top-20">
          {a.sex === 'female' && (
            <Section eyebrow={tr("Продуктивность")} title={tr("Удои по лактациям")}>
              <MilkChart events={a.events} />
            </Section>
          )}
          {calves.length > 0 && (
            <Section eyebrow={tr("Потомство")} title={<span className="inline-flex items-center gap-2"><Users size={18} />{tr("Телята:")} {calves.length}</span>}>
              <ul className="border-t border-line">
                {calves.map(c => (
                  <li key={c.id} className="px-5 py-2.5 border-b border-line last:border-0 flex items-center justify-between text-sm">
                    <span><span className="font-mono text-ink-3 mr-2">{fmtDate(c.date)}</span>{String(c.calfSex ?? '—')}{c.calfWeight ? tr(', {n} кг', { n: c.calfWeight }) : ''}</span>
                    {c.calfId ? <Link to={`/a/${encodeURIComponent(String(c.calfId))}`} className="text-sky-600 font-semibold hover:underline">{tr("инв.")} {String(c.calfInv)} →</Link> : <span className="text-ink-3">{tr("инв.")} {String(c.calfInv)}</span>}
                  </li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      </div>
    </div>
  )
}
