import type { FindingCard, JobFile } from '@/api/types'
import { FasFileBadge } from '@/components/FasCheck'
import { Skeleton } from '@/components/ui/skeleton'
import { count, ERRORS } from '@/lib/format'
import { isFasFile, perFileCounts } from '@/lib/findings'
import { cn } from '@/lib/utils'

function Subtitle({ file, c }: { file: JobFile; c?: { errors: number; review: number } }) {
  if (isFasFile(file)) return <span className="text-muted-foreground">не проверяется как ТЗ</span>
  if (file.status === 'skipped_graphic') return <span className="text-muted-foreground">скан — не читается</span>
  if (file.status === 'failed') return <span className="text-muted-foreground">не удалось прочитать</span>
  if (c?.errors) return <span className="text-error">{count(c.errors, ERRORS)}</span>
  if (c?.review) return <span className="text-primary">{c.review} проверить</span>
  return <span className="text-muted-foreground">без замечаний</span>
}

export function FilesList({
  files,
  findings,
  selected,
  onSelect,
}: {
  files: JobFile[] | undefined
  findings: FindingCard[] | undefined
  selected: string | null
  onSelect: (name: string) => void
}) {
  const counts = perFileCounts(findings)
  return (
    <nav
      aria-label="Файлы пакета"
      className="flex w-[230px] shrink-0 flex-col gap-0.5 overflow-y-auto rounded-3xl bg-card px-2.5 pt-[18px] pb-2.5"
    >
      <div className="flex items-start px-2 pb-2.5 leading-[1.5] font-semibold">
        <h2 className="min-w-0 flex-1 text-[15px] text-ink">Файлы пакета</h2>
        <span className="text-[13px] text-muted-foreground">{files?.length ?? ''}</span>
      </div>
      {!files && Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="mx-1 h-12 rounded-xl" />)}
      {files?.map((f) => {
        const active = f.name === selected
        return (
          <button
            key={f.name}
            type="button"
            onClick={() => onSelect(f.name)}
            aria-current={active ? 'true' : undefined}
            title={f.name}
            className={cn(
              'flex w-full flex-col gap-px rounded-xl px-2.5 py-[9px] text-left leading-[1.5] transition-colors',
              'focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
              active ? 'bg-accent-soft' : 'hover:bg-tile',
            )}
          >
            <span className="text-[13px] font-semibold text-ink">{f.short}</span>
            {isFasFile(f) && <FasFileBadge role={f.role} className="my-0.5" />}
            <span className="text-[11px] font-medium">
              <Subtitle file={f} c={counts.get(f.name)} />
            </span>
          </button>
        )
      })}
    </nav>
  )
}
