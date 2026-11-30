import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CheckCircle2, X, AlertTriangle, ChevronRight } from 'lucide-react'
import { api, isMock } from '../lib/api'
import * as backend from '../lib/backend'
import type { BullOption } from '../lib/backend'
import { useSession } from '../lib/session'
import { ROLES, EVENT_META } from '../lib/roles'
import type { AnimalDetail, AnimalSummary, Bull, EventType, NewEvent } from '../lib/types'
import { fmtDate, todayIso } from '../lib/format'
import { DIAGNOSES, DISPOSAL_KINDS, DISPOSAL_REASONS, DRUGS, GROUPS, MOVE_REASONS, VET_ACTIONS } from '../lib/presets'
import SearchBox from '../components/SearchBox'
import { LOCALE, tr } from '../lib/i18n'


/* --------- мелкие контролы для телефона: крупные, без лишнего набора --------- */
function Seg<T extends string>({ value, options, onChange }: { value: T | ''; options: readonly T[]; onChange: (v: T) => void }) {
  return (
    <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(options.length, 3)}, minmax(0,1fr))` }}>
      {options.map(o => (
        <button type="button" key={o} onClick={() => onChange(o)}
          className={`h-12 rounded-xl border text-sm font-semibold transition ${value === o ? 'bg-ink text-white border-ink' : 'bg-white border-line hover:border-sky'}`}>{tr(o)}</button>
      ))}
    </div>
  )
}
function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return <label className="block"><span className="label">{label}</span>{children}{hint && <span className="block text-xs text-ink-3 mt-1">{hint}</span>}</label>
}
function Num(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input type="number" inputMode="decimal" step="any" className="input" {...props} />
}

type F = Record<string, string | boolean>

const DEFAULTS: Partial<Record<EventType, F>> = {
  calving: { course: 'лёгкий', calfSex: '' },
  insemination: { method: 'наблюдение', sexed: false },
  vet: { title: VET_ACTIONS[0].title, drug: VET_ACTIONS[0].method },
  disposal: { kind: 'продажа' },
}

export default function Entry() {
  const { session } = useSession()
  const [params, setParams] = useSearchParams()
  const role = session ? ROLES[session.role] : null
  const types = role?.adds ?? []
  const [type, setType] = useState<EventType | null>((params.get('type') as EventType) || types[0] || null)
  const [animal, setAnimal] = useState<AnimalSummary | null>(null)
  const [detail, setDetail] = useState<AnimalDetail | null>(null)
  const [f, setF] = useState<F>({})
  const [date, setDate] = useState(todayIso())
  // Если на сервере закреплена дата отчётов (AS_OF_DATE), событие позже неё не попадёт в задачи — подставляем её
  const [maxDate, setMaxDate] = useState(todayIso())
  const [fixedAsOf, setFixedAsOf] = useState<string | null>(null)
  useEffect(() => {
    if (isMock) return
    backend.meta().then(m => { if (m.as_of_fixed) { setFixedAsOf(m.as_of); setMaxDate(m.as_of); setDate(d => (d > m.as_of ? m.as_of : d)) } }).catch(() => {})
  }, [])
  const [bulls, setBulls] = useState<Bull[]>([])
  const [bullOpts, setBullOpts] = useState<BullOption[] | null>(null)
  const [groups, setGroups] = useState<string[]>(GROUPS)
  const [related, setRelated] = useState<string | null>(null)
  const [done, setDone] = useState<{ a: AnimalSummary; title: string } | null>(null)
  const [confirm, setConfirm] = useState<string[] | null>(null)
  const [error, setError] = useState('')
  const top = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (isMock) api.getHerd().then(h => setBulls(h.bulls))
    else backend.refs().then(r => { setBulls(r.bulls as Bull[]); setGroups(r.groups.map(g => g.name)) })
  }, [])
  useEffect(() => {
    const id = params.get('a')
    if (!id || animal?.id === id) return
    if (isMock) api.listAnimals().then(l => { const a = l.find(x => x.id === id); if (a) setAnimal(a) })
    else api.getAnimal(id).then(d => setAnimal({ ...d, warnings: d.warnings }))
  }, [params])
  useEffect(() => {
    setDetail(null); setBullOpts(null); setRelated(null)
    if (animal) api.getAnimal(animal.id).then(setDetail)
    if (animal && !isMock && animal.sex === 'female') backend.bullOptions(animal.id).then(setBullOpts).catch(() => setBullOpts(null))
  }, [animal])
  useEffect(() => { if (type) setF({ ...(DEFAULTS[type] || {}) }); setError(''); setConfirm(null) }, [type])

  const set = (k: string, v: string | boolean) => setF(p => ({ ...p, [k]: v }))
  const s = (k: string) => (f[k] as string) ?? ''

  const lastIns = useMemo(() => detail?.events.filter(e => e.type === 'insemination').slice(-1)[0], [detail])

  if (!session || !role) return null
  if (!types.length) return <div className="card p-8 text-center text-ink-3">{tr("Роль «")}{role.label}{tr("» только просматривает данные.")}</div>

  /** Проверки при вводе — те самые ошибки, что нашлись в старых журналах */
  function checks(): string[] {
    const w: string[] = []
    if (date > maxDate) w.push(fixedAsOf ? `${tr('Дата позже даты отчётов')} ${fmtDate(fixedAsOf)}` : tr('Дата в будущем'))
    if (type === 'milk') {
      const kg = Number(s('milk'))
      if (kg === 0) w.push(tr('Удой 0 кг — так было в старых журналах по ошибке. Точно 0?'))
      if (kg > 70) w.push(tr('Удой {n} кг — необычно много. Проверьте.', { n: kg }))
      if (detail?.events.some(e => e.type === 'milk' && e.date.slice(0, 7) === date.slice(0, 7)))
        w.push(tr('В этом месяце контрольная дойка уже записана — не дубль?'))
    }
    if (detail?.events.some(e => e.type === type && e.date === date)) w.push(tr('{event} за {date} уже есть в паспорте — не дубль?', { event: EVENT_META[type!].label, date: fmtDate(date) }))
    if (type === 'calving' && animal?.sex === 'male') w.push(tr('Животное — самец'))
    if (type === 'insemination' && animal?.pregnant) w.push(tr('Корова числится стельной'))
    return w
  }

  function validate(): string {
    if (!animal) return tr('Выберите животное')
    if (!type) return tr('Выберите тип события')
    const req: Partial<Record<EventType, [string, string][]>> = {
      milk: [['milk', 'удой']], calving: [['calfSex', 'пол телёнка']], insemination: [['bull', 'быка']],
      uzi: [['uziResult', 'результат УЗИ']], move: [['toGroup', 'группу']], treatment: [['diagnosis', 'диагноз'], ['drug', 'препарат']],
      vet: [['title', 'мероприятие']], disposal: [['kind', 'вид выбытия'], ['reason', 'причину']],
    }
    for (const [k, name] of req[type] || []) if (!s(k)) return tr('Укажите {what}', { what: tr(name) })
    return ''
  }

  async function submit(force = false, allowRelated = false) {
    const err = validate()
    if (err) { setError(err); return }
    setError('')
    const w = checks()
    if (w.length && !force) { setConfirm(w); return }
    setConfirm(null)
    const ev: NewEvent = { type: type!, date }
    const num = (k: string) => (s(k) === '' ? null : Number(s(k)))
    switch (type) {
      case 'milk': Object.assign(ev, { milk: num('milk'), fat: num('fat'), protein: num('protein'), scc: num('scc') }); break
      case 'calving': Object.assign(ev, { course: s('course'), calfSex: s('calfSex'), calfWeight: num('calfWeight'), calfInv: num('calfInv'), note: s('note') || null, lactation: (animal!.lactation || 0) + 1 }); break
      case 'insemination': {
        const b = bulls.find(x => x.code === s('bull')) ?? bullOpts?.find(x => x.code === s('bull'))
        Object.assign(ev, { bull: b?.name, bullCode: b?.code, method: s('method'), sexed: !!f.sexed }); break
      }
      case 'uzi': Object.assign(ev, { uziResult: s('uziResult'), refId: lastIns?.id }); break
      case 'move': Object.assign(ev, { fromGroup: animal!.group, toGroup: s('toGroup'), reason: s('reason') || null }); break
      case 'treatment': Object.assign(ev, { diagnosis: s('diagnosis'), drug: s('drug'), dose: s('dose'), route: s('route'), courseDays: num('courseDays'), milkWithdrawalDays: num('milkWithdrawalDays') }); break
      case 'vet': Object.assign(ev, { title: s('title'), drug: s('drug'), series: s('series') || null, result: s('result') || null }); break
      case 'disposal': Object.assign(ev, { kind: s('kind'), reason: s('reason'), weight: num('weight'), act: s('act') || null }); break
    }
    try {
      const saved = await api.addEvent(animal!.id, ev, { allowRelated })
      setRelated(null)
      setDone({ a: animal!, title: saved.title })
      setAnimal(null)
      setF({ ...(DEFAULTS[type!] || {}) })
      setParams(type ? { type } : {})
      top.current?.scrollIntoView({ behavior: 'smooth' })
    } catch (e) {
      const x = e as backend.ApiError
      if (x.status === 409) setRelated(x.message)
      else setError(String(x.message))
    }
  }

  const pickDrug = (name: string) => {
    const d = DRUGS.find(x => x.drug === name)
    setF(p => ({ ...p, drug: name, ...(d ? { dose: d.dose, route: d.route, courseDays: String(d.course), milkWithdrawalDays: String(d.wait) } : {}) }))
  }
  const vetAction = VET_ACTIONS.find(v => v.title === s('title'))

  return (
    <div ref={top} className="max-w-2xl mx-auto space-y-4">
      <div>
        <div className="eyebrow">{role.label} · {session.name}</div>
        <h1 className="text-2xl font-extrabold tracking-tight mt-1">{tr("Быстрый ввод события")}</h1>
      </div>

      {done && (
        <div className="card border-ok/40 bg-[#effaf1] p-4 flex items-start gap-3">
          <CheckCircle2 className="text-ok shrink-0 mt-0.5" />
          <div className="flex-1 text-sm">
            <div className="font-semibold">{tr("Записано:")} {done.title}</div>
            <div className="text-ink-2">{done.a.name ?? tr('без клички')} {tr("· инв.")} {done.a.inv} · {session.name}, {new Date().toLocaleTimeString(LOCALE, { hour: '2-digit', minute: '2-digit' })}</div>
            <div className="flex gap-3 mt-2">
              <Link to={`/a/${encodeURIComponent(done.a.id)}`} className="font-semibold text-sky-600">{tr("Открыть паспорт →")}</Link>
              <span className="text-ink-3">{tr("или выберите следующую корову ниже")}</span>
            </div>
          </div>
          <button onClick={() => setDone(null)} className="text-ink-3"><X size={18} /></button>
        </div>
      )}

      {/* 1. тип */}
      <div className="flex gap-2 overflow-x-auto -mx-4 px-4 pb-1">
        {types.map(t => (
          <button key={t} onClick={() => setType(t)}
            className={`shrink-0 h-11 px-4 rounded-xl text-sm font-semibold border transition flex items-center gap-2 ${type === t ? 'text-white border-transparent' : 'bg-white border-line'}`}
            style={type === t ? { background: EVENT_META[t].color } : {}}>
            {type !== t && <span className="w-2 h-2 rounded-full" style={{ background: EVENT_META[t].color }} />}{EVENT_META[t].label}
          </button>
        ))}
      </div>

      <div className="card p-4 sm:p-5 space-y-5">
        {/* 2. животное */}
        <div>
          <span className="label">{tr("Животное")}</span>
          {animal ? (
            <div className="flex items-center gap-3 rounded-xl bg-sky-50 px-4 py-3">
              <span className="font-mono font-bold text-xl">{animal.inv}</span>
              <span className="flex-1 min-w-0">
                <span className="font-semibold block">{animal.name ?? tr('без клички')}</span>
                <span className="text-xs text-ink-3 font-mono block truncate">{animal.inzh} · {animal.group ?? '—'}{animal.lactating ? tr(' · {n}-я лакт.', { n: animal.lactation }) : ''}</span>
              </span>
              <button onClick={() => { setAnimal(null); setParams(type ? { type } : {}) }} className="btn-ghost h-9 px-3">{tr("Сменить")}</button>
            </div>
          ) : (
            <SearchBox big autoFocus onPick={a => { setAnimal(a); setDone(null) }} inHerdOnly placeholder={tr("Инв. № с ошейника, ИНЖ или кличка")} />
          )}
        </div>

        {/* 3. поля */}
        {type && (
          <div className="grid gap-4">
            <Field label={tr("Дата")}><input type="date" className="input" value={date} max={maxDate} onChange={e => setDate(e.target.value)} />
              {fixedAsOf && <span className="block text-xs text-ink-3 mt-1">{tr('Дата отчётов закреплена на')} {fmtDate(fixedAsOf)}</span>}</Field>

            {type === 'milk' && <>
              <Field label={tr("Удой за сутки, кг *")}><Num autoFocus={!!animal} value={s('milk')} onChange={e => set('milk', e.target.value)} placeholder={tr("например 28,4")} /></Field>
              <details className="rounded-xl border border-line px-4 py-2">
                <summary className="text-sm font-semibold text-ink-2 cursor-pointer py-1">{tr("Лаборатория: жир, белок, SCC (необязательно)")}</summary>
                <div className="grid grid-cols-3 gap-3 pt-3 pb-1">
                  <Field label={tr("Жир, %")}><Num value={s('fat')} onChange={e => set('fat', e.target.value)} /></Field>
                  <Field label={tr("Белок, %")}><Num value={s('protein')} onChange={e => set('protein', e.target.value)} /></Field>
                  <Field label={tr("SCC, тыс")}><Num value={s('scc')} onChange={e => set('scc', e.target.value)} /></Field>
                </div>
              </details>
            </>}

            {type === 'calving' && <>
              <Field label={tr("Пол телёнка *")}><Seg value={s('calfSex')} options={['тёлочка', 'бычок'] as const} onChange={v => set('calfSex', v)} /></Field>
              <Field label={tr("Ход отёла")}><Seg value={s('course')} options={['лёгкий', 'с помощью', 'тяжёлый'] as const} onChange={v => set('course', v)} /></Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label={tr("Вес телёнка, кг")}><Num value={s('calfWeight')} onChange={e => set('calfWeight', e.target.value)} /></Field>
                <Field label={tr("Инв. № телёнка")}><Num inputMode="numeric" value={s('calfInv')} onChange={e => set('calfInv', e.target.value)} /></Field>
              </div>
              <Field label={tr("Отметки")}>
                <div className="flex flex-wrap gap-2">
                  {['двойня', 'задерж. последа', 'телёнок не выжил'].map(n => {
                    const on = s('note').split(', ').includes(n)
                    return <button type="button" key={n} onClick={() => set('note', (on ? s('note').split(', ').filter(x => x && x !== n) : [...s('note').split(', ').filter(Boolean), n]).join(', '))}
                      className={`chip border h-9 px-3 ${on ? 'bg-ink text-white border-ink' : 'border-line'}`}>{tr(n)}</button>
                  })}
                </div>
              </Field>
            </>}

            {type === 'insemination' && <>
              {bullOpts ? (
                <Field label={tr("Бык * — подбор без родства")}>
                  <div className="grid gap-2">
                    {bullOpts.map(b => (
                      <button type="button" key={b.code ?? b.name} onClick={() => set('bull', b.code ?? '')}
                        className={`text-left rounded-xl border px-4 py-2.5 transition ${s('bull') === b.code ? 'border-ink ring-2 ring-ink' : b.allowed ? 'border-line bg-white' : 'border-stamp/40 bg-[#fbe8eb]'}`}>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-semibold">{b.name}</span><span className="font-mono text-xs text-ink-3">{b.code}</span>
                          {b.recommended && <span className="chip bg-[#e3f5e7] text-ok">{tr("рекомендуется")}</span>}
                          {!b.allowed && <span className="chip bg-stamp text-white">{tr("родство — нельзя")}</span>}
                          {b.allowed && b.risk === 'caution' && <span className="chip bg-[#fdf3dc] text-warn">{tr("осторожно")}</span>}
                        </div>
                        <div className="text-xs text-ink-3 mt-0.5">{b.note}</div>
                      </button>
                    ))}
                  </div>
                </Field>
              ) : (
              <Field label={tr("Бык *")}>
                <select className="input" value={s('bull')} onChange={e => set('bull', e.target.value)}>
                  <option value="">{tr("— выберите —")}</option>
                  {bulls.map(b => <option key={b.code!} value={b.code!}>{b.name} · {b.code} · {b.breed}</option>)}
                </select>
              </Field>)}
              <Field label={tr("Как выявили охоту")}><Seg value={s('method')} options={['наблюдение', 'синхронизация'] as const} onChange={v => set('method', v)} /></Field>
              <label className="flex items-center gap-3 text-sm font-medium"><input type="checkbox" className="w-5 h-5 accent-[#00aeef]" checked={!!f.sexed} onChange={e => set('sexed', e.target.checked)} />{tr("Семя с заданным полом")}</label>
            </>}

            {type === 'uzi' && <>
              <div className="text-sm rounded-xl bg-paper px-4 py-3">
                {lastIns ? <>{tr("Последнее осеменение:")} <b>{fmtDate(lastIns.date)}</b>{tr(", бык")} {String(lastIns.bull ?? '—')}{lastIns.uziResult ? <> {tr("· уже есть УЗИ:")} {String(lastIns.uziResult)}</> : null}</> : animal ? tr('Осеменений не найдено') : tr('Выберите животное')}
              </div>
              <Field label={tr("Результат *")}><Seg value={s('uziResult')} options={['стельная', 'яловая'] as const} onChange={v => set('uziResult', v)} /></Field>
            </>}

            {type === 'move' && <>
              <div className="text-sm text-ink-2">{tr("Сейчас:")} <b>{animal?.group ?? '—'}</b></div>
              <Field label={tr("Куда *")}>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {groups.filter(g => g !== animal?.group).map(g => (
                    <button type="button" key={g} onClick={() => set('toGroup', g)}
                      className={`h-11 rounded-xl border text-sm font-semibold px-2 ${s('toGroup') === g ? 'bg-ink text-white border-ink' : 'bg-white border-line'}`}>{g}</button>
                  ))}
                </div>
              </Field>
              <Field label={tr("Основание")}>
                <select className="input" value={s('reason')} onChange={e => set('reason', e.target.value)}>
                  <option value="">—</option>{MOVE_REASONS.map(r => <option key={r} value={r}>{tr(r)}</option>)}
                </select>
              </Field>
            </>}

            {type === 'treatment' && <>
              <Field label={tr("Диагноз *")}>
                <div className="flex flex-wrap gap-2 mb-2">
                  {DIAGNOSES.map(d => (
                    <button type="button" key={d.name} onClick={() => { set('diagnosis', d.name); pickDrug(d.drug) }}
                      className={`chip border h-9 px-3 ${s('diagnosis') === d.name ? 'bg-ink text-white border-ink' : 'border-line'}`}>{tr(d.name)}</button>
                  ))}
                </div>
                <input className="input" value={s('diagnosis')} onChange={e => set('diagnosis', e.target.value)} placeholder={tr("или впишите свой")} />
              </Field>
              <Field label={tr("Препарат *")} hint={tr("Доза, курс и срок ожидания подставляются из схемы")}>
                <select className="input" value={s('drug')} onChange={e => pickDrug(e.target.value)}>
                  <option value="">{tr("— выберите —")}</option>{DRUGS.map(d => <option key={d.drug} value={d.drug}>{tr(d.drug)}</option>)}
                </select>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label={tr("Доза")}><input className="input" value={s('dose')} onChange={e => set('dose', e.target.value)} /></Field>
                <Field label={tr("Способ")}><input className="input" value={s('route')} onChange={e => set('route', e.target.value)} /></Field>
                <Field label={tr("Курс, дн.")}><Num value={s('courseDays')} onChange={e => set('courseDays', e.target.value)} /></Field>
                <Field label={tr("Ожидание по молоку, дн.")}><Num value={s('milkWithdrawalDays')} onChange={e => set('milkWithdrawalDays', e.target.value)} /></Field>
              </div>
              {Number(s('milkWithdrawalDays')) > 0 && (
                <div className="rounded-xl bg-[#fbe8eb] text-stamp text-sm font-semibold px-4 py-3">
                  {tr("Молоко этой коровы не сдавать в общий танк")} {Number(s('courseDays') || 0) + Number(s('milkWithdrawalDays'))} {tr("дн. — оператор увидит предупреждение")}
                </div>
              )}
            </>}

            {type === 'vet' && <>
              <Field label={tr("Мероприятие *")}>
                <select className="input" value={s('title')} onChange={e => { const v = VET_ACTIONS.find(x => x.title === e.target.value); setF(p => ({ ...p, title: e.target.value, drug: v?.method ?? '', result: '' })) }}>
                  {VET_ACTIONS.map(v => <option key={v.title} value={v.title}>{tr(v.title)}</option>)}
                </select>
              </Field>
              <div className="grid grid-cols-[1fr_120px] gap-3">
                <Field label={tr("Препарат / метод")}><input className="input" value={s('drug')} onChange={e => set('drug', e.target.value)} /></Field>
                <Field label={tr("Серия")}><input className="input" value={s('series')} onChange={e => set('series', e.target.value)} /></Field>
              </div>
              {vetAction?.isTest && <Field label={tr("Результат")}><Seg value={s('result')} options={['отрицательно', 'положительно'] as const} onChange={v => set('result', v)} /></Field>}
            </>}

            {type === 'disposal' && <>
              <Field label={tr("Вид выбытия *")}>
                <select className="input" value={s('kind')} onChange={e => set('kind', e.target.value)}>{DISPOSAL_KINDS.map(k => <option key={k} value={k}>{tr(k)}</option>)}</select>
              </Field>
              <Field label={tr("Причина *")}>
                <input className="input" list="reasons" value={s('reason')} onChange={e => set('reason', e.target.value)} />
                <datalist id="reasons">{DISPOSAL_REASONS.map(r => <option key={r} value={r} />)}</datalist>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label={tr("Живой вес, кг")}><Num value={s('weight')} onChange={e => set('weight', e.target.value)} /></Field>
                <Field label={tr("Акт №")}><input className="input" value={s('act')} onChange={e => set('act', e.target.value)} /></Field>
              </div>
            </>}
          </div>
        )}

        {error && <div className="text-sm font-semibold text-stamp">{error}</div>}

        {related && (
          <div className="rounded-xl border-2 border-stamp/60 bg-[#fbe8eb] p-4">
            <div className="font-semibold text-stamp flex items-center gap-2"><AlertTriangle size={18} />{tr("Сервер остановил осеменение")}</div>
            <p className="text-sm mt-1">{related}</p>
            <div className="flex gap-2 mt-3 flex-wrap">
              <button className="btn-ghost" onClick={() => setRelated(null)}>{tr("Выбрать другого быка")}</button>
              <button className="btn bg-stamp text-white" onClick={() => submit(true, true)}>{tr("Осознанно провести")}</button>
            </div>
          </div>
        )}

        {confirm && (
          <div className="rounded-xl border-2 border-warn/50 bg-[#fdf6e6] p-4">
            <div className="font-semibold flex items-center gap-2 text-warn"><AlertTriangle size={18} />{tr("Проверьте перед записью")}</div>
            <ul className="text-sm mt-2 space-y-1 list-disc pl-5">{confirm.map(c => <li key={c}>{c}</li>)}</ul>
            <div className="flex gap-2 mt-3">
              <button className="btn-primary" onClick={() => submit(true)}>{tr("Всё верно, записать")}</button>
              <button className="btn-ghost" onClick={() => setConfirm(null)}>{tr("Исправить")}</button>
            </div>
          </div>
        )}

        {!confirm && !related && (
          <button className="btn-sky w-full h-14 text-base" onClick={() => submit()} disabled={!animal}>
            {tr("Записать")}{type ? `: ${EVENT_META[type].label.toLowerCase()}` : ''}<ChevronRight size={20} />
          </button>
        )}
        <p className="text-xs text-ink-3 text-center">{tr("Запись подписывается автоматически:")} {session.name}, {role.label.toLowerCase()}{tr(", время внесения")}</p>
      </div>
    </div>
  )
}
