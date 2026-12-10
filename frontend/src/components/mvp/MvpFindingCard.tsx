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

/** Раскрытая карточка замечания под абзацем — сценарий Б (Figma: MVP · S2b, node 130:115) */
export function MvpFindingCard({
  finding: f,
  onOpenPlace,
  onDecide,
  pending,
}: {
  finding: FindingCard
  onOpenPlace: (w: WrittenPlace) => void
  onDecide: (decision: Decision, comment?: string) => Promise<unknown>
  pending: boolean
}) {
  const [dismissOpen, setDismissOpen] = useState(false)
  const fix = f.how_to_fix
  const canFix = !!fix?.verified

  return (
    <div className="flex w-full flex-col gap-2.5 pt-3 pr-4 pb-4">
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
          <div className="flex w-full flex-col gap-1.5 py-1.5">
            {f.what_written.map((w, i) => (
              <CompareRow key={`${w.segment_id}-${i}`} w={w} onOpen={onOpenPlace} />
            ))}
          </div>
        </div>
      )}

      {f.sources.length > 0 && (
        <div className="flex w-full flex-col gap-1">
          <Label>ИСТОЧНИКИ</Label>
          <div className="flex w-full flex-col gap-1.5 rounded-[16px] bg-background p-2.5 text-[12px] leading-[18px]">
            {f.sources.map((s, i) =>
              s.url ? (
                <a
                  key={i}
                  href={s.url}
                  target="_blank"
                  rel="noreferrer"
                  className="font-semibold text-primary underline decoration-from-font hover:no-underline"
                >
                  {s.title}
                </a>
              ) : (
                <span key={i} className="font-semibold text-ink">
                  {s.title}
                </span>
              ),
            )}
          </div>
        </div>
      )}

      {fix?.text && (
        <div className="flex w-full flex-col gap-1">
          <Label>КАК ИСПРАВИТЬ</Label>
          <div className="flex min-h-14 flex-col justify-center rounded-[12px] bg-accent-soft px-3 py-2">
            <p className="text-[13px] leading-5 text-ink">{fix.text}</p>
          </div>
        </div>
      )}

      {f.decision === 'open' ? (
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
          <span className="flex-1" />
          <span className="text-[12px] leading-[18px] text-[#9ea3ad]">Двойной клик по тексту — править</span>
        </div>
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
            {f.decision === 'dismissed' && f.decision_comment && (
              <p className="text-[12px] text-muted-foreground">{f.decision_comment}</p>
            )}
          </div>
          <Button size="pill-sm" variant="soft" disabled={pending} onClick={() => onDecide('open')}>
            Отменить
          </Button>
        </div>
      )}

      <DismissDialog
        key={f.finding_id}
        open={dismissOpen}
        onOpenChange={setDismissOpen}
        pending={pending}
        onConfirm={(comment) => onDecide('dismissed', comment).then(() => setDismissOpen(false))}
      />
    </div>
  )
}
