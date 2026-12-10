import { useState } from 'react'

import { useMatrix } from '@/api/queries'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

const CHIPS = [
  { id: 'all', label: 'Все' },
  { id: 'diff', label: 'Расходятся' },
  { id: 'same', label: 'Совпадают' },
] as const

/** Экран S3: таблица сравнения файлов пакета — GET /api/jobs/{id}/matrix */
export function MvpCompare({
  jobId,
  onOpenCell,
}: {
  jobId: string
  /** клик по значению — открыть место в документе */
  onOpenCell?: (file: string, segmentId: string) => void
}) {
  const [filter, setFilter] = useState<'all' | 'diff' | 'same'>('all')
  const q = useMatrix(jobId)
  const data = q.data

  const files = data?.files ?? []
  const rows = (data?.rows ?? []).filter((r) =>
    filter === 'all' ? true : filter === 'diff' ? r.result.tone !== 'ok' : r.result.tone === 'ok',
  )

  const grid = {
    gridTemplateColumns: `minmax(180px,1.4fr) repeat(${Math.max(files.length, 1)},minmax(0,1fr)) 140px`,
  }

  return (
    <article className="flex h-full min-w-0 flex-1 flex-col gap-3 overflow-auto rounded-[24px] bg-card px-9 py-6">
      <div className="flex items-center gap-4 pb-1.5">
        <h2 className="min-w-0 flex-1 text-[15px] font-semibold text-ink">
          {data
            ? `Таблица сравнения: ${data.counts.all} требований встречаются в нескольких файлах`
            : 'Таблица сравнения'}
        </h2>
        <div className="flex shrink-0 gap-1 rounded-full bg-tile p-1">
          {CHIPS.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setFilter(c.id)}
              className={cn(
                'rounded-full px-3 py-1.5 text-[13px] font-semibold transition-colors',
                filter === c.id ? 'bg-primary text-white' : 'text-ink hover:bg-muted',
              )}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      {q.isPending && (
        <div className="flex flex-col gap-2">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-14 w-full rounded-[16px]" />
          ))}
        </div>
      )}
      {q.error && <p className="text-[13px] text-error">Не удалось загрузить таблицу: {q.error.message}</p>}
      {data && rows.length === 0 && (
        <p className="rounded-[16px] bg-tile px-4 py-3 text-[13px] text-ink">
          {filter === 'same' ? 'Совпадающих требований нет.' : 'Расхождений между файлами нет.'}
        </p>
      )}

      {data && rows.length > 0 && (
        <div className="min-w-[760px]">
          <div className="grid gap-3 px-1 pb-2 text-[12px] font-semibold text-muted-foreground" style={grid}>
            <span>Требование</span>
            {files.map((f) => (
              <span key={f} className="truncate">
                {f}
              </span>
            ))}
            <span>Итог</span>
          </div>

          <div className="flex flex-col gap-2">
            {rows.map((r) => {
              const ok = r.result.tone === 'ok'
              return (
                <div key={r.parameter} className="grid items-center gap-3 rounded-[16px] py-1" style={grid}>
                  <span className="px-1 text-[14px] font-semibold text-ink">{r.parameter}</span>
                  {r.cells.map((c, i) =>
                    c ? (
                      <button
                        key={i}
                        type="button"
                        title="Открыть место в документе"
                        onClick={() => onOpenCell?.(data.files_full[i] ?? files[i], c.segment_id)}
                        className={cn(
                          'flex flex-col gap-0.5 rounded-[12px] px-3 py-2 text-left transition-[filter] hover:brightness-95',
                          ok ? 'bg-tile' : 'bg-error-soft',
                        )}
                      >
                        <span className="text-[13px] font-medium text-ink">{c.value}</span>
                        <span className="text-[11px] text-muted-foreground">{c.where}</span>
                      </button>
                    ) : (
                      <div key={i} className="px-3 py-2 text-[12px] text-muted-foreground">
                        нет в файле
                      </div>
                    ),
                  )}
                  <span
                    className={cn(
                      'w-fit rounded-full px-2.5 py-1 text-[12px] font-semibold text-white',
                      ok ? 'bg-[#78cf46]' : 'bg-error',
                    )}
                  >
                    {r.result.text}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </article>
  )
}
