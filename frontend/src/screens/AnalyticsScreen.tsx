import { useNavigate, useSearchParams } from 'react-router'

import { ApiError } from '@/api/client'
import { useEisStats } from '@/api/queries'
import {
  Card,
  CardSkeleton,
  ConclusionCard,
  CustomersList,
  MonthsChart,
  OldNorms,
  TypeBars,
} from '@/components/analytics/AnalyticsCards'
import { BellIcon, FilterIcon, XIcon } from '@/components/icons'
import { ALL, FilterSelect } from '@/components/packages/FilterSelect'
import { KpiCard } from '@/components/packages/KpiCard'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useEisQuery } from '@/lib/eis'
import { FILES, NOTICES, num, plural } from '@/lib/format'

/**
 * Сколько времени специалиста экономит ревизор на одном пакете — базовый сценарий из
 * docs/economics-and-market.md («даже скромная экономия 30 минут на пакет»). Цифра — оценка, не замер.
 */
const MINUTES_SAVED_PER_PACKAGE = 30

const YEARS = ['2026', '2025'].map((y) => ({ value: y, label: y }))
const FILTER_KEYS = ['year', 'method'] as const

export function AnalyticsScreen() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const query = useEisQuery()
  const stats = useEisStats(query)
  // способы закупки — из полного среза, чтобы список не сжимался до выбранного
  const all = useEisStats({})
  const s = stats.data
  const filtered = FILTER_KEYS.some((k) => params.has(k))

  function setParam(key: (typeof FILTER_KEYS)[number], value: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (value === ALL) next.delete(key)
        else next.set(key, value)
        return next
      },
      { replace: true },
    )
  }

  function openNotices(extra: Record<string, string> = {}) {
    const next = new URLSearchParams()
    for (const k of FILTER_KEYS) {
      const v = params.get(k)
      if (v) next.set(k, v)
    }
    for (const [k, v] of Object.entries(extra)) next.set(k, v)
    const q = next.toString()
    navigate(`/analytics/notices${q ? `?${q}` : ''}`)
  }

  const noData = stats.error instanceof ApiError && stats.error.status === 404
  const hours = s ? Math.round((s.checked * MINUTES_SAVED_PER_PACKAGE) / 60) : undefined

  return (
    <div className="flex flex-1 flex-col gap-4">
      <header className="flex items-center gap-2.5">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <h1 className="text-[30px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">Аналитика ЕИС</h1>
          <p className="truncate text-[13px] leading-[1.5] text-muted-foreground">
            Закупки 44-ФЗ с zakupki.gov.ru, проверенные ревизором
            {s && ` · посчитано ${new Date(s.generated_at).toLocaleDateString('ru-RU')}`}
          </p>
        </div>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label="Уведомления"
              className="flex size-10 shrink-0 items-center justify-center rounded-full bg-card text-ink hover:bg-white/70"
            >
              <BellIcon className="size-4" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Новых уведомлений нет</TooltipContent>
        </Tooltip>
        <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-lavender text-[13px] font-bold text-primary">
          ИА
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1.5 pr-1.5 text-[13px] leading-[1.5] font-semibold text-primary">
          <FilterIcon className="size-4" />
          Срез
        </div>
        <FilterSelect tone="soft" label="Год" allLabel="Все годы" value={query.year ?? ALL} options={YEARS} onChange={(v) => setParam('year', v)} />
        <FilterSelect
          tone="soft"
          label="Способ"
          allLabel="Все способы"
          value={query.method ?? ALL}
          options={(all.data?.methods ?? []).map((m) => ({ value: m.method, label: m.method }))}
          onChange={(v) => setParam('method', v)}
        />
        {filtered && (
          <button
            type="button"
            onClick={() => setParams({}, { replace: true })}
            className="flex items-center gap-1.5 px-2 text-[13px] leading-[1.5] font-semibold text-primary hover:underline"
          >
            <XIcon className="size-4" />
            Сбросить
          </button>
        )}
      </div>

      {noData ? (
        <div className="flex flex-col items-start gap-2 rounded-3xl bg-card p-8 text-[14px]">
          <p className="font-semibold text-ink">Выгрузки ЕИС пока нет</p>
          <p className="text-muted-foreground">
            Скачайте и проверьте закупки: <code className="rounded bg-muted px-1.5 py-0.5">python -m reviser.eis search / download / check</code>
          </p>
        </div>
      ) : stats.error && !s ? (
        <div className="flex flex-col items-start gap-2 rounded-3xl bg-error-soft p-6 text-[13px]">
          <p className="font-semibold text-ink">Не удалось загрузить аналитику</p>
          <p className="text-muted-foreground">{stats.error.message}</p>
          <button type="button" onClick={() => stats.refetch()} className="font-semibold text-primary hover:underline">
            Повторить
          </button>
        </div>
      ) : (
        <>
          <section className="flex gap-3.5" aria-label="Итоги">
            <KpiCard
              tone="soft"
              title="ЗАКУПОК В ВЫГРУЗКЕ"
              value={s && num(s.notices.total)}
              caption={s ? `${num(s.files.total)} ${plural(s.files.total, FILES)} · проверено ${num(s.checked)}` : ' '}
              onOpen={() => openNotices()}
              actionLabel="Показать проверенные закупки"
            />
            <KpiCard
              tone="accent"
              title="С ОШИБКАМИ"
              value={s && `${num(s.with_errors_pct)} %`}
              caption={s ? `${num(s.with_errors)} ${plural(s.with_errors, NOTICES)} из ${num(s.checked)}` : ' '}
              onOpen={() => openNotices()}
              actionLabel="Показать закупки — сначала с ошибками"
            />
            <KpiCard
              title="ОШИБОК НА ПАКЕТ"
              value={s && num(s.findings_per_package, 1)}
              caption={s ? `${num(s.findings_total)} ${plural(s.findings_total, ['замечание', 'замечания', 'замечаний'])} всего` : ' '}
            />
            <KpiCard
              title="СЭКОНОМЛЕНО ЧАСОВ"
              value={hours !== undefined ? num(hours) : undefined}
              caption={`оценка: ${MINUTES_SAVED_PER_PACKAGE} мин на пакет`}
            />
          </section>

          <div className="flex items-stretch gap-3.5">
            <Card
              title="Частота типов ошибок"
              aside="доля проверенных закупок · нажмите, чтобы открыть"
              className="flex-1"
            >
              {s ? <TypeBars types={s.types} onOpen={(type) => openNotices({ type })} /> : <CardSkeleton rows={6} />}
            </Card>
            <div className="flex w-[400px] shrink-0 flex-col gap-3.5">
              <ConclusionCard stats={s} onOpen={(type) => openNotices({ type })} />
              <Card title="Топ заказчиков" aside="замечаний на закупку" className="flex-1">
                {s ? <CustomersList customers={s.customers} onOpen={(customer) => openNotices({ customer })} /> : <CardSkeleton rows={4} />}
              </Card>
            </div>
          </div>

          <div className="flex items-stretch gap-3.5">
            <Card title="Доля пакетов с ошибками по месяцам" className="flex-1">
              {s ? <MonthsChart months={s.by_month} /> : <CardSkeleton rows={4} />}
            </Card>
            <Card title="Чаще всего устаревшие НПА" className="w-[400px] shrink-0">
              {s ? <OldNorms norms={s.old_norms.top} /> : <CardSkeleton rows={4} />}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
