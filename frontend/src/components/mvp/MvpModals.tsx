import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import { api } from '@/api/client'
import type { FindingCard } from '@/api/types'
import { CheckIcon, DownloadIcon, SparkleIcon, UploadIcon, XIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { count, FINDINGS } from '@/lib/format'
import { cn } from '@/lib/utils'


function Checkbox({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={cn(
        'flex size-5 shrink-0 items-center justify-center rounded-[6px] border transition-colors',
        'focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
        checked ? 'border-primary bg-primary text-white' : 'border-input bg-card hover:border-primary',
      )}
    >
      {checked && <CheckIcon className="size-3.5" />}
    </button>
  )
}

const MODAL = 'flex max-h-[85vh] flex-col gap-4 overflow-hidden rounded-3xl p-6 sm:max-w-[600px]'

// ── M1. Загрузка пакета ───────────────────────────────────────────────
function formatSize(b: number): string {
  if (b >= 1024 * 1024) return `${(b / 1048576).toFixed(1).replace('.', ',')} МБ`
  return `${Math.max(1, Math.round(b / 1024))} КБ`
}

function readableHint(name: string): { label: string; ok: boolean } {
  const ext = /\.[^.]+$/.exec(name)?.[0].toLowerCase() ?? ''
  if (ext === '.docx' || ext === '.pdf') return { label: 'читается', ok: true }
  if (ext === '.doc' || ext === '.rtf') return { label: 'старый формат', ok: true }
  if (ext === '.zip' || ext === '.rar' || ext === '.7z') return { label: 'архив — распакуем', ok: true }
  return { label: 'не читается', ok: false }
}

export function UploadDialog(props: { open: boolean; onOpenChange: (v: boolean) => void; initialFiles?: File[] }) {
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className={MODAL}>
        {props.open && <UploadBody onOpenChange={props.onOpenChange} initialFiles={props.initialFiles} />}
      </DialogContent>
    </Dialog>
  )
}

function UploadBody({ onOpenChange, initialFiles }: { onOpenChange: (v: boolean) => void; initialFiles?: File[] }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>(initialFiles ?? [])
  const [drag, setDrag] = useState(false)
  const [busy, setBusy] = useState(false)

  function add(list: FileList | null) {
    if (!list) return
    setFiles((prev) => {
      const names = new Set(prev.map((f) => f.name))
      return [...prev, ...Array.from(list).filter((f) => !names.has(f.name))]
    })
  }

  async function submit() {
    if (!files.length) return
    setBusy(true)
    try {
      const { id } = await api.uploadPackage(files)
      await api.checkPackage(id)
      // список пакетов закэширован и сам не обновляется, пока в нём нет «проверяется» — сбросить кэш,
      // иначе новый пакет видно только после перезагрузки страницы
      await qc.invalidateQueries({ queryKey: ['packages'] })
      onOpenChange(false)
      toast.success('Пакет загружен', {
        description: 'Идёт проверка — статус виден в списке пакетов.',
        action: { label: 'Открыть', onClick: () => navigate(`/mvp/${id}`) },
      })
      navigate('/mvp')
    } catch (e) {
      toast.error('Не удалось загрузить пакет', { description: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle className="text-[22px]">Загрузка пакета</DialogTitle>
        <DialogDescription>Ревизор прочитает все файлы и сравнит их между собой. Проверка занимает 1–2 минуты.</DialogDescription>
      </DialogHeader>

      <input
        ref={inputRef}
        type="file"
        multiple
        accept=".doc,.docx,.rtf,.pdf,.zip,.rar,.7z"
        className="hidden"
        onChange={(e) => {
          add(e.target.files)
          e.target.value = ''
        }}
      />
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDrag(true)
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDrag(false)
          add(e.dataTransfer.files)
        }}
        className={cn(
          'flex flex-col items-center gap-2 rounded-[24px] border-2 border-dashed px-6 py-8 text-center transition-colors',
          drag ? 'border-primary bg-accent-soft' : 'border-primary/40 bg-accent-soft/50 hover:bg-accent-soft',
        )}
      >
        <span className="flex size-12 items-center justify-center rounded-full bg-card">
          <UploadIcon className="size-5 text-ink" />
        </span>
        <span className="text-[15px] font-semibold text-ink">Перетащите файлы пакета сюда</span>
        <span className="text-[12px] text-muted-foreground">DOCX, DOC, RTF, PDF · до 50 МБ · можно архивом ZIP, RAR, 7z</span>
      </button>

      {files.length > 0 && (
        <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
          <p className="text-[13px] font-semibold text-ink">Файлы пакета · {files.length}</p>
          {files.map((f, i) => {
            const hint = readableHint(f.name)
            return (
              <div key={f.name} className="flex items-center gap-3 border-b border-border/60 pb-2 text-[13px] last:border-0">
                <span className="min-w-0 flex-1 truncate text-ink">{f.name}</span>
                <span className="shrink-0 text-[12px] text-muted-foreground">{formatSize(f.size)}</span>
                <span
                  className={cn(
                    'shrink-0 rounded-full px-2 py-0.5 text-[12px] font-medium',
                    hint.ok ? 'bg-muted text-ink' : 'bg-error-soft text-error',
                  )}
                >
                  {hint.label}
                </span>
                <button
                  type="button"
                  aria-label={`Убрать ${f.name}`}
                  onClick={() => setFiles((prev) => prev.filter((_, j) => j !== i))}
                  className="shrink-0 text-muted-foreground hover:text-ink"
                >
                  <XIcon className="size-4" />
                </button>
              </div>
            )
          })}
        </div>
      )}

      <p className="text-[12px] text-muted-foreground">
        Из сканов текст не извлекается: их проверка — после подключения распознавания (OCR). Остальные файлы проверим сейчас.
      </p>

      <div className="flex justify-end gap-2">
        <DialogClose asChild>
          <Button variant="outline" size="pill-sm" className="rounded-full">
            Отмена
          </Button>
        </DialogClose>
        <Button size="pill-sm" disabled={!files.length || busy} onClick={submit}>
          Проверить пакет
        </Button>
      </div>
    </>
  )
}

// ── M2. Исправить все ─────────────────────────────────────────────────
export function FixAllDialog(props: {
  open: boolean
  onOpenChange: (v: boolean) => void
  findings: FindingCard[] | undefined
  onApply: (ids: string[]) => Promise<void>
  pending: boolean
}) {
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className={MODAL}>
        {/* тело монтируется заново на каждое открытие — выбор начинается с «все отмечены» */}
        {props.open && <FixAllBody {...props} />}
      </DialogContent>
    </Dialog>
  )
}

