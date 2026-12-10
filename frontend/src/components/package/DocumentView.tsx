import { Fragment, useEffect, useRef, type ReactNode } from 'react'

import type { Decision, DocSegment, FindingCard, JobFile, SegmentMark, WrittenPlace } from '@/api/types'
import { ChevronIcon } from '@/components/icons'
import { Skeleton } from '@/components/ui/skeleton'
import { shortWithExt } from '@/lib/format'
import { cn } from '@/lib/utils'
import { FindingDetail } from './FindingDetail'

/** Как открывается замечание: справа отдельной панелью (А) или прямо под абзацем (Б). См. docs/ab-test.md */
export type FindingMode = 'panel' | 'inline'

const isError = (m: SegmentMark) => m.severity === 'error'
const looksLikeHeading = (t: string) => t.length > 0 && t.length < 120 && !/[.;:,]$/.test(t)

function Highlight({
  seg,
  marks,
  selectedId,
  mode,
  expanded,
  onSelect,
}: {
  seg: DocSegment
  marks: SegmentMark[]
  selectedId: string | null
  mode: FindingMode
  /** в сценарии Б: замечание этого абзаца раскрыто под ним */
  expanded: boolean
  onSelect: (findingId: string) => void
}) {
  // цвет абзаца — по самому серьёзному замечанию: ошибка красная, «проверить» фиолетовая
  const error = marks.some(isError)
  const active = marks.some((m) => m.finding_id === selectedId)
  return (
    // клик по абзацу — для мыши; с клавиатуры замечание выбирают кнопкой с номером
    <div
      onClick={() => onSelect((marks.find((m) => m.finding_id === selectedId) ?? marks[0]).finding_id)}
      className={cn(
        'flex w-full cursor-pointer items-start gap-2.5 rounded-[14px] px-3 py-2.5 text-left transition-shadow',
        error ? 'bg-error-soft' : 'bg-accent-soft',
        active && (error ? 'ring-2 ring-error/60' : 'ring-2 ring-primary/60'),
      )}
    >
      <p className="min-w-0 flex-1 text-[13px] leading-[1.5] whitespace-pre-line text-ink">{seg.text}</p>
      <div className="flex shrink-0 items-center gap-1">
        <div className="flex flex-col gap-1">
          {marks.map((m) => (
            <button
              key={m.finding_id}
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onSelect(m.finding_id)
              }}
              aria-label={`Замечание ${m.n}`}
              className={cn(
                'flex size-[22px] items-center justify-center rounded-full text-[11px] leading-[1.5] font-bold text-white',
                'focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-1 focus-visible:outline-none',
                isError(m) ? 'bg-error' : 'bg-primary',
                m.decision === 'accepted' && 'opacity-60',
              )}
            >
              {m.n}
            </button>
          ))}
        </div>
        {mode === 'inline' && (
          // стрелка справа — раскрыть/свернуть замечание под абзацем (сценарий Б)
          <ChevronIcon
            aria-hidden
            className={cn('size-4 shrink-0 text-muted-foreground transition-transform', expanded && 'rotate-180')}
          />
        )}
      </div>
    </div>
  )
}

