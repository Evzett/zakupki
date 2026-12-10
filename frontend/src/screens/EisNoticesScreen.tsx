import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'

import { useEisNotices } from '@/api/queries'
import type { EisNotice } from '@/api/types'
import { ArrowIcon, BackIcon, XIcon } from '@/components/icons'
import { Skeleton } from '@/components/ui/skeleton'
import { useEisQuery } from '@/lib/eis'
import { count, ERRORS, FINDINGS, NOTICES, num, plural } from '@/lib/format'
import { cn } from '@/lib/utils'

const GRID = 'grid grid-cols-[minmax(0,1fr)_210px_220px_110px_150px] items-center'
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

function Remarks({ n, type }: { n: EisNotice; type: string | null }) {
  // выбранный тип — первым, чтобы его не съело многоточие
  const types = [...n.types].sort((a, b) => Number(b.type === type) - Number(a.type === type))
  const detail = types.map((t) => `${t.name}${t.count > 1 ? ` ×${t.count}` : ''}`)
  return (
    <div className="flex min-w-0 flex-col leading-[1.5]">
      <p className="text-[13px] font-semibold text-ink">
        {n.findings ? count(n.findings, FINDINGS) : 'без замечаний'}
        {n.errors > 0 && <span className="font-normal text-muted-foreground"> · {count(n.errors, ERRORS)}</span>}
      </p>
      {detail.length > 0 && (
        <p className="truncate text-[12px] text-muted-foreground" title={detail.join(', ')}>
          {types.map((t, i) => (
            <span key={t.type} className={cn(t.type === type && 'font-semibold text-primary')}>
              {i > 0 && ', '}
              {detail[i]}
            </span>
          ))}
        </p>
      )}
    </div>
  )
}

/** Строка закупки: есть пакет в ревизоре — экран пакета (11), нет — карточка закупки в ЕИС */
function Row({ n, type }: { n: EisNotice; type: string | null }) {
  const cls = cn(
    GRID,
    'rounded-2xl bg-muted py-3 transition-colors hover:bg-accent-soft',
    'focus-visible:bg-accent-soft focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
  )
  const cells = (
    <>
      <div className="flex min-w-0 flex-col pr-3.5 pl-5 leading-[1.5]">
        <p className="truncate text-[14px] font-semibold text-ink">{n.object ?? 'Объект не указан'}</p>
        <p className="truncate text-[12px] text-muted-foreground">Закупка № {n.reg_number}</p>
        {n.method && <p className="truncate text-[12px] text-muted-foreground">{n.method}</p>}
      </div>
      <p className="px-3.5 text-[13px] leading-[1.5] font-medium text-ink">{n.customer ?? '—'}</p>
      <div className="min-w-0 px-3.5">
        <Remarks n={n} type={type} />
      </div>
      <p className="px-3.5 text-[13px] leading-[1.5] font-medium text-muted-foreground">{n.published ?? '—'}</p>
      <div className="px-3.5">
        {n.package_id ? (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-lavender px-3 py-1 text-[12px] leading-[1.5] font-semibold whitespace-nowrap text-primary">
            Открыть пакет
            <ArrowIcon className="size-3.5" />
          </span>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-[12px] leading-[1.5] font-semibold whitespace-nowrap text-muted-foreground">
            в ЕИС
            <ArrowIcon className="size-3.5" />
          </span>
        )}
      </div>
    </>
  )
  if (n.package_id) {
    return (
      <Link to={`/packages/${encodeURIComponent(n.package_id)}`} className={cls}>
        {cells}
      </Link>
    )
  }
  return (
    <a href={n.url} target="_blank" rel="noreferrer" className={cls} title="Пакета в ревизоре нет — откроется закупка в ЕИС">
      {cells}
    </a>
  )
}

function Chip({ children, onRemove }: { children: ReactNode; onRemove: () => void }) {
  return (
    <span className="flex items-center gap-1 rounded-full bg-lavender py-1 pr-1.5 pl-3 text-[12px] leading-[1.5] font-semibold text-ink">
      {children}
      <button type="button" onClick={onRemove} aria-label="Убрать фильтр" className="rounded-full p-0.5 text-muted-foreground hover:text-ink">
        <XIcon className="size-3.5" />
      </button>
    </span>
  )
}