function FixAllBody({
  onOpenChange,
  findings,
  onApply,
  pending,
}: {
  onOpenChange: (v: boolean) => void
  findings: FindingCard[] | undefined
  onApply: (ids: string[]) => Promise<void>
  pending: boolean
}) {
  const openFindings = (findings ?? []).filter((f) => f.decision === 'open')
  // готовые правки (проверены солвером) — сверху; остальные замечания уходят заказчику комментарием на полях Word.
  // Раньше в окне были только готовые правки, и на пакетах без них «Исправить все» было пустым
  const autofix = openFindings.filter((f) => f.how_to_fix?.verified)
  const comments = openFindings.filter((f) => !f.how_to_fix?.verified)
  const items = [...autofix, ...comments]

  const [checked, setChecked] = useState<Set<string>>(() => new Set(items.map((f) => f.finding_id)))
  // только то, что сейчас открыто: решения могли поменяться, пока окно было закрыто
  const n = items.filter((f) => checked.has(f.finding_id)).length
  const allOn = n === items.length

  async function apply() {
    await onApply(items.filter((f) => checked.has(f.finding_id)).map((f) => f.finding_id))
    onOpenChange(false)
  }

  return (
    <>
      <DialogHeader>
          <DialogTitle className="text-[22px]">Принять {count(items.length, FINDINGS)}</DialogTitle>
          <DialogDescription>
            {autofix.length > 0 && `Готовые правки (${autofix.length}) попадут в текст Word в режиме рецензирования. `}
            {comments.length > 0 && `Остальные (${comments.length}) — комментариями на полях с рекомендацией, что исправить. `}
            Снимите галочку с тех, что нужно посмотреть вручную.
          </DialogDescription>
          {items.length > 1 && (
            <button
              type="button"
              className="self-start text-[12px] font-semibold text-primary hover:underline"
              onClick={() => setChecked(allOn ? new Set() : new Set(items.map((f) => f.finding_id)))}
            >
              {allOn ? 'Снять все' : 'Отметить все'}
            </button>
          )}
        </DialogHeader>

        <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
          {items.map((f) => {
            const on = checked.has(f.finding_id)
            const auto = !!f.how_to_fix?.verified
            const place = f.what_written[0]
            return (
              <label
                key={f.finding_id}
                className={cn(
                  'flex cursor-pointer items-start gap-3 rounded-[14px] border p-3 transition-colors',
                  on ? 'border-primary/30 bg-accent-soft' : 'border-border bg-card',
                )}
              >
                <Checkbox
                  checked={on}
                  onChange={(v) =>
                    setChecked((prev) => {
                      const next = new Set(prev)
                      if (v) next.add(f.finding_id)
                      else next.delete(f.finding_id)
                      return next
                    })
                  }
                />
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <p className="text-[14px] font-semibold text-ink">{f.title}</p>
                  <span
                    className={cn(
                      'self-start rounded-full px-2 py-0.5 text-[11px] font-semibold',
                      auto ? 'bg-[#e3f6d8] text-[#2f7a12]' : 'bg-muted text-muted-foreground',
                    )}
                  >
                    {auto ? 'готовая правка в тексте' : 'комментарий заказчику'}
                  </span>
                  {place && (
                    <p className="text-[12px] text-muted-foreground">
                      {[place.short, place.where].filter(Boolean).join(', ')}
                    </p>
                  )}
                  {f.how_to_fix?.text && <p className="text-[12px] text-primary">{f.how_to_fix.text}</p>}
                </div>
              </label>
            )
          })}
          {items.length === 0 && (
            <p className="rounded-[14px] bg-muted px-4 py-3 text-[13px] text-ink">Открытых замечаний нет — всё уже разобрано.</p>
          )}
        </div>

        <p className="text-[12px] text-muted-foreground">
          Все правки попадут в Word в режиме рецензирования. Отменить можно сразу после применения — в уведомлении.
        </p>

        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" size="pill-sm" className="rounded-full">
              Отмена
            </Button>
          </DialogClose>
          <Button size="pill-sm" disabled={n === 0 || pending} onClick={apply}>
            <SparkleIcon className="size-4" />
            Принять {count(n, FINDINGS)}
          </Button>
        </div>
    </>
  )
}