export function DocumentView({
  file,
  segments,
  loading,
  error,
  selectedId,
  focusSegment,
  onSelect,
  mode = 'panel',
  inline,
}: {
  file: JobFile | undefined
  segments: DocSegment[] | undefined
  loading: boolean
  error: Error | null
  selectedId: string | null
  /** абзац, к которому прокрутить (выбрали замечание или перешли по ссылке «что написано») */
  focusSegment: string | null
  onSelect: (findingId: string) => void
  mode?: FindingMode
  /** сценарий Б: карточку выбранного замечания и обработчики, чтобы раскрыть её под абзацем */
  inline?: {
    finding: FindingCard | undefined
    onOpenPlace: (w: WrittenPlace) => void
    onDecide: (decision: Decision, comment?: string) => Promise<unknown>
    pending: boolean
  }
}) {
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!focusSegment || !segments) return
    const el = scroller.current?.querySelector(`[data-segment="${CSS.escape(focusSegment)}"]`)
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [focusSegment, segments])

  const pages = segments?.map((s) => s.page).filter((p): p is number => p != null) ?? []
  const focusPage = segments?.find((s) => s.segment_id === focusSegment)?.page ?? pages[0]
  const pageLabel = pages.length ? `стр. ${focusPage} из ${Math.max(...pages)}` : null

  let body: ReactNode
  if (!file) body = null
  else if (file.status === 'skipped_graphic' || file.status === 'failed') {
    body = (
      <div className="rounded-[14px] bg-muted px-4 py-3 text-[13px] leading-[1.5] text-ink">
        {file.status === 'skipped_graphic'
          ? 'Это скан: текста в файле нет, поэтому его не проверяли. Проверка прошла по остальным файлам пакета.'
          : `Файл не удалось прочитать${file.note ? `: ${file.note}` : ''}.`}
      </div>
    )
  } else if (error) {
    body = <p className="text-[13px] text-error">Не удалось загрузить текст: {error.message}</p>
  } else if (loading || !segments) {
    body = Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12 w-full rounded-[14px]" />)
  } else {
    // Разбор файла иногда кладёт в section сам пункт («2.3. Мощность — 0,4 МВт.»), поэтому
    // заголовком считаем только то, что на него похоже: коротко, без точки в конце, без замечаний.
    // сценарий Б: под каким абзацем раскрыть выбранное замечание — первый его абзац в этом файле
    const expandedAnchor =
      mode === 'inline' && inline?.finding
        ? (segments.find((s) =>
            s.marks.some((m) => m.decision !== 'dismissed' && m.finding_id === inline.finding?.finding_id),
          )?.segment_id ?? null)
        : null

    const nodes: ReactNode[] = []
    let lastHeading = ''
    segments.forEach((s, i) => {
      const marks = s.marks.filter((m) => m.decision !== 'dismissed')
      const section = s.section.trim()
      const selfHeading = s.text.trim() === section && !marks.length && looksLikeHeading(section)
      const sectionHeading = !selfHeading && section && section !== lastHeading && looksLikeHeading(section)
      if (selfHeading || sectionHeading) lastHeading = section
      const h3 = cn('text-[17px] leading-[1.5] font-semibold text-ink', i > 0 && 'pt-3')
      if (selfHeading) {
        nodes.push(
          <h3 key={s.segment_id} data-segment={s.segment_id} className={h3}>
            {s.text}
          </h3>,
        )
        return
      }
      const expanded = s.segment_id === expandedAnchor
      nodes.push(
        <Fragment key={s.segment_id}>
          {sectionHeading && <h3 className={h3}>{section}</h3>}
          <div data-segment={s.segment_id} className="flex w-full flex-col gap-2 scroll-my-6">
            {marks.length ? (
              <Highlight seg={s} marks={marks} selectedId={selectedId} mode={mode} expanded={expanded} onSelect={onSelect} />
            ) : (
              <p className="text-[13px] leading-[1.5] whitespace-pre-line text-ink">{s.text}</p>
            )}
            {expanded && inline?.finding && (
              <FindingDetail
                finding={inline.finding}
                onOpenPlace={inline.onOpenPlace}
                onDecide={inline.onDecide}
                pending={inline.pending}
              />
            )}
          </div>
        </Fragment>,
      )
    })
    body = nodes
  }

  return (
    <article
      ref={scroller}
      aria-label="Текст документа"
      className="flex min-w-0 flex-1 flex-col gap-3 overflow-y-auto rounded-3xl bg-card px-9 py-6"
    >
      <div className="flex items-center pb-1.5 leading-[1.5]">
        <p className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink" title={file?.name}>
          {file ? shortWithExt(file.short, file.name) : ''}
        </p>
        {pageLabel && <p className="shrink-0 text-[12px] text-muted-foreground">{pageLabel}</p>}
      </div>
      {body}
    </article>
  )
}
