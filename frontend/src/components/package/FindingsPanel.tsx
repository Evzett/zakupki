import type { Decision, FindingCard, NormItem, WrittenPlace } from '@/api/types'
import { Skeleton } from '@/components/ui/skeleton'
import { sevBg, sevText } from '@/lib/findings'
import { count, ERRORS, findingSubtitle } from '@/lib/format'
import { cn } from '@/lib/utils'
import { FindingDetail } from './FindingDetail'

function FindingRow({ f, norms, onSelect }: { f: FindingCard; norms?: NormItem[]; onSelect: () => void }) {
  const dismissed = f.decision === 'dismissed'
  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        'flex w-full items-center gap-2.5 rounded-[14px] bg-tile p-2.5 text-left transition-colors hover:bg-accent-soft',
        'focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
        dismissed && 'opacity-60',
      )}
    >
      <span
        className={cn(
          'flex size-[22px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white',
          sevBg(f),
        )}
      >
        {f.n}
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-[12px] leading-4 font-semibold text-ink">{f.title}</span>
        <span className={cn('truncate text-[11px] font-medium', dismissed ? 'text-muted-foreground' : sevText(f))}>
          {dismissed ? 'отмечено: не ошибка' : f.decision === 'accepted' ? 'правка будет внесена' : findingSubtitle(f, norms)}
        </span>
      </span>
      <span className="shrink-0 text-[16px] font-medium text-muted-foreground" aria-hidden>
        ›
      </span>
    </button>
  )
}

export function FindingsPanel({
  all,
  inFile,
  selected,
  norms,
  loading,
  error,
  onSelect,
  onOpenPlace,
  onDecide,
  pending,
}: {
  all: FindingCard[] | undefined
  /** замечания открытого файла — на макете справа именно они */
  inFile: FindingCard[]
  selected: FindingCard | undefined
  norms?: NormItem[]
  loading: boolean
  error: Error | null
  onSelect: (id: string) => void
  onOpenPlace: (w: WrittenPlace) => void
  onDecide: (decision: Decision, comment?: string) => Promise<unknown>
  pending: boolean
}) {
  const open = all?.filter((f) => f.decision === 'open') ?? []
  const errors = open.filter((f) => f.severity === 'error').length
  const review = open.length - errors
  const rest = (inFile.length ? inFile : (all ?? [])).filter((f) => f.finding_id !== selected?.finding_id)

  return (
    <aside
      aria-label="Замечания"
      className="flex w-[432px] shrink-0 flex-col gap-3 overflow-y-auto rounded-3xl bg-card p-[18px]"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-[16px] font-semibold text-ink">Замечания</h2>
        {all && (
          <span className="rounded-full bg-tile px-2.5 py-1 text-[11px] font-medium text-muted-foreground">
            {open.length
              ? [errors && count(errors, ERRORS), review && `${review} проверить`].filter(Boolean).join(' · ')
              : 'все разобраны'}
          </span>
        )}
      </div>

      {loading && !all && (
        <>
          <Skeleton className="h-[420px] rounded-3xl" />
          <Skeleton className="h-[53px] rounded-[14px]" />
        </>
      )}
      {error && <p className="text-[13px] text-error">Не удалось загрузить замечания: {error.message}</p>}
      {all && all.length === 0 && (
        <p className="rounded-[14px] bg-tile px-3 py-3 text-[13px] text-ink">Замечаний нет — пакет можно отправлять.</p>
      )}

      {selected && <FindingDetail finding={selected} onOpenPlace={onOpenPlace} onDecide={onDecide} pending={pending} />}

      {all && all.length > 0 && !inFile.length && (
        <p className="text-[12px] text-muted-foreground">В этом файле замечаний нет. Ниже — замечания по всему пакету.</p>
      )}

      {rest.length > 0 && (
        <>
          <p className="text-[10px] font-bold text-muted-foreground">
            {selected ? 'ОСТАЛЬНЫЕ ЗАМЕЧАНИЯ' : 'ЗАМЕЧАНИЯ'} ({rest.length})
          </p>
          {rest.map((f) => (
            <FindingRow key={f.finding_id} f={f} norms={norms} onSelect={() => onSelect(f.finding_id)} />
          ))}
        </>
      )}
    </aside>
  )
}
