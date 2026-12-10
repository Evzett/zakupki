import { Link } from 'react-router'

import type { PackageItem } from '@/api/types'
import { StatusBadge } from '@/components/StatusBadge'
import type { PackageStatus } from '@/api/types'

const MVP_LABEL: Partial<Record<PackageStatus, string>> = {
  has_errors: 'Есть замечания',
  returned: 'Замечания выгружены',
  clean: 'Без замечаний',
}
import { Skeleton } from '@/components/ui/skeleton'
import { count, countsDetail, FILES, FINDINGS, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

// Ширины столбцов из макета: 200 / 210 / 110 / 180, «Пакет» забирает остальное
const GRID = 'grid grid-cols-[minmax(0,1fr)_200px_210px_110px_180px] items-center'

function Remarks({ p }: { p: PackageItem }) {
  if (p.status === 'checking') {
    const percent = p.progress?.percent ?? 0
    return (
      <div className="flex w-40 flex-col gap-[5px]">
        <p className="truncate text-[12px] leading-[1.5] font-semibold text-primary">
          {(p.progress?.step ?? 'в очереди').toLowerCase()} · {percent} %
        </p>
        <div className="h-1.5 w-40 rounded-full bg-card" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-1.5 rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} />
        </div>
      </div>
    )
  }
  if (p.status === 'failed') return <p className="text-[13px] font-semibold text-error">проверка не удалась</p>
  if (p.status === 'new') return <p className="text-[13px] font-semibold text-muted-foreground">не проверялся</p>

  const total = p.counts.errors + p.counts.review
  const detail = countsDetail(p.counts)
  return (
    <div className="flex flex-col leading-[1.5]">
      <p className="text-[13px] font-semibold text-ink">{total ? count(total, FINDINGS) : 'без замечаний'}</p>
      {total > 0 && detail && <p className="text-[12px] text-muted-foreground">{detail}</p>}
    </div>
  )
}

function Row({ p, hrefBase, mvp }: { p: PackageItem; hrefBase: string; mvp?: boolean }) {
  return (
    <Link
      to={`${hrefBase}/${p.id}`}
      className={cn(
        GRID,
        'rounded-2xl bg-muted py-3 transition-colors hover:bg-accent-soft',
        'focus-visible:bg-accent-soft focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
      )}
    >
      <div className="flex min-w-0 flex-col pr-3.5 pl-5 leading-[1.5]">
        <p className="truncate text-[14px] font-semibold text-ink">{p.title}</p>
        <p className="truncate text-[12px] text-muted-foreground">
          {p.purchase_number ? `Закупка № ${p.purchase_number}` : 'Номер закупки не найден'}
        </p>
        <p className="text-[12px] text-muted-foreground">{count(p.files_count, FILES)}</p>
      </div>
      <p className="px-3.5 text-[13px] leading-[1.5] font-medium text-ink">{p.customer ?? '—'}</p>
      <div className="px-3.5">
        <Remarks p={p} />
      </div>
      <p className="px-3.5 text-[13px] leading-[1.5] font-medium text-muted-foreground">{formatDateTime(p.created_at)}</p>
      <div className="px-3.5">
        <StatusBadge status={p.status} label={mvp ? (MVP_LABEL[p.status] ?? p.status_ru) : p.status_ru} dot={!mvp} raw={mvp}
          className={mvp && p.status === 'clean' ? 'bg-[#78cf46] text-white' : undefined} />
      </div>
    </Link>
  )
}

export function PackagesTable({
  items,
  loading,
  error,
  onRetry,
  filtered,
  hrefBase = '/packages',
  mvp,
}: {
  items: PackageItem[] | undefined
  loading: boolean
  error: Error | null
  onRetry: () => void
  filtered: boolean
  /** куда ведёт строка: `/packages` (полный) или `/mvp` (демо) */
  hrefBase?: string
  /** MVP-экран: статусы без точек и с формулировками из docs/ux-mvp.md */
  mvp?: boolean
}) {
  return (
    <div className="flex min-w-[880px] flex-col gap-3.5">
      <div className={cn(GRID, 'py-1 text-[12px] leading-[1.5] font-semibold text-muted-foreground')} role="presentation">
        <span className="px-3.5">Пакет</span>
        <span className="px-3.5">Заказчик</span>
        <span className="px-3.5">Замечания</span>
        <span className="px-3.5">Загружен</span>
        <span className="px-3.5">Статус</span>
      </div>

      <div className="flex flex-col gap-1.5">
        {loading &&
          !items &&
          Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-[81px] rounded-2xl bg-muted" />)}

        {error && !items && (
          <div className="flex flex-col items-start gap-2 rounded-2xl bg-error-soft px-5 py-4 text-[13px]">
            <p className="font-semibold text-ink">Не удалось загрузить пакеты</p>
            <p className="text-muted-foreground">{error.message}</p>
            <button type="button" onClick={onRetry} className="font-semibold text-primary hover:underline">
              Повторить
            </button>
          </div>
        )}

        {items?.length === 0 && (
          <div className="rounded-2xl bg-muted px-5 py-8 text-center text-[13px] text-muted-foreground">
            {filtered ? 'По этим фильтрам пакетов нет' : 'Пакетов пока нет — загрузите первый'}
          </div>
        )}

        {items?.map((p) => <Row key={p.id} p={p} hrefBase={hrefBase} mvp={mvp} />)}
      </div>
    </div>
  )
}
