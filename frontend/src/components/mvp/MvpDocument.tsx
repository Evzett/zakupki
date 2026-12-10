import { Fragment, useEffect, useRef, type ReactNode } from 'react'

import type { Decision, DocSegment, FindingCard, JobFile, NormItem, SegmentMark, WrittenPlace } from '@/api/types'
import { ChevronIcon } from '@/components/icons'
import { Skeleton } from '@/components/ui/skeleton'
import { kindLabel, shortWithExt } from '@/lib/format'
import { cn } from '@/lib/utils'
import { MvpFindingCard } from './MvpFindingCard'

const isError = (m: SegmentMark) => m.severity === 'error'
const looksLikeHeading = (t: string) => t.length > 0 && t.length < 120 && !/[.;:,]$/.test(t)

/** Серая строка под абзацем: «Не сходится с: …» или замена НПА (Figma: node 130:150) */
function remarkSubtitle(f: FindingCard, openFile: string | null, norms: NormItem[] | undefined): string {
  if (f.type.startsWith('norm_')) {
    const code = f.title_raw.split(':')[0].trim()
    const norm = norms?.find((n) => n.code === code)
    if (norm?.replaced_by) return `${code} не действует · заменён на ${norm.replaced_by}`
    return kindLabel(f.kind_ru)
  }
  const other = f.what_written.find((w) => w.file !== openFile) ?? f.what_written[0]
  if (!other) return kindLabel(f.kind_ru)
  return `Не сходится с: ${[other.short, other.where].filter(Boolean).join(', ')}`
}

export function MvpDocument({
  file,
  segments,
  loading,
  error,
  findings,
  norms,
  selectedId,
  focusSegment,
  expanded,
  onToggle,
  onToggleExpand,
  onOpenPlace,
  onDecide,
  pending,
}: {
  file: JobFile | undefined
  segments: DocSegment[] | undefined
  loading: boolean
  error: Error | null
  findings: FindingCard[] | undefined
  norms: NormItem[] | undefined
  /** раскрытое замечание (сценарий Б) */
  selectedId: string | null
  focusSegment: string | null
  /** «Развернуть» — документ на всю ширину, список файлов скрыт */
  expanded: boolean
  onToggle: (findingId: string) => void
  onToggleExpand: () => void
  onOpenPlace: (w: WrittenPlace) => void
  onDecide: (decision: Decision, comment?: string) => Promise<unknown>
  pending: boolean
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

  const selectedFinding = findings?.find((f) => f.finding_id === selectedId && f.decision !== 'dismissed')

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
    // куда раскрыть карточку — первый абзац выбранного замечания в этом файле
    const anchor = selectedFinding
      ? (segments.find((s) => s.marks.some((m) => m.decision !== 'dismissed' && m.finding_id === selectedFinding.finding_id))
          ?.segment_id ?? null)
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

      if (!marks.length) {
        nodes.push(
          <Fragment key={s.segment_id}>
            {sectionHeading && <h3 className={h3}>{section}</h3>}
            <p data-segment={s.segment_id} className="w-full scroll-my-6 text-[13px] leading-5 text-ink">
              {s.text}
            </p>
          </Fragment>,
        )
        return
      }

      // абзац с замечанием: цветная плашка + шеврон, под ней — карточка (Б) и серая подпись
      const first = marks.find((m) => m.finding_id === selectedId) ?? marks[0]
      const topFinding = findings?.find((f) => f.finding_id === first.finding_id)
      const isExpanded = s.segment_id === anchor
      const error = marks.some(isError)
      nodes.push(
        <Fragment key={s.segment_id}>
          {sectionHeading && <h3 className={h3}>{section}</h3>}
          <div data-segment={s.segment_id} className="flex w-full scroll-my-6 flex-col gap-1">
            <div className="flex w-full flex-col overflow-hidden rounded-[14px]">
              <button
                type="button"
                onClick={() => onToggle(first.finding_id)}
                className={cn(
                  'flex w-full items-center gap-3 px-3 py-2.5 text-left',
                  error ? 'bg-error-soft' : 'bg-accent-soft',
                )}
              >
                <span className="min-w-0 flex-1 text-[13px] leading-5 text-ink">{s.text}</span>
                <ChevronIcon
                  aria-hidden
                  className={cn(
                    'size-5 shrink-0 text-muted-foreground transition-transform',
                    isExpanded && 'rotate-180',
                  )}
                />
              </button>
              {isExpanded && selectedFinding && (
                <MvpFindingCard
                  finding={selectedFinding}
                  onOpenPlace={onOpenPlace}
                  onDecide={onDecide}
                  pending={pending}
                />
              )}
            </div>
            {topFinding && (
              <p className="text-[12px] leading-[18px] text-muted-foreground">
                {remarkSubtitle(topFinding, file?.name ?? null, norms)}
              </p>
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
      className={cn(
        'flex h-full min-w-0 flex-col gap-3 overflow-y-auto rounded-[24px] bg-card px-9 py-6',
        expanded ? 'w-full' : 'flex-1',
      )}
    >
      <div className="flex items-center gap-4 pb-1.5">
        <p className="min-w-0 truncate text-[13px] font-semibold text-ink" title={file?.name}>
          {file ? shortWithExt(file.short, file.name) : ''}
        </p>
        <span className="h-px flex-1" />
        {pageLabel && <p className="shrink-0 text-[12px] text-muted-foreground">{pageLabel}</p>}
        <button
          type="button"
          onClick={onToggleExpand}
          className="shrink-0 text-[12px] font-semibold text-primary hover:underline"
        >
          {expanded ? '⤡ Свернуть' : '⤢ Развернуть'}
        </button>
      </div>
      {body}
    </article>
  )
}
