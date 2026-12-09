import { useState } from 'react'

import type { Decision, FindingCard, WrittenPlace } from '@/api/types'
import { CheckIcon, XIcon } from '@/components/icons'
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
import { sevBg, sevText } from '@/lib/findings'
import { kindLabel } from '@/lib/format'
import { cn } from '@/lib/utils'


function SectionLabel({ children }: { children: string }) {
  return <p className="text-[12px] leading-[1.5] font-bold text-muted-foreground">{children}</p>
}

function Place({ w, onOpen }: { w: WrittenPlace; onOpen: (w: WrittenPlace) => void }) {
  return (
    <div className="flex w-full items-center gap-2.5 rounded-[14px] bg-card py-2.5 pr-3 pl-2.5">
      <div className="flex min-w-0 flex-1 flex-col items-start">
        <button
          type="button"
          onClick={() => onOpen(w)}
          className="text-left text-[11px] leading-[1.5] font-semibold text-primary underline decoration-from-font underline-offset-2 hover:no-underline"
        >
          {[w.short, w.where].filter(Boolean).join(', ')}
        </button>
        <p className="text-[12px] leading-[1.23] text-ink">«{w.quote}»</p>
      </div>
      {w.value && (
        <div className="flex min-w-20 shrink-0 items-center justify-center rounded-md bg-panel px-2 py-1 text-center text-[14px] leading-[1.5] font-bold whitespace-nowrap text-ink">
          {w.value}
        </div>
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
            Замечание уйдёт из счётчиков и не попадёт в Word. Напишите, почему, — причина сохранится в истории пакета.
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

export function FindingDetail({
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
    <div className="flex w-full flex-col gap-5 rounded-3xl bg-panel p-4">
      <div className="flex w-full items-center gap-2.5">
        <div
          className={cn(
            'flex size-11 shrink-0 items-center justify-center rounded-full text-[18.667px] leading-[1.5] text-white',
            sevBg(f),
          )}
        >
          {f.n}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2.5 font-semibold">
          <p className="text-[14px] leading-[1.05] text-ink">{f.title}</p>
          <p className={cn('text-[12px] leading-none', sevText(f))}>{kindLabel(f.kind_ru)}</p>
        </div>
      </div>

      {f.what_written.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <SectionLabel>ЧТО НАПИСАНО</SectionLabel>
          <div className="flex flex-col gap-2.5">
            {f.what_written.map((w, i) => (
              <Place key={`${w.segment_id}-${i}`} w={w} onOpen={onOpenPlace} />
            ))}
          </div>
        </div>
      )}

      {fix && (
        <div className="flex flex-col gap-1.5">
          <SectionLabel>КАК ИСПРАВИТЬ</SectionLabel>
          <div className="flex min-h-[85px] flex-col justify-center gap-1 rounded-[14px] bg-fix px-3 py-2.5">
            <p className="text-[13px] leading-[1.31] font-semibold text-ink">{fix.text}</p>
            {fix.verified && (
              <p className="text-[12px] leading-[1.5] font-semibold text-ink">
                Проверили: {fix.verified_note || 'после правки противоречий нет'}
              </p>
            )}
          </div>
        </div>
      )}

      {f.decision === 'open' ? (
        <div className="flex w-full gap-2">
          <Button
            size="pill-sm"
            className="flex-1 px-3.5"
            disabled={pending}
            onClick={() => onDecide('accepted')}
          >
            <CheckIcon className="size-4" />
            {canFix ? 'Внести правку в Word' : 'Подтвердить'}
          </Button>
          <Button
            size="pill-sm"
            variant="soft"
            className="h-[38px] flex-1 px-3.5"
            disabled={pending}
            onClick={() => setDismissOpen(true)}
          >
            <XIcon className="size-4" />
            Это не ошибка
          </Button>
        </div>
      ) : (
        <div className="flex w-full items-center gap-3 rounded-[14px] bg-card px-3 py-2.5">
          <div className="flex min-w-0 flex-1 flex-col leading-[1.5]">
            <p className="text-[13px] font-semibold text-ink">
              {f.decision === 'accepted'
                ? canFix
                  ? 'Правка попадёт в Word исправлением'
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
