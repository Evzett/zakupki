import { useState } from 'react'

import type { Decision, FindingCard, WrittenPlace } from '@/api/types'
import { SparkleIcon, XIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { kindLabel } from '@/lib/format'
import { cn } from '@/lib/utils'

function Label({ children }: { children: string }) {
  return <p className="text-[12px] leading-5 font-bold text-ink">{children}</p>
}

/** Строка «что написано» — файл-ссылка, цитата и значение справа (ЧТО НАПИСАНО В ФАЙЛАХ) */
function CompareRow({ w, onOpen }: { w: WrittenPlace; onOpen: (w: WrittenPlace) => void }) {
  return (
    <div className="flex w-full items-center gap-2.5 rounded-[14px] bg-tile p-2.5">
      <div className="flex min-w-0 flex-1 flex-col items-start">
        <button
          type="button"
          onClick={() => onOpen(w)}
          className="text-left text-[11px] leading-[17px] font-semibold text-primary underline decoration-from-font hover:no-underline"
        >
          {[w.short, w.where].filter(Boolean).join(', ')}
        </button>
        <p className="text-[12px] leading-[18px] text-ink">«{w.quote}»</p>
      </div>
      {w.value && (
        <span className="shrink-0 rounded-[12px] bg-[#deddfd] px-2 py-1 text-[14px] leading-[21px] font-bold whitespace-nowrap text-ink">
          {w.value}
        </span>
      )}
    </div>
  )
}

function DismissDialog({
  open,
  onOpenChange,
  onConfirm,
  pending,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  onConfirm: (comment: string) => void
  pending: boolean
}) {
  const [comment, setComment] = useState('')
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="rounded-3xl sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Это не ошибка</DialogTitle>
          <DialogDescription>
            Замечание уйдёт из счётчиков и не попадёт в результат. Напишите, почему, — причина сохранится в истории пакета.
          </DialogDescription>
        </DialogHeader>
        <Textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Например: значения относятся к разным объектам"
          className="min-h-24 rounded-[14px]"
          autoFocus
        />
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="soft" size="pill-sm">
              Отмена
            </Button>
          </DialogClose>
          <Button size="pill-sm" disabled={pending} onClick={() => onConfirm(comment.trim())}>
            Это не ошибка
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Пункт списка «Остальные замечания файла» */
export interface FileRemark {
  finding: FindingCard
  /** пункт в открытом файле: «п. 3.3» */
  where: string
}

/**
 * Панель замечания справа от документа — вариант А
 * (Figma: «MVP · S2b Замечание — панель справа (версия А)», node 130:178).
 * Документ не двигается; клик по другому абзацу меняет содержимое панели.
 */
export function MvpFindingPanel({
  finding: f,
  index,
  remarks,
  onClose,
  onSelect,
  onOpenPlace,
  onDecide,
  pending,
}: {
  finding: FindingCard
  /** номер замечания среди замечаний открытого файла (с 1) или null, если его там нет */
  index: number | null
  /** все замечания открытого файла по порядку в тексте */
  remarks: FileRemark[]
  onClose: () => void
  onSelect: (findingId: string) => void
  onOpenPlace: (w: WrittenPlace) => void
  onDecide: (decision: Decision, comment?: string) => Promise<unknown>
  pending: boolean
}) {
  const [dismissOpen, setDismissOpen] = useState(false)
  const fix = f.how_to_fix
  const canFix = !!fix?.verified
  const others = remarks.filter((r) => r.finding.finding_id !== f.finding_id)

  return (
    <aside
      aria-label="Замечание"
      className="flex h-full w-[440px] shrink-0 animate-in flex-col gap-2.5 overflow-y-auto rounded-[24px] bg-card px-[18px] pt-5 pb-4 duration-200 fade-in slide-in-from-right-4"
    >
      <div className="flex items-center gap-2">
        <p className="min-w-0 flex-1 text-[12px] leading-[18px] text-muted-foreground">
          {index != null && remarks.length ? `Замечание к файлу · ${index} из ${remarks.length}` : 'Замечание'}
        </p>
        <button
          type="button"
          onClick={onClose}
          aria-label="Закрыть замечание"
          title="Закрыть (Esc)"
          className="flex size-6 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-ink"
        >
          <XIcon className="size-4" />
        </button>
      </div>

      <span
        className={cn(
          'w-fit rounded-full px-3.5 py-1.5 text-[14px] leading-[18px] font-semibold text-white',
          f.severity === 'error' ? 'bg-error' : 'bg-primary',
        )}
      >
        {kindLabel(f.kind_ru)}
      </span>

      {f.what_written.length > 0 && (
        <div className="flex w-full flex-col gap-1">
          <Label>ЧТО НАПИСАНО В ФАЙЛАХ</Label>
          <div className="flex w-full flex-col gap-1.5">
            {f.what_written.map((w, i) => (
              <CompareRow key={`${w.segment_id}-${i}`} w={w} onOpen={onOpenPlace} />
            ))}
          </div>
        </div>
      )}

      {f.sources.length > 0 && (() => {
        const direct = f.sources.filter((s) => !s.typical)
        const typical = f.sources.filter((s) => s.typical)
        return (
          <div className="flex w-full flex-col gap-1">
            <Label>ИСТОЧНИКИ</Label>
            <div className="flex w-full flex-col gap-1.5 rounded-[16px] bg-background p-2.5 text-[12px] leading-[18px]">
              {direct.map((s, i) => (
                <div key={i} className="flex flex-col">
                  {s.url ? (
                    <a
                      href={s.url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-primary underline decoration-from-font hover:no-underline"
                    >
                      {s.title}
                    </a>
                  ) : (
                    <span className="font-medium text-ink">{s.title}</span>
                  )}
                  {s.summary && <span className="text-muted-foreground">{s.summary}</span>}
                </div>
              ))}
              {typical.length > 0 && (
                <details className="mt-0.5 border-t border-border/60 pt-1.5">
                  <summary className="cursor-pointer select-none text-[11px] font-medium text-muted-foreground hover:text-ink">
                    Типовая практика ФАС ({typical.length})
                  </summary>
                  <div className="mt-1.5 flex flex-col gap-1.5">
                    {typical.map((s, i) => (
                      <div key={i} className="flex flex-col">
                        {s.url ? (
                          <a
                            href={s.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-primary underline decoration-from-font hover:no-underline"
                          >
                            {s.title}
                          </a>
                        ) : (
                          <span className="text-ink">{s.title}</span>
                        )}
                        {s.summary && <span className="text-muted-foreground">{s.summary}</span>}
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          </div>
        )
      })()}

      {f.calculation && (
        <div className="flex w-full flex-col gap-1">
          <Label>КАК НАШЛИ</Label>
          <p className="text-[12px] leading-[18px] text-muted-foreground">{f.calculation}</p>
        </div>
      )}

      {fix?.text && (
        <div className="flex w-full flex-col gap-1">
          <Label>КАК ИСПРАВИТЬ</Label>
          <div className="flex min-h-14 flex-col justify-center rounded-[12px] bg-accent-soft px-3 py-2">
            <p className="whitespace-pre-line text-[13px] leading-5 text-ink">{fix.text}</p>
          </div>
        </div>
      )}

      {f.decision === 'open' ? (
        <>
          <div className="flex w-full items-center gap-2">
            <Button size="pill-sm" disabled={pending} onClick={() => onDecide('accepted')}>
              <SparkleIcon className="size-4" />
              {canFix ? 'Исправить автоматически' : 'Подтвердить'}
            </Button>
            <Button
              size="pill-sm"
              className="bg-[#f5f5f5] text-muted-foreground hover:bg-muted"
              disabled={pending}
              onClick={() => setDismissOpen(true)}
            >
              <XIcon className="size-4" />
              Не ошибка
            </Button>
          </div>
          <p className="text-[12px] leading-[18px] text-[#9ea3ad]">Двойной клик по тексту — править</p>
        </>
      ) : (
        <div className="flex w-full items-center gap-3 rounded-[12px] bg-tile px-3 py-2.5">
          <div className="flex min-w-0 flex-1 flex-col leading-[1.5]">
            <p className="text-[13px] font-semibold text-ink">
              {f.decision === 'accepted'
                ? canFix
                  ? 'Правка попадёт в результат'
                  : 'Замечание подтверждено'
                : 'Отмечено: не ошибка'}
            </p>
            {f.decision_comment && <p className="text-[12px] text-muted-foreground">{f.decision_comment}</p>}
          </div>
          <Button size="pill-sm" variant="soft" disabled={pending} onClick={() => onDecide('open')}>
            Отменить
          </Button>
        </div>
      )}

      {others.length > 0 && (
        <>
          <hr className="my-1 border-border" />
          <Label>ОСТАЛЬНЫЕ ЗАМЕЧАНИЯ ФАЙЛА</Label>
          <div className="flex w-full flex-col gap-1.5">
            {others.map(({ finding: o, where }) => (
              <button
                key={o.finding_id}
                type="button"
                onClick={() => onSelect(o.finding_id)}
                className="flex w-full items-center gap-3 rounded-[14px] bg-tile px-3 py-2.5 text-left transition-colors hover:bg-muted"
              >
                <span className={cn('min-w-0 flex-1 text-[14px] leading-5', o.decision === 'open' ? 'text-ink' : 'text-muted-foreground')}>
                  {o.decision === 'accepted' && <span className="text-[#5aa832]">✓ </span>}
                  {o.title}
                </span>
                {where && <span className="shrink-0 text-[12px] leading-[18px] text-muted-foreground">{where}</span>}
              </button>
            ))}
          </div>
        </>
      )}

      <DismissDialog
        key={f.finding_id}
        open={dismissOpen}
        onOpenChange={setDismissOpen}
        pending={pending}
        onConfirm={(comment) => onDecide('dismissed', comment).then(() => setDismissOpen(false))}
      />
    </aside>
  )
}