// ── M3. Скачать результат ─────────────────────────────────────────────
function Stat({ value, label, tone }: { value: number; label: string; tone?: 'error' }) {
  return (
    <div className="flex flex-1 flex-col items-center gap-0.5">
      <span className={cn('text-[26px] leading-none font-bold', tone === 'error' ? 'text-error' : 'text-ink')}>{value}</span>
      <span className="text-[12px] text-muted-foreground">{label}</span>
    </div>
  )
}

export function DownloadDialog(props: {
  open: boolean
  onOpenChange: (v: boolean) => void
  findings: FindingCard[] | undefined
  jobId: string | null
}) {
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className={MODAL}>
        {props.open && <DownloadBody onOpenChange={props.onOpenChange} findings={props.findings} jobId={props.jobId} />}
      </DialogContent>
    </Dialog>
  )
}

/** скачать файл по ссылке без ухода со страницы */
function fetchFile(url: string) {
  const a = document.createElement('a')
  a.href = url
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}

function DownloadBody({
  onOpenChange,
  findings,
  jobId,
}: {
  onOpenChange: (v: boolean) => void
  findings: FindingCard[] | undefined
  jobId: string | null
}) {
  const all = findings ?? []
  const fixed = all.filter((f) => f.decision === 'accepted').length
  const dismissed = all.filter((f) => f.decision === 'dismissed').length
  const left = all.filter((f) => f.decision === 'open').length

  const [word, setWord] = useState(true)
  const [summary, setSummary] = useState(true)
  const [pdf, setPdf] = useState(false)

  return (
    <>
      <DialogHeader>
          <DialogTitle className="text-[22px]">Скачать результат</DialogTitle>
          <DialogDescription>Файлы для заказчика. Отправьте их привычным способом — через ЕИС или почту.</DialogDescription>
        </DialogHeader>

        <div className="flex items-center rounded-[16px] bg-tile px-4 py-3">
          <Stat value={fixed} label="исправлено" />
          <Stat value={dismissed} label="отклонено" />
          <Stat value={left} label="осталось" tone="error" />
        </div>

        <label className={cn('flex cursor-pointer items-start gap-3 rounded-[14px] border p-3', word ? 'border-primary/30 bg-accent-soft' : 'border-border')}>
          <Checkbox checked={word} onChange={setWord} />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="text-[14px] font-semibold text-ink">Файлы Word с правками и комментариями</p>
            <p className="text-[12px] text-muted-foreground">Архив ZIP · все файлы ТЗ, правки в режиме рецензирования, замечания на полях</p>
          </div>
        </label>
        <label className={cn('flex cursor-pointer items-start gap-3 rounded-[14px] border p-3', summary ? 'border-primary/30 bg-accent-soft' : 'border-border')}>
          <Checkbox checked={summary} onChange={setSummary} />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="text-[14px] font-semibold text-ink">Сводка замечаний</p>
            <p className="text-[12px] text-muted-foreground">1 файл DOCX · список всех замечаний с основаниями — для письма заказчику</p>
          </div>
        </label>
        <label className={cn('flex cursor-pointer items-start gap-3 rounded-[14px] border p-3', pdf ? 'border-primary/30 bg-accent-soft' : 'border-border')}>
          <Checkbox checked={pdf} onChange={setPdf} />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="text-[14px] font-semibold text-ink">Сводка в PDF</p>
            <p className="text-[12px] text-muted-foreground">Тот же отчёт для печати и подписи · собирается 10–30 секунд</p>
          </div>
        </label>

        <p className="text-[12px] text-muted-foreground">После скачивания пакет получит статус «Замечания выгружены».</p>

        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" size="pill-sm" className="rounded-full">
              Отмена
            </Button>
          </DialogClose>
          <Button
            size="pill-sm"
            disabled={!jobId || (!word && !summary && !pdf)}
            onClick={() => {
              if (!jobId) return
              const urls = [
                word && api.reviewZipUrl(jobId),
                summary && api.reportUrl(jobId, 'docx'),
                pdf && api.reportUrl(jobId, 'pdf'),
              ].filter((u): u is string => !!u)
              // браузер пропускает несколько скачиваний подряд только с паузой между ними
              urls.forEach((u, i) => setTimeout(() => fetchFile(u), i * 700))
              onOpenChange(false)
              toast.success('Скачивание началось', { description: `${urls.length} ${urls.length === 1 ? 'файл' : 'файла'}` })
            }}
          >
            <DownloadIcon className="size-4" />
            Скачать
          </Button>
        </div>
    </>
  )
}
