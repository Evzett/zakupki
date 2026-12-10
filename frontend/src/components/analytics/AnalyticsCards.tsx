// Карточки экрана «Аналитика ЕИС» (Figma «ИИ-ревизор ТЗ — интерфейс», экран 08 / 15):
// полоски типов ошибок, вывод, топ заказчиков, доля с ошибками по месяцам, устаревшие НПА.
import type { ReactNode } from 'react'

import type { EisCustomer, EisStats, EisType } from '@/api/types'
import { ArrowIcon } from '@/components/icons'
import { Skeleton } from '@/components/ui/skeleton'
import { NOTICES, num, plural } from '@/lib/format'
import { cn } from '@/lib/utils'

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export function Card({ title, aside, className, children }: { title: string; aside?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section className={cn('flex min-w-0 flex-col gap-2.5 rounded-3xl bg-card p-5', className)} aria-label={title}>
      <div className="flex items-baseline gap-3">
        <h2 className="min-w-0 flex-1 text-[16px] leading-[1.5] font-semibold text-ink">{title}</h2>
        {aside && <span className="shrink-0 text-[12px] leading-[1.5] text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  )
}

export function CardSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-12 rounded-2xl bg-muted" />
      ))}
    </div>
  )
}

/** Частота типов ошибок полосками: доля проверенных закупок, где тип встретился. Клик — список закупок */
export function TypeBars({ types, onOpen }: { types: EisType[]; onOpen: (type: string) => void }) {
  if (!types.length) return <p className="py-6 text-[13px] text-muted-foreground">Замечаний в этом срезе нет</p>
  const max = Math.max(...types.map((t) => t.share_pct), 1)
  return (
    <ul className="flex flex-col gap-1">
      {types.map((t, i) => (
        <li key={t.type}>
          <button
            type="button"
            onClick={() => onOpen(t.type)}
            className={cn(
              'group grid w-full grid-cols-[minmax(0,1fr)_auto_16px] items-center gap-x-3 gap-y-2 rounded-2xl px-3 py-2.5 text-left transition-colors',
              'hover:bg-muted focus-visible:bg-muted focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none',
            )}
          >
            <span className="truncate text-[13px] leading-[1.5] font-semibold text-ink">{cap(t.name)}</span>
            <span className="text-[12px] leading-[1.5] whitespace-nowrap text-muted-foreground tabular-nums">
              {num(t.packages)} {plural(t.packages, NOTICES)} · <b className="font-semibold text-ink">{num(t.share_pct, 1)} %</b>
            </span>
            <ArrowIcon className="size-4 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" />
            <span className="col-span-3 h-2.5 overflow-hidden rounded-full bg-muted group-hover:bg-card" aria-hidden>
              <span
                className={cn('block h-full rounded-full', i === 0 ? 'bg-primary' : 'bg-ink')}
                style={{ width: `${Math.max((t.share_pct / max) * 100, 2)}%` }}
              />
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

/** Карточка вывода: самый частый тип и самый «проблемный» заказчик, кнопка — к списку закупок */
export function ConclusionCard({ stats, onOpen }: { stats: EisStats | undefined; onOpen: (type: string) => void }) {
  const top = stats?.types[0]
  const worst = stats?.customers[0]
  return (
    <section className="flex flex-col gap-3 rounded-3xl bg-primary p-5 text-white" aria-label="Вывод">
      <p className="text-[12px] leading-[1.5] font-bold tracking-[0.05em]">ВЫВОД</p>
      {!stats ? (
        <Skeleton className="h-20 rounded-2xl bg-white/20" />
      ) : top ? (
        <>
          <p className="text-[18px] leading-[1.35] font-semibold">
            Чаще всего — {top.name}: в {num(top.share_pct, 1)} % проверенных закупок.
          </p>
          {worst && (
            <p className="text-[13px] leading-[1.5] text-white/85">
              Больше всего замечаний на закупку у заказчика {worst.customer} —{' '}
              {num(worst.findings / Math.max(worst.checked, 1), 1)} в среднем.
            </p>
          )}
          <button
            type="button"
            onClick={() => onOpen(top.type)}
            className="mt-1 flex w-fit items-center gap-2 rounded-full bg-white px-4 py-2.5 text-[13px] leading-[1.5] font-semibold text-ink transition-transform hover:scale-[1.02] focus-visible:ring-2 focus-visible:ring-ink focus-visible:outline-none"
          >
            Показать {num(top.packages)} {plural(top.packages, NOTICES)}
            <ArrowIcon className="size-4" />
          </button>
        </>
      ) : (
        <p className="text-[15px] leading-[1.5] font-semibold">В этом срезе ревизор не нашёл ошибок.</p>
      )}
    </section>
  )
}

/** Топ заказчиков: больше всего замечаний на закупку. Клик — закупки заказчика */
export function CustomersList({ customers, onOpen }: { customers: EisCustomer[]; onOpen: (customer: string) => void }) {
  if (!customers.length) return <p className="py-4 text-[13px] text-muted-foreground">Заказчиков с 3 и более закупками нет</p>
  return (
    <ul className="flex flex-col">
      {customers.slice(0, 5).map((c) => (
        <li key={c.customer}>
          <button
            type="button"
            onClick={() => onOpen(c.customer)}
            className="group flex w-full items-center gap-3 rounded-2xl px-2 py-2 text-left transition-colors hover:bg-muted focus-visible:bg-muted focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
          >
            <span
              className={cn(
                'flex h-9 w-11 shrink-0 items-center justify-center rounded-md text-[13px] leading-[1.5] font-bold text-ink tabular-nums',
                c.share_pct >= 70 ? 'bg-error-soft' : 'bg-lavender',
              )}
              title={`${num(c.findings)} ${plural(c.findings, ['замечание', 'замечания', 'замечаний'])} на ${num(c.checked)} ${plural(c.checked, NOTICES)}`}
            >
              {num(c.findings / Math.max(c.checked, 1), 1)}
            </span>
            <span className="flex min-w-0 flex-1 flex-col leading-[1.5]">
              <span className="truncate text-[13px] font-semibold text-ink">{c.customer}</span>
              <span className="truncate text-[12px] text-muted-foreground">
                с замечаниями {num(c.share_pct, 1)} % · {num(c.checked)} {plural(c.checked, ['проверена', 'проверены', 'проверено'])}
              </span>
            </span>
            <ArrowIcon className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" />
          </button>
        </li>
      ))}
    </ul>
  )
}

const MONTHS = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

/** Доля пакетов с ошибками по месяцам (как на макете): последний месяц — акцентом */
export function MonthsChart({ months }: { months: EisStats['by_month'] }) {
  const rows = months.filter((m) => /^\d{4}-\d{2}$/.test(m.month)).slice(-12)
  if (!rows.length) return <p className="py-6 text-[13px] text-muted-foreground">Нет дат публикации</p>
  return (
    <div className="flex min-h-[260px] flex-1 items-end gap-2" role="list">
      {rows.map((m, i) => {
        const last = i === rows.length - 1
        const pctLabel = `${Math.round(m.share_errors * 100)} %`
        return (
          <div
            key={m.month}
            role="listitem"
            className="flex min-w-0 flex-1 flex-col items-center gap-1.5"
            title={`${pctLabel} с ошибками · ${m.checked} ${plural(m.checked, NOTICES)}`}
          >
            {last ? (
              <span className="rounded-md bg-ink px-[9px] py-[5px] text-[12px] leading-[1.5] font-bold text-lavender">{pctLabel}</span>
            ) : (
              <span className="text-[11px] leading-[1.5] font-medium text-muted-foreground">{pctLabel}</span>
            )}
            <div className="flex h-[200px] w-[30px] flex-col justify-end overflow-hidden rounded-[15px] bg-muted">
              <div
                className={cn('w-full rounded-[15px]', last ? 'bg-primary' : 'bg-ink')}
                style={{ height: `${Math.max(m.share_errors * 100, 3)}%` }}
              />
            </div>
            <span className={cn('text-[12px] leading-[1.5] font-semibold', last ? 'text-ink' : 'text-muted-foreground')}>
              {MONTHS[Number(m.month.slice(5)) - 1]}
            </span>
          </div>
        )
      })}
    </div>
  )
}

/** Чаще всего устаревшие НПА: число закупок, обозначение, замена */
export function OldNorms({ norms }: { norms: EisStats['old_norms']['top'] }) {
  if (!norms.length) return <p className="py-4 text-[13px] text-muted-foreground">Отменённых и заменённых НПА не нашли</p>
  return (
    <ul className="flex flex-col">
      {norms.slice(0, 6).map((n, i) => (
        <li key={n.code} className="flex items-center gap-3 py-2">
          <span
            className={cn(
              'flex h-9 w-11 shrink-0 items-center justify-center rounded-md text-[13px] leading-[1.5] font-bold text-ink tabular-nums',
              i === 0 || n.status === 'cancelled' ? 'bg-error-soft' : 'bg-lavender',
            )}
            title="закупок с этим НПА"
          >
            {num(n.packages)}
          </span>
          <span className="flex min-w-0 flex-1 flex-col leading-[1.5] font-semibold">
            <span className="truncate text-[13px] text-ink">{n.code}</span>
            {n.replaced_by ? (
              <span className="truncate text-[12px] text-primary">→ {n.replaced_by}</span>
            ) : (
              <span className="text-[12px] text-error">отменён без замены</span>
            )}
          </span>
        </li>
      ))}
    </ul>
  )
}
