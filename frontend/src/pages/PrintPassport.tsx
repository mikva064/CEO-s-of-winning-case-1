import { useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import QRCode from 'qrcode'
import { Printer } from 'lucide-react'
import { api, seriousWarnings } from '../lib/api'
import type { AnimalDetail } from '../lib/types'
import { age, fmtDate, todayIso } from '../lib/format'
import { vetStatus, verifyUrl } from '../lib/passport'
import { buildLactations } from '../components/MilkChart'
import { Mrz } from '../components/ui'
import { tr } from '../lib/i18n'


function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <tr><td className="py-1 pr-4 text-ink-3 align-top whitespace-nowrap">{k}</td><td className="py-1 font-semibold">{v ?? '—'}</td></tr>
}
function H({ children }: { children: React.ReactNode }) {
  return <h2 className="text-[11px] font-bold uppercase tracking-[.14em] text-sky-600 border-b-2 border-ink pb-1 mb-2 mt-5">{children}</h2>
}

/** Печатная форма паспорта (A4). «Скачать PDF» = печать в PDF; в пилоте тот же макет рендерит бэкенд. */
export default function PrintPassport() {
  const { id = '' } = useParams()
  const [sp] = useSearchParams()
  const [a, setA] = useState<AnimalDetail | null>(null)
  const [asOf, setAsOf] = useState('2026-10-31')
  const [qr, setQr] = useState('')

  useEffect(() => {
    api.getAnimal(id).then(setA)
    api.getHerd().then(h => setAsOf(h.asOf))
    QRCode.toDataURL(verifyUrl(id), { margin: 1, width: 360, color: { dark: '#0f2440', light: '#ffffff' } }).then(setQr)
  }, [id])

  useEffect(() => {
    if (a && qr) {
      document.title = tr('Паспорт {id} {name}', { id: a.inzh ?? a.inv, name: a.name ?? '' }).trim()
      if (sp.get('auto')) setTimeout(() => window.print(), 500)
    }
  }, [a, qr, sp])

  if (!a) return <div className="p-10 text-center text-ink-3">{tr("Формирование паспорта…")}</div>
  const v = vetStatus(a, asOf)
  const { lacts } = buildLactations(a.events)
  const calvings = a.events.filter(e => e.type === 'calving' && !e.duplicate)
  const moves = a.events.filter(e => e.type === 'move')
  const serious = seriousWarnings(a.warnings)

  return (
    <div className="bg-paper min-h-screen py-6 print:py-0 print:bg-white">
      <div className="no-print max-w-[210mm] mx-auto mb-4 flex justify-between items-center px-2">
        <span className="text-sm text-ink-3">{tr("Предпросмотр · в диалоге печати выберите «Сохранить как PDF»")}</span>
        <button onClick={() => window.print()} className="btn-primary"><Printer size={18} />{tr("Печать / PDF")}</button>
      </div>

      <article className="bg-white max-w-[210mm] mx-auto shadow-xl print:shadow-none text-[12.5px] leading-snug">
        <div className="px-[12mm] pt-[10mm]">
          <header className="flex items-start justify-between gap-6">
            <div>
              <div className="text-[11px] text-ink-3">{tr("ТОО «Якорь-СК» · молочно-животноводческий комплекс · Северо-Казахстанская обл.")}</div>
              <h1 className="text-[26px] font-extrabold tracking-tight mt-2 leading-none">{tr("Паспорт животного (КРС)")}</h1>
              <div className="mt-2 text-sm">
                <span className="font-mono font-bold">{tr("ИНЖ")} {a.inzh ?? '—'}</span>
                <span className="mx-2 text-ink-3">·</span>
                <span className="font-mono font-bold">{tr("инв. №")} {a.inv}</span>
                <span className="mx-2 text-ink-3">·</span>
                <span className="font-semibold">{a.name ?? tr("без клички")}</span>
              </div>
              <div className="text-[11px] text-ink-3 mt-1">{tr("Сформирован")} {fmtDate(todayIso())} {tr("из единой базы · данные учёта на")} {fmtDate(asOf)}</div>
            </div>
            <div className="text-center shrink-0">
              {qr && <img src={qr} alt="QR" className="w-[34mm] h-[34mm]" />}
              <div className="text-[9px] text-ink-3 mt-1 w-[34mm]">{tr("Проверка подлинности и актуальных данных")}</div>
            </div>
          </header>

          <div className="grid grid-cols-2 gap-x-8">
            <div>
              <H>{tr("Идентификация и происхождение")}</H>
              <table><tbody>
                <Row k={tr("Пол")} v={a.sex === 'female' ? tr('самка') : tr('самец')} />
                <Row k={tr("Порода")} v={a.breed} />
                <Row k={tr("Дата рождения")} v={<>{fmtDate(a.birth)} <span className="font-normal text-ink-3">({age(a.birth, asOf)})</span></>} />
                <Row k={tr("Происхождение")} v={a.origin} />
                {a.originCountryNo && <Row k={tr("Номер страны происх.")} v={<span className="font-mono">{a.originCountryNo}</span>} />}
                <Row k={tr("Мать")} v={a.mother ? <>{tr("инв.")} {a.mother.inv} · <span className="font-mono">{a.mother.inzh}</span> {a.mother.name ?? ''}</> : (a.origin?.startsWith('импорт') ? tr("импорт") : tr("не указана"))} />
                <Row k={tr("Отец")} v={a.father ? <>{a.father.name} <span className="font-mono font-normal">{a.father.code}</span>{a.father.supplier ? <span className="font-normal text-ink-3"> · {a.father.supplier}, {a.father.country}</span> : null}</> : tr('не указан')} />
              </tbody></table>
            </div>
            <div>
              <H>{tr("Текущее состояние")}</H>
              <table><tbody>
                <Row k={tr("Статус")} v={a.inHerd ? tr('в стаде') : `${a.status}, ${fmtDate(a.departure?.date)} (${a.departure?.reason})`} />
                <Row k={tr("Группа")} v={a.group} />
                <Row k={tr("Поступление")} v={fmtDate(a.arrival ?? a.birth)} />
                <Row k={tr("Лактация")} v={a.lactation ? tr('{n}-я', { n: a.lactation }) + (a.lactating ? tr(', {n} дн.', { n: a.dim }) : '') : tr('нет')} />
                <Row k={tr("Стельность")} v={a.pregnant ? tr('да, отёл ≈ {date}', { date: fmtDate(a.expectedCalving) }) : tr('нет')} />
                <Row k={tr("Ожидание по молоку")} v={a.withdrawalUntil ? <span className="text-stamp">{tr("до")} {fmtDate(a.withdrawalUntil)} ({a.withdrawalDrug})</span> : tr('нет')} />
              </tbody></table>
            </div>
          </div>

          <H>{tr("Ветеринарное благополучие")}</H>
          {v.positive.length > 0 && <div className="border-2 border-stamp text-stamp font-bold px-3 py-1.5 mb-2">{tr("Положительный результат:")} {v.positive.map(e => `${e.title} ${fmtDate(e.date)}`).join('; ')}</div>}
          <table className="w-full">
            <thead><tr className="text-left text-[11px] text-ink-3 border-b border-line"><th className="py-1 font-semibold">{tr("Мероприятие")}</th><th className="font-semibold">{tr("Последнее")}</th><th className="font-semibold">{tr("Серия")}</th><th className="font-semibold">{tr("Результат")}</th></tr></thead>
            <tbody>{v.rows.map(r => (
              <tr key={r.title} className="border-b border-line/70">
                <td className="py-1">{r.title}</td><td className={r.overdue ? 'text-stamp font-semibold' : ''}>{fmtDate(r.last)}{r.overdue && r.last ? tr(" · просрочено") : ''}</td>
                <td>{r.series ?? '—'}</td><td className={r.result === 'положительно' ? 'text-stamp font-bold' : ''}>{r.result ?? tr("не проводилось")}</td>
              </tr>
            ))}</tbody>
          </table>

          <H>{tr("Лечение за последние 12 месяцев")}</H>
          {v.treatments12m.length ? (
            <table className="w-full"><tbody>{v.treatments12m.map(e => (
              <tr key={e.id} className="border-b border-line/70"><td className="py-1 w-24">{fmtDate(e.date)}</td><td className="font-semibold">{String(e.diagnosis ?? e.title)}</td><td>{String(e.drug ?? '')} {String(e.dose ?? '')}</td><td className="text-ink-3">{String(e.author ?? '')}</td></tr>
            ))}</tbody></table>
          ) : <div className="text-ink-3">{tr("Не было")}</div>}

          {a.sex === 'female' && (<>
            <H>{tr("Воспроизводство и продуктивность")}</H>
            <table className="w-full">
              <thead><tr className="text-left text-[11px] text-ink-3 border-b border-line"><th className="py-1 font-semibold">{tr("Лакт.")}</th><th className="font-semibold">{tr("Отёл")}</th><th className="font-semibold">{tr("Ход")}</th><th className="font-semibold">{tr("Телёнок")}</th><th className="font-semibold text-right">{tr("Пик, кг")}</th><th className="font-semibold text-right">{tr("Ср., кг")}</th><th className="font-semibold text-right">{tr("≈305 дн., кг")}</th></tr></thead>
              <tbody>{calvings.map(c => {
                const l = lacts.find(x => x.calving === c.date)
                return (
                  <tr key={c.id} className="border-b border-line/70">
                    <td className="py-1">{String(c.lactation ?? '')}</td><td>{fmtDate(c.date)}</td><td>{String(c.course ?? '—')}</td>
                    <td>{String(c.calfSex ?? '—')}{c.calfWeight ? tr(', {n} кг', { n: c.calfWeight }) : ''}{c.calfInv ? tr(', инв. {n}', { n: c.calfInv }) : ''}</td>
                    <td className="text-right">{l?.peak ?? '—'}</td><td className="text-right">{l?.avg ?? '—'}</td><td className="text-right font-semibold">{l?.est305?.toLocaleString('ru-RU') ?? '—'}</td>
                  </tr>
                )
              })}</tbody>
            </table>
            {!calvings.length && <div className="text-ink-3">{tr("Отёлов не было")}</div>}
          </>)}

          <H>{tr("Перемещения")}</H>
          <div className="text-[11.5px] text-ink-2">
            {moves.length ? moves.slice(-12).map(m => `${fmtDate(m.date)} → ${m.toGroup ?? '?'}`).join(' · ') : tr("нет")}
            {moves.length > 12 && <span className="text-ink-3"> {tr("(последние 12 из")} {moves.length})</span>}
          </div>

          {serious.length > 0 && (<>
            <H>{tr("Отметки о неполноте учёта")}</H>
            <ul className="list-disc pl-5 text-[11.5px]">{serious.map((w, i) => <li key={i}>{w.text}</li>)}</ul>
          </>)}

          <div className="grid grid-cols-3 gap-8 mt-10 mb-6 text-[11px] text-ink-3">
            {[tr("Ветеринарный врач"), tr("Зоотехник"), tr("Руководитель")].map(r => (
              <div key={r}><div className="border-b border-ink h-8" /><div className="mt-1">{r} {tr("/ подпись, ФИО")}</div></div>
            ))}
          </div>
        </div>
        <Mrz inzh={a.inzh} inv={a.inv} />
      </article>
    </div>
  )
}
