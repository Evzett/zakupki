import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { useFilters, usePackages, useSummary } from '@/api/queries'
import type { PackagesQuery, Period } from '@/api/types'
import { BellIcon, FilterIcon, SearchIcon, UploadIcon, XIcon } from '@/components/icons'
import { ALL, FilterSelect } from '@/components/packages/FilterSelect'
import { KpiCard } from '@/components/packages/KpiCard'
import { PackagesTable } from '@/components/packages/PackagesTable'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { plural } from '@/lib/format'

const PERIODS: { value: Period; label: string }[] = [
  { value: 'today', label: 'За сегодня' },
  { value: 'week', label: 'За неделю' },
  { value: 'month', label: 'За месяц' },
  { value: 'all', label: 'За всё время' },
]

const FILTER_KEYS = ['status', 'customer', 'object', 'period', 'q'] as const

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

export function PackagesScreen() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const query: PackagesQuery = {
    status: params.get('status') ?? undefined,
    customer: params.get('customer') ?? undefined,
    object: params.get('object') ?? undefined,
    period: (params.get('period') as Period | null) ?? 'all',
    q: params.get('q') ?? undefined,
  }

  // поиск пишем в адрес с задержкой, чтобы не дёргать сервер на каждую букву
  const [search, setSearch] = useState(query.q ?? '')
  const debounced = useDebounced(search.trim(), 300)
  useEffect(() => {
    setParams(
      (prev) => {
        if ((prev.get('q') ?? '') === debounced) return prev
        const next = new URLSearchParams(prev)
        if (debounced) next.set('q', debounced)
        else next.delete('q')
        return next
      },
      { replace: true },
    )
  }, [debounced, setParams])

  function setParam(key: (typeof FILTER_KEYS)[number], value: string | undefined) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (!value || value === ALL) next.delete(key)
        else next.set(key, value)
        return next
      },
      { replace: true },
    )
  }

  function applyKpi(status: string, period?: Period) {
    setParams(period ? { status, period } : { status }, { replace: true })
    setSearch('')
  }

  const list = usePackages(query)
  const summary = useSummary()
  const filters = useFilters()
  const s = summary.data
  const filtered = FILTER_KEYS.some((k) => params.has(k))

  return (
    <div className="flex flex-1 flex-col gap-4">
      <header className="flex items-center gap-2.5">
        <div className="flex min-w-0 flex-1 flex-col gap-1 whitespace-nowrap">
          <h1 className="text-[30px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">Пакеты</h1>
          <p className="text-[13px] leading-[1.5] text-muted-foreground">Проверка пакетов ТЗ перед публикацией в ЕИС</p>
        </div>
        <label className="flex h-10 w-[250px] shrink-0 cursor-text items-center gap-2.5 rounded-full bg-card px-4 focus-within:ring-2 focus-within:ring-primary">
          <SearchIcon className="size-4 shrink-0 text-muted-foreground" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по пакетам"
            aria-label="Поиск по названию, номеру закупки и заказчику"
            className="min-w-0 flex-1 bg-transparent text-[13px] leading-[1.5] text-ink outline-none placeholder:text-muted-foreground [&::-webkit-search-cancel-button]:hidden"
          />
        </label>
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

      <section className="flex gap-3.5" aria-label="Итоги">
        <KpiCard
          tone="accent"
          title="ЕСТЬ ОШИБКИ"
          value={s?.has_errors}
          caption={s ? `${plural(s.has_errors, ['пакет ждёт', 'пакета ждут', 'пакетов ждут'])} вашего решения` : ' '}
          active={query.status === 'has_errors'}
          onOpen={() => applyKpi('has_errors')}
          actionLabel="Показать пакеты с ошибками"
        />
        <KpiCard
          title="ПРОВЕРЯЮТСЯ"
          value={s?.checking}
          caption="результат через 1–2 минуты"
          active={query.status === 'checking'}
          onOpen={() => applyKpi('checking')}
          actionLabel="Показать пакеты на проверке"
        />
        <KpiCard
          tone="soft"
          title="БЕЗ ОШИБОК"
          value={s?.clean_week}
          caption="за эту неделю"
          active={query.status === 'clean' && query.period === 'week'}
          onOpen={() => applyKpi('clean', 'week')}
          actionLabel="Показать пакеты без ошибок за неделю"
        />
        <KpiCard
          title="УСТАРЕВШИХ НПА"
          value={s?.norms_bad}
          caption={
            s
              ? s.norms_bad
                ? `в ${s.norms_bad_packages} ${plural(s.norms_bad_packages, ['пакете', 'пакетах', 'пакетах'])} — нужна замена`
                : 'все ссылки действуют'
              : ' '
          }
          onOpen={() => navigate('/norms')}
          actionLabel="Открыть базу НПА"
        />
      </section>

      <section className="flex flex-1 flex-col gap-3.5 overflow-x-auto rounded-3xl bg-card px-5 pt-5 pb-3.5" aria-label="Все пакеты">
        <div className="flex items-center gap-2.5">
          <h2 className="min-w-0 flex-1 text-[18px] leading-[1.5] font-semibold text-ink">Все пакеты</h2>
          <Button asChild size="pill">
            <Link to="/new">
              <UploadIcon className="size-4" />
              Загрузить пакет
            </Link>
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 pr-1.5 text-[13px] leading-[1.5] font-semibold text-primary">
            <FilterIcon className="size-4" />
            Фильтры
          </div>
          <FilterSelect
            label="Статус"
            allLabel="Все статусы"
            value={query.status ?? ALL}
            options={(filters.data?.statuses ?? []).map((x) => ({ value: x.id, label: x.label }))}
            onChange={(v) => setParam('status', v)}
          />
          <FilterSelect
            label="Заказчик"
            allLabel="Все заказчики"
            value={query.customer ?? ALL}
            options={(filters.data?.customers ?? []).map((x) => ({ value: x, label: x }))}
            onChange={(v) => setParam('customer', v)}
          />
          <FilterSelect
            label="Загружен"
            value={query.period ?? 'all'}
            options={PERIODS}
            onChange={(v) => setParam('period', v)}
          />
          <FilterSelect
            label="Объект"
            allLabel="Все объекты"
            value={query.object ?? ALL}
            options={(filters.data?.objects ?? []).map((x) => ({ value: x, label: x.charAt(0).toUpperCase() + x.slice(1) }))}
            onChange={(v) => setParam('object', v)}
          />
          <button
            type="button"
            onClick={() => {
              setParams({}, { replace: true })
              setSearch('')
            }}
            className="flex items-center gap-1.5 rounded-full py-1 pr-1 pl-1.5 text-[13px] leading-[1.5] font-semibold text-primary hover:underline"
          >
            <XIcon className="size-4" />
            Сбросить
          </button>
        </div>

        <PackagesTable
          items={list.data?.items}
          loading={list.isPending}
          error={list.error}
          onRetry={() => list.refetch()}
          filtered={filtered}
        />
      </section>
    </div>
  )
}
