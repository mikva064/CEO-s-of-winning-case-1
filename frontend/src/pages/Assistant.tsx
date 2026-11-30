import { Fragment, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, Bot, Check, Loader2, Mic, Send, Square, X } from 'lucide-react'
import { isMock } from '../lib/api'
import { ApiError, http } from '../lib/backend'
import { useSession } from '../lib/session'
import type { Role } from '../lib/types'
import { tr } from '../lib/i18n'


type AnimalRef = { id: number; inv_number: number; name: string | null }
type Draft = {
  kind: string; title: string; method: 'POST' | 'PATCH'; endpoint: string; payload: Record<string, unknown>
  animal: AnimalRef; fields: { label: string; value: string }[]; warnings: string[]
}
type Reply = { reply: string; drafts: Draft[]; animals: AnimalRef[]; tools_used: string[]; model: string }
type Status = { llm_ready: boolean; provider?: string; model: string; model_installed: boolean; speech_ready: boolean }
type DraftState = { state: 'new' | 'saving' | 'saved' | 'dismissed' | 'error'; error?: string; related?: boolean }
type Msg =
  | { role: 'user'; text: string }
  | { role: 'assistant'; text: string; drafts: Draft[]; animals: AnimalRef[]; tools: string[] }
  | { role: 'error'; text: string }

const EXAMPLES: Record<Role, string[]> = {
  operator: [tr("1001 удой 32 литра"), tr("У каких коров нельзя сдавать молоко?"), tr("Что с коровой 1008?")],
  zootech: [tr("Какие коровы ждут УЗИ в ближайшие две недели?"), tr("Подбери быка для 1003"), tr("1003 стельная")],
  vet: [tr("У каких коров нельзя сдавать молоко?"), tr("1008 мастит, лечим Мастиет форте 3 дня"), tr("Что с коровой 1007?")],
  manager: [tr("Сколько стельных коров в стаде?"), tr("Какие проблемы с данными по стаду?"), tr("Что с коровой 1001?")],
}

const TOOL_LABELS: Record<string, string> = {
  find_animal: tr("поиск"), animal_info: tr("паспорт"), herd_summary: tr("сводка по стаду"), upcoming_tasks: tr("задачи"),
  milk_withdrawal: tr("молоко не сдавать"), recommend_bull: tr("подбор быка"), draft_record: tr("черновик записи"),
}

function useRecorder(onAudio: (blob: Blob) => void) {
  const [recording, setRecording] = useState(false)
  const rec = useRef<MediaRecorder | null>(null)
  const supported = typeof window !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'

  async function start() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const chunks: Blob[] = []
    const r = new MediaRecorder(stream)
    r.ondataavailable = e => e.data.size && chunks.push(e.data)
    r.onstop = () => {
      stream.getTracks().forEach(t => t.stop())
      setRecording(false)
      if (chunks.length) onAudio(new Blob(chunks, { type: r.mimeType || 'audio/webm' }))
    }
    rec.current = r
    r.start()
    setRecording(true)
  }
  function stop() { rec.current?.state === 'recording' && rec.current.stop() }
  return { supported, recording, start, stop }
}

function DraftCard({ d, st, onSave, onDismiss }: { d: Draft; st: DraftState; onSave: (allowRelated?: boolean) => void; onDismiss: () => void }) {
  const done = st.state === 'saved' || st.state === 'dismissed'
  return (
    <div className={`rounded-xl border ${st.state === 'saved' ? 'border-ok/40 bg-[#effaf1]' : 'border-sky/40 bg-sky-50'} p-3.5 space-y-2.5`}>
      <div className="flex items-center justify-between gap-2">
        <div className="eyebrow">{tr("Черновик ·")} {d.title}</div>
        {st.state === 'saved' && <span className="chip bg-[#e3f5e7] text-ok"><Check size={12} />{tr("Записано")}</span>}
        {st.state === 'dismissed' && <span className="chip bg-paper-2 text-ink-3">{tr("Отменено")}</span>}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {d.fields.map(f => (<Fragment key={f.label}><dt className="text-ink-3">{f.label}</dt><dd className="font-semibold">{f.value}</dd></Fragment>))}
      </dl>
      {d.warnings.map(w => (
        <div key={w} className="flex gap-2 text-sm text-warn font-medium"><AlertTriangle size={16} className="shrink-0 mt-0.5" />{w}</div>
      ))}
      {st.state === 'error' && <div className="text-sm text-stamp font-medium">{st.error}</div>}
      {!done && (
        <div className="flex flex-wrap gap-2 pt-1">
          {st.related
            ? <button className="btn bg-stamp text-white h-10" onClick={() => onSave(true)}>{tr("Осознанно записать с этим быком")}</button>
            : <button className="btn-sky h-10" disabled={st.state === 'saving'} onClick={() => onSave()}>
                {st.state === 'saving' ? <Loader2 size={16} className="animate-spin" /> : <Check size={16} />}{tr("Всё верно, сохранить")}
              </button>}
          <button className="btn-ghost h-10" onClick={onDismiss}><X size={16} />{tr("Не сохранять")}</button>
        </div>
      )}
      {st.state === 'saved' && <Link to={`/a/${d.animal.id}`} className="text-sm font-semibold text-sky-600">{tr("Открыть паспорт №")} {d.animal.inv_number} →</Link>}
    </div>
  )
}