/** Аналитика ЕИС → закупки по типу ошибки или заказчику (?type=…&customer=… + срез year / method) */
export function EisNoticesScreen() {
  const [params, setParams] = useSearchParams()
  const eis = useEisQuery()
  const type = params.get('type') ?? undefined
  const customer = params.get('customer') ?? undefined
  const page = Math.max(1, Number(params.get('page')) || 1)
  const list = useEisNotices({ ...eis, type, customer, page })
  const d = list.data

  const back = new URLSearchParams()
  if (eis.year) back.set('year', eis.year)
  if (eis.method) back.set('method', eis.method)
  const backHref = `/analytics${back.size ? `?${back}` : ''}`

  function patch(changes: Record<string, string | null>) {
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      for (const [k, v] of Object.entries(changes)) {
        if (v === null) next.delete(k)
        else next.set(k, v)
      }
      if (!('page' in changes)) next.delete('page')
      return next
    })
  }

  const title = d?.type_name ? cap(d.type_name) : customer ?? 'Проверенные закупки'
  const pages = d ? Math.max(1, Math.ceil(d.total / d.per_page)) : 1
  const from = d && d.total ? (d.page - 1) * d.per_page + 1 : 0
  const to = d ? Math.min(d.page * d.per_page, d.total) : 0

  return (
    <div className="flex flex-1 flex-col gap-4">
      <header className="flex flex-col gap-3">
        <Link
          to={backHref}
          className="flex w-fit items-center gap-1.5 text-[12px] leading-[1.5] font-semibold text-muted-foreground hover:text-ink"
        >
          <BackIcon className="size-4" />
          Аналитика ЕИС
        </Link>
        <div className="flex flex-col gap-1">
          <h1 className="text-[30px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">{title}</h1>
          <p className="text-[13px] leading-[1.5] text-muted-foreground">
            {d ? `${num(d.total)} ${plural(d.total, NOTICES)}` : 'Загружаем…'} · сначала с большим числом замечаний ·
            закупка с пакетом в ревизоре открывается на экране пакета, остальные — в ЕИС
          </p>
        </div>
      </header>

      <section className="flex flex-1 flex-col gap-3.5 overflow-x-auto rounded-3xl bg-card px-5 pt-5 pb-3.5" aria-label="Закупки">
        {(type || customer || eis.year || eis.method) && (
          <div className="flex flex-wrap items-center gap-2">
            {type && <Chip onRemove={() => patch({ type: null })}>Тип: {d?.type_name ?? type}</Chip>}
            {customer && <Chip onRemove={() => patch({ customer: null })}>Заказчик: {customer}</Chip>}
            {eis.year && <Chip onRemove={() => patch({ year: null })}>Год: {eis.year}</Chip>}
            {eis.method && <Chip onRemove={() => patch({ method: null })}>{eis.method}</Chip>}
          </div>
        )}

        <div className="flex min-w-[900px] flex-col gap-3.5">
          <div className={cn(GRID, 'py-1 text-[12px] leading-[1.5] font-semibold text-muted-foreground')} role="presentation">
            <span className="px-3.5">Закупка</span>
            <span className="px-3.5">Заказчик</span>
            <span className="px-3.5">Замечания</span>
            <span className="px-3.5">Опубликована</span>
            <span className="px-3.5" />
          </div>
          <div className="flex flex-col gap-1.5">
            {list.isLoading &&
              Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-[81px] rounded-2xl bg-muted" />)}
            {list.error && !d && (
              <div className="flex flex-col items-start gap-2 rounded-2xl bg-error-soft px-5 py-4 text-[13px]">
                <p className="font-semibold text-ink">Не удалось загрузить закупки</p>
                <p className="text-muted-foreground">{list.error.message}</p>
                <button type="button" onClick={() => list.refetch()} className="font-semibold text-primary hover:underline">
                  Повторить
                </button>
              </div>
            )}
            {d?.items.length === 0 && (
              <div className="rounded-2xl bg-muted px-5 py-8 text-center text-[13px] text-muted-foreground">
                По этим фильтрам закупок нет
              </div>
            )}
            {d?.items.map((n) => <Row key={n.reg_number} n={n} type={d.type} />)}
          </div>
        </div>

        {d && pages > 1 && (
          <div className="flex items-center gap-3 pt-1 text-[13px] leading-[1.5]">
            <span className="flex-1 text-muted-foreground">
              {num(from)}–{num(to)} из {num(d.total)}
            </span>
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => patch({ page: String(page - 1) })}
              className="rounded-full bg-muted px-4 py-2 font-semibold text-ink hover:bg-accent-soft disabled:opacity-40"
            >
              Назад
            </button>
            <button
              type="button"
              disabled={page >= pages}
              onClick={() => patch({ page: String(page + 1) })}
              className="rounded-full bg-muted px-4 py-2 font-semibold text-ink hover:bg-accent-soft disabled:opacity-40"
            >
              Дальше
            </button>
          </div>
        )}
      </section>
    </div>
  )
}
