import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'

import type { Decision, DocSegment, FindingCard, JobFile, NormItem, SegmentMark, WrittenPlace } from '@/api/types'
import { ChevronIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { kindLabel, shortWithExt } from '@/lib/format'
import { cn } from '@/lib/utils'
import { MvpFindingCard } from './MvpFindingCard'

const isError = (m: SegmentMark) => m.severity === 'error'
const looksLikeHeading = (t: string) => t.length > 0 && t.length < 120 && !/[.;:,]$/.test(t)

/** Серая строка под абзацем: «Не сходится с: …» или замена НПА (Figma: node 130:150) */
function remarkSubtitle(
  f: FindingCard,
  openFile: string | null,
  norms: NormItem[] | undefined,
  segmentId: string,
): string {
  if (f.type.startsWith('norm_')) {
    const code = f.title_raw.split(':')[0].trim()
    const norm = norms?.find((n) => n.code === code)
    if (norm?.replaced_by) return `${code} не действует · заменён на ${norm.replaced_by}`
    return kindLabel(f.kind_ru)
  }
  const other = f.what_written.find((w) => w.file !== openFile)
  if (other) return `Не сходится с: ${[other.short, other.where].filter(Boolean).join(', ')}`
  // противоречие внутри одного файла: ссылаемся на другой пункт, а не на самого себя
  const same = f.what_written.find((w) => w.segment_id !== segmentId)
  if (same?.where) return `Не сходится с ${same.where} этого же файла`
  return kindLabel(f.kind_ru)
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
  onEdit,
  justFixed,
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
  /** правка абзаца по двойному клику: замечание, сегмент, новый текст */
  onEdit: (findingId: string, segmentId: string, text: string) => Promise<unknown>
  /** только что исправленные замечания — зелёная подсветка на 3 с */
  justFixed: Set<string>
  pending: boolean
}) {
  const scroller = useRef<HTMLDivElement>(null)
  const [editing, setEditing] = useState<{ segment: string; text: string } | null>(null)
  const [edited, setEdited] = useState<Record<string, string>>({})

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
      const fixed = marks.some((m) => justFixed.has(m.finding_id))
      const text = edited[s.segment_id] ?? s.text
      const isEditing = editing?.segment === s.segment_id
      nodes.push(
        <Fragment key={s.segment_id}>
          {sectionHeading && <h3 className={h3}>{section}</h3>}
          <div data-segment={s.segment_id} className="flex w-full scroll-my-6 flex-col gap-1">
            <div className="flex w-full flex-col overflow-hidden rounded-[14px]">
              {isEditing ? (
                <div className="flex flex-col gap-2 bg-card p-2.5 ring-2 ring-primary ring-inset rounded-[14px]">
                  <Textarea
                    autoFocus
                    aria-label="Правка абзаца"
                    value={editing.text}
                    onChange={(e) => setEditing({ segment: s.segment_id, text: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation()
                        setEditing(null)
                      }
                    }}
                    className="min-h-16 text-[13px] leading-5"
                  />
                  <div className="flex items-center gap-2">
                    <Button
                      size="pill-sm"
                      disabled={pending || !editing.text.trim() || editing.text === text}
                      onClick={() => {
                        const t = editing.text.trim()
                        setEdited((prev) => ({ ...prev, [s.segment_id]: t }))
                        setEditing(null)
                        void onEdit(first.finding_id, s.segment_id, t)
                      }}
                    >
                      Сохранить
                    </Button>
                    <Button size="pill-sm" variant="soft" onClick={() => setEditing(null)}>
                      Отмена
                    </Button>
                    <span className="text-[12px] text-muted-foreground">Правка попадёт в Word в режиме рецензирования</span>
                  </div>
                </div>
              ) : (
              <button
                type="button"
                aria-expanded={isExpanded}
                title="Клик — замечание, двойной клик — править"
                onClick={(e) => {
                  if (e.detail > 1) return // второй клик двойного — не сворачиваем
                  onToggle(first.finding_id)
                }}
                onDoubleClick={() => setEditing({ segment: s.segment_id, text })}
                className={cn(
                  'flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors duration-700 hover:brightness-[0.97]',
                  fixed ? 'bg-[#eef9e8]' : isExpanded ? 'bg-muted' : error ? 'bg-error-soft' : 'bg-accent-soft',
                )}
              >
                <span className="min-w-0 flex-1 text-[13px] leading-5 text-ink">{text}</span>
                {fixed && (
                  <span className="shrink-0 rounded-full bg-[#78cf46] px-2.5 py-0.5 text-[12px] font-semibold text-white">
                    ✓ исправлено
                  </span>
                )}
                <ChevronIcon
                  aria-hidden
                  className={cn(
                    'size-5 shrink-0 text-muted-foreground transition-transform',
                    isExpanded && 'rotate-180',
                  )}
                />
              </button>
              )}
              {isExpanded && selectedFinding && !isEditing && (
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
                {remarkSubtitle(topFinding, file?.name ?? null, norms, s.segment_id)}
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
