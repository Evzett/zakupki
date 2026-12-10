import { useState } from 'react'
import { toast } from 'sonner'

import type { FindingCard } from '@/api/types'
import { CheckIcon, DownloadIcon, SparkleIcon, UploadIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { count, FINDINGS } from '@/lib/format'
import { cn } from '@/lib/utils'

const PRAVKI: [string, string, string] = ['правку', 'правки', 'правок']
const FILES_F: [string, string, string] = ['файл', 'файла', 'файлов']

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
const UPLOAD_FILES = [
  { name: 'Описание объекта закупки.docx', size: '84 КБ', ok: true },
  { name: 'Прил. 1 Описание предмета.doc', size: '56 КБ', ok: true },
  { name: 'Прил. 1.1 План школы.pdf', size: '2,1 МБ', ok: false },
  { name: 'Прил. 2 Котельная Хета.doc', size: '120 КБ', ok: true },
  { name: 'Прил. 2.2 Сертификат угля.pdf', size: '1,4 МБ', ok: false },
  { name: 'Прил. 3 ЛОС.docx', size: '77 КБ', ok: true },
]

export function UploadDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={MODAL}>
        <DialogHeader>
          <DialogTitle className="text-[22px]">Загрузка пакета</DialogTitle>
          <DialogDescription>Ревизор прочитает все файлы и сравнит их между собой. Проверка занимает 1–2 минуты.</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col items-center gap-2 rounded-[24px] border-2 border-dashed border-primary/40 bg-accent-soft/50 px-6 py-8 text-center">
          <span className="flex size-12 items-center justify-center rounded-full bg-card">
            <UploadIcon className="size-5 text-ink" />
          </span>
          <p className="text-[15px] font-semibold text-ink">Перетащите файлы пакета сюда</p>
          <p className="text-[12px] text-muted-foreground">DOCX, DOC, PDF · до 50 МБ · можно архивом ZIP</p>
        </div>

        <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
          <p className="text-[13px] font-semibold text-ink">Файлы пакета · {UPLOAD_FILES.length}</p>
          {UPLOAD_FILES.map((f) => (
            <div key={f.name} className="flex items-center gap-3 border-b border-border/60 pb-2 text-[13px] last:border-0">
              <span className="min-w-0 flex-1 truncate text-ink">{f.name}</span>
              <span className="shrink-0 text-[12px] text-muted-foreground">{f.size}</span>
              <span
                className={cn(
                  'shrink-0 rounded-full px-2 py-0.5 text-[12px] font-medium',
                  f.ok ? 'bg-muted text-ink' : 'bg-error-soft text-error',
                )}
              >
                {f.ok ? 'читается' : 'скан — не читается'}
              </span>
            </div>
          ))}
        </div>

        <p className="text-[12px] text-muted-foreground">
          Из сканов текст не извлекается: их проверка — после подключения распознавания (OCR). Остальные файлы проверим сейчас.
        </p>

        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" size="pill-sm" className="rounded-full">
              Отмена
            </Button>
          </DialogClose>
          <Button
            size="pill-sm"
            onClick={() => {
              onOpenChange(false)
              toast.info('Проверка пакета', { description: 'В демо загрузка и проверка недоступны.' })
            }}
          >
            Проверить пакет
          </Button>
        </div>
      </DialogContent>
    </Dialog>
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
  const autofix = openFindings.filter((f) => f.how_to_fix?.verified)
  const rest = openFindings.length - autofix.length

  const [checked, setChecked] = useState<Set<string>>(() => new Set(autofix.map((f) => f.finding_id)))
  const n = checked.size

  async function apply() {
    await onApply([...checked])
    onOpenChange(false)
    toast.success(`Применено правок: ${n}`, { description: 'Правки попадут в Word в режиме рецензирования.' })
  }

  return (
    <>
      <DialogHeader>
          <DialogTitle className="text-[22px]">Исправить {count(autofix.length, FINDINGS)} автоматически</DialogTitle>
          <DialogDescription>
            Применяем только однозначные правки.
            {rest > 0 && ` Остальные ${count(rest, FINDINGS)} нужно посмотреть вручную — они останутся в списке.`}
          </DialogDescription>
        </DialogHeader>

        <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
          {autofix.map((f) => {
            const on = checked.has(f.finding_id)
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
          {autofix.length === 0 && (
            <p className="rounded-[14px] bg-muted px-4 py-3 text-[13px] text-ink">Однозначных правок нет — все замечания нужно посмотреть вручную.</p>
          )}
        </div>

        <p className="text-[12px] text-muted-foreground">
          Все правки попадут в Word в режиме рецензирования. Отменить можно в списке замечаний.
        </p>

        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" size="pill-sm" className="rounded-full">
              Отмена
            </Button>
          </DialogClose>
          <Button size="pill-sm" disabled={n === 0 || pending} onClick={apply}>
            <SparkleIcon className="size-4" />
            Применить {count(n, PRAVKI)}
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
}) {
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className={MODAL}>
        {props.open && <DownloadBody onOpenChange={props.onOpenChange} findings={props.findings} />}
      </DialogContent>
    </Dialog>
  )
}

function DownloadBody({
  onOpenChange,
  findings,
}: {
  onOpenChange: (v: boolean) => void
  findings: FindingCard[] | undefined
}) {
  const all = findings ?? []
  const fixed = all.filter((f) => f.decision === 'accepted').length
  const dismissed = all.filter((f) => f.decision === 'dismissed').length
  const left = all.filter((f) => f.decision === 'open').length

  const [word, setWord] = useState(true)
  const [summary, setSummary] = useState(true)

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
            <p className="text-[12px] text-muted-foreground">{count(fixed || 4, FILES_F)} · правки в режиме рецензирования, замечания на полях</p>
          </div>
        </label>
        <label className={cn('flex cursor-pointer items-start gap-3 rounded-[14px] border p-3', summary ? 'border-primary/30 bg-accent-soft' : 'border-border')}>
          <Checkbox checked={summary} onChange={setSummary} />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="text-[14px] font-semibold text-ink">Сводка замечаний</p>
            <p className="text-[12px] text-muted-foreground">1 файл DOCX · список всех замечаний с основаниями — для письма заказчику</p>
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
            disabled={!word && !summary}
            onClick={() => {
              onOpenChange(false)
              toast.info('Скачивание результата', {
                description: 'В демо файлов нет. С бэкендом здесь скачивается ZIP с Word и сводкой.',
              })
            }}
          >
            <DownloadIcon className="size-4" />
            Скачать
          </Button>
        </div>
    </>
  )
}
