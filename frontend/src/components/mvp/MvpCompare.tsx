import { useState } from 'react'

import { cn } from '@/lib/utils'

// Демо-данные таблицы сравнения (Figma: MVP · S3). С бэкендом — из /api/jobs/{id}/matrix.
const FILES = ['Описание объекта', 'Прил. 2 Котельная', 'Прил. 3 ЛОС']

type Cell = { value: string; where: string } | null
type Row = { param: string; cells: Cell[]; verdict: string; ok: boolean }

const ROWS: Row[] = [
  {
    param: 'Срок гарантийного ремонта',
    cells: [
      { value: '20 календарных дней', where: 'п. 7.2' },
      { value: '20 календарных дней', where: 'п. 3.5' },
      { value: '14 рабочих дней', where: 'п. 6.1' },
    ],
    verdict: 'разные виды дней',
    ok: false,
  },
  {
    param: 'Мощность котельной',
    cells: [{ value: '0,4 МВт', where: 'п. 2.3' }, { value: '3 × 0,1 = 0,3 МВт', where: 'п. 3.1' }, null],
    verdict: 'не сходится',
    ok: false,
  },
  {
    param: 'Производительность ЛОС',
    cells: [{ value: '11,0 м³/сут', where: 'п. 3.1' }, null, { value: '5,0 м³/сут', where: 'п. 1.2' }],
    verdict: 'разные значения',
    ok: false,
  },
  {
    param: 'Высота помещений',
    cells: [{ value: 'не менее 2,75 м', where: 'п. 4.2' }, { value: 'не менее 2,70 м', where: 'п. 3.4' }, null],
    verdict: 'разные значения',
    ok: false,
  },
  {
    param: 'Срок замены оборудования',
    cells: [{ value: '20 календарных дней', where: 'п. 7.3' }, null, { value: 'не более 30 дней', where: 'п. 2.4' }],
    verdict: 'разные сроки',
    ok: false,
  },
  {
    param: 'Гарантийный срок',
    cells: [{ value: '24 мес.', where: 'п. 6.1' }, { value: '24 мес.', where: 'п. 7.1' }, { value: '24 мес.', where: 'п. 5.1' }],
    verdict: 'совпадает',
    ok: true,
  },
  {
    param: 'Срок поставки',
    cells: [
      { value: 'до 31.08.2026', where: 'п. 1.4' },
      { value: 'до 31.08.2026', where: 'п. 2.1' },
      { value: 'до 31.08.2026', where: 'п. 1.3' },
    ],
    verdict: 'совпадает',
    ok: true,
  },
]

const GRID = 'grid grid-cols-[minmax(180px,1.4fr)_repeat(3,minmax(0,1fr))_140px] gap-3 items-center'

const CHIPS = [
  { id: 'all', label: 'Все' },
  { id: 'diff', label: 'Расходятся' },
  { id: 'same', label: 'Совпадают' },
] as const

export function MvpCompare() {
  const [filter, setFilter] = useState<'all' | 'diff' | 'same'>('all')
  const rows = ROWS.filter((r) => (filter === 'all' ? true : filter === 'diff' ? !r.ok : r.ok))

  return (
    <article className="flex h-full min-w-0 flex-1 flex-col gap-3 overflow-auto rounded-[24px] bg-card px-9 py-6">
      <div className="flex items-center gap-4 pb-1.5">
        <h2 className="min-w-0 flex-1 text-[15px] font-semibold text-ink">
          Таблица сравнения: {ROWS.length} требований встречаются в нескольких файлах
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

      <div className="min-w-[760px]">
        <div className={cn(GRID, 'px-1 pb-2 text-[12px] font-semibold text-muted-foreground')}>
          <span>Требование</span>
          {FILES.map((f) => (
            <span key={f} className="truncate">
              {f}
            </span>
          ))}
          <span>Итог</span>
        </div>

        <div className="flex flex-col gap-2">
          {rows.map((r) => (
            <div key={r.param} className={cn(GRID, 'rounded-[16px] py-1')}>
              <span className="px-1 text-[14px] font-semibold text-ink">{r.param}</span>
              {r.cells.map((c, i) =>
                c ? (
                  <div
                    key={i}
                    className={cn('flex flex-col gap-0.5 rounded-[12px] px-3 py-2', r.ok ? 'bg-tile' : 'bg-error-soft')}
                  >
                    <span className="text-[13px] font-medium text-ink">{c.value}</span>
                    <span className="text-[11px] text-muted-foreground">{c.where}</span>
                  </div>
                ) : (
                  <div key={i} className="px-3 py-2 text-[12px] text-muted-foreground">
                    нет в файле
                  </div>
                ),
              )}
              <span
                className={cn(
                  'w-fit rounded-full px-2.5 py-1 text-[12px] font-semibold text-white',
                  r.ok ? 'bg-[#3cb371]' : 'bg-error',
                )}
              >
                {r.verdict}
              </span>
            </div>
          ))}
        </div>
      </div>
    </article>
  )
}