export default function Assistant() {
  const { session } = useSession()
  const [status, setStatus] = useState<Status | null>(null)
  const [messages, setMessages] = useState<Msg[]>([])
  const [drafts, setDrafts] = useState<Record<string, DraftState>>({})
  const [text, setText] = useState('')
  const [busy, setBusy] = useState<null | 'thinking' | 'listening'>(null)
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => { if (!isMock) http<Status>('/api/assistant/status').then(setStatus).catch(() => setStatus(null)) }, [])
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages, busy])

  const recorder = useRecorder(async blob => {
    setBusy('listening')
    try {
      const form = new FormData()
      form.append('audio', blob, 'voice.webm')
      const r = await http<{ text: string }>('/api/assistant/transcribe', { method: 'POST', body: form })
      await send(r.text)
    } catch (e) {
      setMessages(m => [...m, { role: 'error', text: e instanceof Error ? e.message : String(e) }])
      setBusy(null)
    }
  })

  async function send(raw: string) {
    const message = raw.trim()
    if (!message) return
    const history = messages
      .filter((m): m is Exclude<Msg, { role: 'error' }> => m.role !== 'error')
      .slice(-10)
      .map(m => ({ role: m.role, content: m.text }))
    setMessages(m => [...m, { role: 'user', text: message }])
    setText('')
    setBusy('thinking')
    try {
      const r = await http<Reply>('/api/assistant/chat', { method: 'POST', body: JSON.stringify({ message, history }) })
      setMessages(m => [...m, { role: 'assistant', text: r.reply, drafts: r.drafts, animals: r.animals, tools: r.tools_used }])
    } catch (e) {
      setMessages(m => [...m, { role: 'error', text: e instanceof Error ? e.message : String(e) }])
    } finally {
      setBusy(null)
    }
  }

  async function save(key: string, d: Draft, allowRelated = false) {
    setDrafts(s => ({ ...s, [key]: { state: 'saving' } }))
    const payload = allowRelated ? { ...d.payload, allow_related: true } : d.payload
    try {
      await http(d.endpoint, { method: d.method, body: JSON.stringify(payload) })
      setDrafts(s => ({ ...s, [key]: { state: 'saved' } }))
    } catch (e) {
      const related = e instanceof ApiError && e.code === 'related_bull'
      setDrafts(s => ({ ...s, [key]: { state: 'error', error: e instanceof Error ? e.message : String(e), related } }))
    }
  }

  if (isMock) return <div className="card p-8 text-center text-ink-3">{tr("Ассистент работает только с сервером (укажите VITE_API_URL).")}</div>
  const examples = session ? EXAMPLES[session.role] : []

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <div className="flex items-end justify-between gap-3">
        <div>
          <div className="eyebrow mb-1">{tr("ИИ-ассистент · работает на сервере фермы")}</div>
          <h1 className="text-2xl font-extrabold tracking-tight">{tr("Спросите или скажите, что произошло")}</h1>
        </div>
        {status && <span className={`chip shrink-0 ${status.llm_ready ? 'bg-[#e3f5e7] text-ok' : 'bg-[#fdf3dc] text-warn'}`}>{status.model}</span>}
      </div>
      {status && !status.llm_ready && (
        <div className="card p-4 text-sm text-warn font-medium">
          {status.provider && status.provider !== 'ollama' ? tr("Языковая модель недоступна: проверьте ключ API.") : status.model_installed ? tr("Языковая модель не запущена (Ollama).") : tr('Модель {model} не скачана: ollama pull {model}', { model: status.model })}
        </div>
      )}

      <div className="card p-4 sm:p-5 space-y-4 min-h-[320px]">
        {messages.length === 0 && (
          <div className="text-sm text-ink-2 space-y-3">
            <p>{tr("Ассистент берёт данные из паспортов и журналов. Записи он только")} <b>{tr("готовит")}</b> {tr("— сохраняете вы, после проверки.")}</p>
            <div className="flex flex-wrap gap-2">
              {examples.map(e => <button key={e} className="chip bg-paper-2 text-ink-2 hover:bg-sky-50 hover:text-sky-600" onClick={() => send(e)}>{e}</button>)}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'flex justify-end' : 'flex gap-2.5'}>
            {m.role === 'user' && <div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink text-white px-4 py-2.5 text-sm">{m.text}</div>}
            {m.role === 'error' && <div className="rounded-xl bg-[#fbe8eb] text-stamp px-4 py-2.5 text-sm font-medium">{m.text}</div>}
            {m.role === 'assistant' && <>
              <span className="w-8 h-8 shrink-0 rounded-full bg-sky-50 text-sky-600 grid place-items-center"><Bot size={18} /></span>
              <div className="min-w-0 flex-1 space-y-2.5">
                <div className="text-sm whitespace-pre-wrap leading-relaxed">{m.text}</div>
                {m.drafts.map((d, j) => {
                  const key = `${i}-${j}`
                  return <DraftCard key={key} d={d} st={drafts[key] ?? { state: 'new' }} onSave={a => save(key, d, a)}
                    onDismiss={() => setDrafts(s => ({ ...s, [key]: { state: 'dismissed' } }))} />
                })}
                {(m.animals.length > 0 || m.tools.length > 0) && (
                  <div className="flex flex-wrap gap-1.5 text-[11px] text-ink-3">
                    {m.animals.slice(0, 6).map(a => <Link key={a.id} to={`/a/${a.id}`} className="chip bg-white border border-line text-sky-600">№ {a.inv_number}{a.name ? ` ${a.name}` : ''}</Link>)}
                    {[...new Set(m.tools)].map(t => <span key={t} className="chip bg-paper-2 text-ink-3">{TOOL_LABELS[t] ?? t}</span>)}
                  </div>
                )}
              </div>
            </>}
          </div>
        ))}
        {busy && <div className="flex items-center gap-2 text-sm text-ink-3"><Loader2 size={16} className="animate-spin" />{busy === 'listening' ? tr("Распознаю речь…") : tr("Думаю…")}</div>}
        <div ref={bottom} />
      </div>

      <form className="card p-2 flex items-center gap-2 sticky bottom-20 md:bottom-4" onSubmit={e => { e.preventDefault(); send(text) }}>
        <input className="input border-0 focus:ring-0 h-12" placeholder={tr("Например: 1001 удой 32 литра")} value={text} onChange={e => setText(e.target.value)} disabled={!!busy} />
        {recorder.supported && status?.speech_ready !== false
          ? <button type="button" title={recorder.recording ? tr('Остановить запись') : tr('Сказать голосом')} disabled={busy !== null && !recorder.recording}
              className={`w-12 h-12 shrink-0 rounded-xl grid place-items-center transition ${recorder.recording ? 'bg-stamp text-white animate-pulse' : 'bg-paper text-ink-2 hover:bg-sky-50 hover:text-sky-600'}`}
              onClick={() => recorder.recording ? recorder.stop() : recorder.start().catch(e => setMessages(m => [...m, { role: 'error', text: tr('Микрофон недоступен: {error}', { error: e.message }) }]))}>
              {recorder.recording ? <Square size={18} /> : <Mic size={20} />}
            </button>
          : <span className="text-[11px] text-ink-3 w-28 leading-tight">{tr("Голос — только по https или на localhost")}</span>}
        <button type="submit" className="btn-primary w-12 h-12 px-0 shrink-0" disabled={!text.trim() || !!busy}><Send size={18} /></button>
      </form>
    </div>
  )
}
