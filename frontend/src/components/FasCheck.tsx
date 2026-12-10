import { useState } from 'react'

import type { FasItem, FasSummary, JobFile } from '@/api/types'
import { ChevronIcon } from '@/components/icons'
import { plural } from '@/lib/format'
import { cn } from '@/lib/utils'

// Сверка с решением ФАС из пакета (ZAKUP-123): бейдж файла, плашка «найдено X из Y» и список нарушений

/** «из 1 нарушения», «из 5 нарушений», «из 21 нарушения» */
const OF_VIOLATIONS: [string, string, string] = ['нарушения', 'нарушений', 'нарушений']

export function FasFileBadge({ role = 'fas_decision', className }: { role?: JobFile['role']; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex w-fit shrink-0 items-center rounded-full bg-lavender px-2 py-px text-[11px] leading-[1.5] font-semibold whitespace-nowrap text-primary',
        className,
      )}
    >
      {role === 'fas_paper' ? 'Документ ФАС' : 'Решение ФАС · эталон'}
    </span>
  )
}

type Tone = 'found' | 'added' | 'missed'

function toneOf(i: FasItem): Tone {
  return i.found_by ? 'found' : i.added ? 'added' : 'missed'
}

const TONE: Record<Tone, { dot: string; chip: string; label: string }> = {
  found: { dot: 'bg-[#78cf46]', chip: 'bg-[#eef9e8] text-[#3f8a17]', label: 'нашёл ревизор' },
  added: { dot: 'bg-primary', chip: 'bg-lavender text-primary', label: 'добавлено из решения' },
  missed: { dot: 'bg-[#d5d7de]', chip: 'bg-muted text-muted-foreground', label: 'не найдено' },
}

/** Главная строка: «найдено 4 из 5 нарушений» — или почему сверки нет */
function headline(fas: FasSummary): { big: string; small?: string } {
  if (fas.violations === null)
    return { big: 'решение в пакете — эталон', small: 'нарушения из него сверяются при проверке с моделью' }
  if (!fas.violations)
    return fas.errors.length
      ? { big: 'решение не удалось разобрать', small: 'пакет проверен как обычно' }
      : { big: 'обоснованных нарушений в решении нет' }
  return {
    big: `найдено ${fas.found ?? 0} из ${fas.violations} ${plural(fas.violations, OF_VIOLATIONS)}`,
    small: fas.added ? `ещё ${fas.added} добавлено замечаниями по цитате из решения` : undefined,
  }
}

/** Список нарушений из решения: кто нашёл, по клику — открыть замечание */
export function FasItems({ items, onOpenFinding }: { items: FasItem[]; onOpenFinding?: (id: string) => void }) {
  return (
    <ol className="flex flex-col gap-1.5">
      {items.map((i, n) => {
        const tone = toneOf(i)
        const fid = i.found_by ?? i.added_id
        return (
          <li key={n} className="flex items-start gap-3 rounded-[14px] bg-tile px-3 py-2 text-[13px] leading-[1.5]">
            <span className="w-4 shrink-0 text-right font-semibold text-muted-foreground">{n + 1}</span>
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-ink">{i.summary}</span>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className={cn('rounded-full px-2 text-[11px] font-semibold whitespace-nowrap', TONE[tone].chip)}>
                  {TONE[tone].label}
                </span>
                {fid && onOpenFinding && (
                  <button
                    type="button"
                    onClick={() => onOpenFinding(fid)}
                    className="text-[12px] font-semibold whitespace-nowrap text-primary hover:underline"
                  >
                    Открыть замечание
                  </button>
                )}
              </span>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/** Плашка в карточке пакета: «Сверка с решением ФАС: найдено X из Y нарушений», по клику — список */
export function FasStrip({
  fas,
  onOpenFinding,
  className,
}: {
  fas: FasSummary
  onOpenFinding?: (id: string) => void
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const h = headline(fas)
  const canOpen = fas.items.length > 0
  return (
    <section
      aria-label="Сверка с решением ФАС"
      className={cn('flex shrink-0 flex-col gap-2.5 rounded-[24px] bg-card px-5 py-3', className)}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <span className="text-[13px] font-semibold text-muted-foreground">Сверка с решением ФАС</span>
        <span className="text-[16px] leading-[1.4] font-semibold text-ink">{h.big}</span>
        {canOpen && (
          <span className="flex items-center gap-1" aria-hidden>
            {fas.items.map((i, n) => (
              <span key={n} className={cn('size-2.5 rounded-full', TONE[toneOf(i)].dot)} />
            ))}
          </span>
        )}
        {h.small && <span className="text-[13px] text-muted-foreground">{h.small}</span>}
        <span className="flex-1" />
        {canOpen && (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="flex items-center gap-1 text-[13px] font-semibold text-primary hover:underline"
          >
            {open ? 'Свернуть' : 'Какие нарушения'}
            <ChevronIcon className={cn('size-4 transition-transform', open ? 'rotate-180' : '')} />
          </button>
        )}
      </div>
      {open && <FasItems items={fas.items} onOpenFinding={onOpenFinding} />}
    </section>
  )
}

/** Вместо текста файла решения: почему он не проверялся и что из него взято */
export function FasDecisionView({
  file,
  fas,
  onOpenFinding,
}: {
  file: JobFile
  fas: FasSummary | null | undefined
  onOpenFinding?: (id: string) => void
}) {
  if (file.role === 'fas_paper')
    return (
      <div className="flex flex-col gap-1.5 rounded-[14px] bg-lavender px-4 py-3 text-[13px] leading-[1.5] text-ink">
        <FasFileBadge role="fas_paper" className="bg-card" />
        <p>
          Это документ ФАС по закупке (жалоба, предписание или уведомление), а не документ заказчика — как часть ТЗ он не
          проверяется.
        </p>
      </div>
    )
  const own = fas?.items.filter((i) => i.file === file.name) ?? []
  const h = fas ? headline(fas) : null
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5 rounded-[14px] bg-lavender px-4 py-3 text-[13px] leading-[1.5] text-ink">
        <FasFileBadge className="bg-card" />
        <p>
          Это решение комиссии ФАС по жалобе на закупку. Как часть ТЗ оно не проверяется: нарушения, которые комиссия
          признала обоснованными, служат эталоном — ревизор сверяет с ними свои замечания.
        </p>
      </div>
      {h && (
        <p className="text-[15px] font-semibold text-ink">
          {h.big}
          {h.small && <span className="font-normal text-muted-foreground"> · {h.small}</span>}
        </p>
      )}
      {own.length > 0 && <FasItems items={own} onOpenFinding={onOpenFinding} />}
    </div>
  )
}
