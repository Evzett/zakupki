import { ChevronDown, ChevronRight } from 'lucide-react'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'

import type { DocSegment, FindingCard, JobFile, NormItem, SegmentMark } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { listMarkers, tableGrid, toUnits, unitSegments, type Unit } from '@/lib/docBlocks'
import { count, kindLabel, shortWithExt } from '@/lib/format'
import { cn } from '@/lib/utils'

const isError = (m: SegmentMark) => m.severity === 'error'
const looksLikeHeading = (t: string) => t.length > 0 && t.length < 120 && !/[.;:,]$/.test(t)
/** абзац — это сам заголовок раздела */
const isHeadingOnly = (s: DocSegment) => s.text.trim() === s.section.trim() && looksLikeHeading(s.section.trim())

/** Заголовки размеченного документа (ZAKUP-121): уровни 1–4, глубже — как четвёртый */
const HEADING_TAG = ['h2', 'h3', 'h4', 'h5'] as const
const HEADING_CLASS = [
  'text-[20px] leading-[1.4] font-bold',
  'text-[17px] leading-[1.45] font-semibold',
  'text-[15px] leading-[1.5] font-semibold',
  'text-[13px] leading-5 font-semibold',
]
const headingLevel = (level = 1) => Math.min(Math.max(level, 1), HEADING_TAG.length)
const headingClass = (level?: number) => HEADING_CLASS[headingLevel(level) - 1]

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
  focusTick,
  expanded,
  onToggle,
  onToggleExpand,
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
  /** замечание, открытое в панели справа (вариант А) */
  selectedId: string | null
  focusSegment: string | null
  /** меняется при каждом «Показать в документе» — прокрутить снова, даже если место то же */
  focusTick?: number
  /** «Развернуть» — документ на всю ширину, список файлов скрыт */
  expanded: boolean
  onToggle: (findingId: string) => void
  onToggleExpand: () => void
  /** правка абзаца по двойному клику: замечание, сегмент, новый текст */
  onEdit: (findingId: string, segmentId: string, text: string) => Promise<unknown>
  /** только что исправленные замечания — зелёная подсветка на 3 с */
  justFixed: Set<string>
  pending: boolean
}) {
  const scroller = useRef<HTMLDivElement>(null)
  const [editing, setEditing] = useState<{ segment: string; text: string } | null>(null)
  const [edited, setEdited] = useState<Record<string, string>>({})
  /** картинка, открытая крупно */
  const [zoom, setZoom] = useState<{ src: string; alt: string } | null>(null)
  /** абзацы раскрытых серых плашек «Без замечаний» (ZAKUP-109) */
  const [openedIn, setOpenedIn] = useState<{ file: string | undefined; ids: Set<string> }>({
    file: undefined,
    ids: new Set(),
  })
  // другой файл — все плашки снова свёрнуты
  const opened = openedIn.file === file?.name ? openedIn.ids : new Set<string>()
  const setOpened = (fn: (prev: Set<string>) => Set<string>) =>
    setOpenedIn((prev) => ({ file: file?.name, ids: fn(prev.file === file?.name ? prev.ids : new Set()) }))
  const scrolled = useRef<{ segment: string; segments: DocSegment[]; tick?: number } | null>(null)

  // прокрутить к абзацу; если он спрятан в свёрнутой плашке — сначала раскрыть её
  useEffect(() => {
    if (!focusSegment || !segments) return
    if (
      scrolled.current?.segment === focusSegment &&
      scrolled.current.segments === segments &&
      scrolled.current.tick === focusTick
    )
      return
    const root = scroller.current
    const el = root?.querySelector(`[data-segment="${CSS.escape(focusSegment)}"]`)
    if (el) {
      scrolled.current = { segment: focusSegment, segments, tick: focusTick }
      el.scrollIntoView({ block: 'center', behavior: 'smooth' })
      // место могло уже быть на экране — мигнуть обводкой, чтобы было видно, куда смотреть
      el.animate?.(
        [{ boxShadow: '0 0 0 4px rgba(114,105,227,0.55)' }, { boxShadow: '0 0 0 0 rgba(114,105,227,0)' }],
        { duration: 1400, easing: 'ease-out' },
      )
      return
    }
    const quiet = [...(root?.querySelectorAll<HTMLElement>('[data-quiet]') ?? [])]
      .map((b) => b.dataset.quiet!.split(' '))
      .find((ids) => ids.includes(focusSegment))
    const name = file?.name
    if (quiet)
      setOpenedIn((prev) => ({ file: name, ids: new Set([...(prev.file === name ? prev.ids : []), ...quiet]) }))
  }, [focusSegment, focusTick, segments, openedIn, file?.name])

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
    // решение берём из списка замечаний: он обновляется сразу после «Исправить» / «Не ошибка»
    const decisionOf = new Map(findings?.map((f) => [f.finding_id, f.decision]))
    // абзац остаётся отдельным блоком, пока у него есть открытое замечание; исправленное — пока горит зелёным
    // или открыто в панели; «не ошибка» уходит сразу
    // одно замечание с несколькими цитатами из одного абзаца даёт несколько одинаковых меток — оставляем одну,
    // иначе «N из M» и переключение по клику прыгали (5 из 5 → 1 из 5 → снова 5)
    const uniq = (marks: SegmentMark[]) => marks.filter((m, i) => marks.findIndex((x) => x.finding_id === m.finding_id) === i)
    const visibleMarks = (s: DocSegment) =>
      uniq(
        s.marks.filter((m) => {
          const d = decisionOf.get(m.finding_id) ?? m.decision
          if (d === 'dismissed') return false
          return d === 'open' || justFixed.has(m.finding_id) || m.finding_id === selectedId
        }),
      )
    const marksOf = new Map(segments.map((s) => [s.segment_id, visibleMarks(s)]))
    // места выбранного замечания в этом файле показываем отдельным блоком, даже если на абзаце нет его метки
    // (смысловой проход, вторая сторона противоречия). Иначе прокрутка раскрывала соседнюю серую плашку
    // «Без замечаний», и при каждом клике по карточкам в документе появлялись новые развёрнутые блоки
    if (selectedFinding) {
      const own = new Set(
        selectedFinding.what_written.filter((w) => w.file === file.name).map((w) => w.segment_id),
      )
      if (focusSegment) own.add(focusSegment)
      for (const id of own) {
        const marks = marksOf.get(id)
        if (marks && !marks.some((m) => m.finding_id === selectedFinding.finding_id))
          marksOf.set(id, [
            ...marks,
            { finding_id: selectedFinding.finding_id, severity: selectedFinding.severity, n: selectedFinding.n, decision: 'open' },
          ])
      }
    }
    const firstMark = (marks: SegmentMark[]) => marks.find((m) => m.finding_id === selectedId) ?? marks[0]
    // на одном абзаце бывает несколько замечаний: клик открывает следующее по кругу, а не всегда первое.
    // Закрывает панель только повторный клик по абзацу с единственным замечанием
    const pick = (marks: SegmentMark[]) => {
      const i = marks.findIndex((m) => m.finding_id === selectedId)
      return i < 0 || marks.length === 1 ? marks[0].finding_id : marks[(i + 1) % marks.length].finding_id
    }
    const many = (marks: SegmentMark[]) =>
      marks.length > 1 ? (
        <span className="shrink-0 rounded-full bg-card/80 px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-ink">
          {(() => {
            const i = marks.findIndex((m) => m.finding_id === selectedId)
            return i < 0 ? `${marks.length} замечания` : `${i + 1} из ${marks.length} · клик — следующее`
          })()}
        </span>
      ) : null
    // цвет блока с замечанием: зелёный — только что исправлен; красный — ошибка, фиолетовый — «проверить».
    // Открытый в панели — тот же цвет, но насыщеннее и с обводкой, чтобы было видно, какой выбран
    const markTone = (marks: SegmentMark[], selected: boolean) =>
      marks.some((m) => justFixed.has(m.finding_id))
        ? 'bg-[#eef9e8]'
        : marks.some(isError)
          ? selected
            ? 'bg-[#f9d0d1] ring-2 ring-inset ring-error/45'
            : 'bg-error-soft'
          : selected
            ? 'bg-[#d9cffc] ring-2 ring-inset ring-primary/45'
            : 'bg-accent-soft'

    // бэкенд отдал строение документа (ZAKUP-110): заголовки, списки, картинки — по типу блока;
    // нет — прежний вид: заголовки угадываем по разделу. Таблицы собираем в обоих случаях.
    const structured = segments.some((s) => s.block)
    const units = toUnits(segments)
    const markers = listMarkers(segments)
    const shownAlways = (u: Unit) =>
      structured && u.kind === 'segment' && (u.seg.block?.type === 'heading' || u.seg.block?.type === 'image')

    // какой абзац выделить серым — первый абзац выбранного замечания в этом файле
    const anchor = selectedFinding
      ? (segments.find((s) => marksOf.get(s.segment_id)!.some((m) => m.finding_id === selectedFinding.finding_id))
          ?.segment_id ?? null)
      : null
    const subtitle = (segmentId: string) =>
      segmentId === anchor && selectedFinding ? (
        <p className="text-[12px] leading-[18px] text-muted-foreground">
          {remarkSubtitle(selectedFinding, file?.name ?? null, norms, segmentId)}
        </p>
      ) : null

    const nodes: ReactNode[] = []
    let lastHeading = ''
    const h3 = (first: boolean) => cn('text-[17px] leading-[1.5] font-semibold text-ink', !first && 'pt-3')
    // принятые готовые правки видны прямо в тексте — иначе после «Исправить» абзац выглядел как прежде
    const fixedText = new Map<string, string>()
    for (const f of findings ?? []) {
      if (f.decision !== 'accepted') continue
      for (const e of f.how_to_fix?.edits ?? []) {
        const base = fixedText.get(e.segment_id) ?? segments.find((x) => x.segment_id === e.segment_id)?.text
        if (base != null && e.old && base.includes(e.old)) fixedText.set(e.segment_id, base.replace(e.old, e.new))
      }
    }
    const textOf = (s: DocSegment) => edited[s.segment_id] ?? fixedText.get(s.segment_id) ?? s.text

    /** правка абзаца или ячейки по двойному клику */
    const editor = (s: DocSegment, findingId: string) => {
      if (editing?.segment !== s.segment_id) return null
      const text = textOf(s)
      return (
        <div className="flex min-w-60 flex-col gap-2 rounded-[14px] bg-card p-2.5 ring-2 ring-primary ring-inset">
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
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="pill-sm"
              disabled={pending || !editing.text.trim() || editing.text === text}
              onClick={() => {
                const t = editing.text.trim()
                setEdited((prev) => ({ ...prev, [s.segment_id]: t }))
                setEditing(null)
                void onEdit(findingId, s.segment_id, t)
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
      )
    }

    /** текст абзаца по типу блока: заголовок своего уровня, пункт списка с маркером, обычный абзац */
    const content = (s: DocSegment) => {
      const b = s.block
      if (b?.type === 'heading') return <span className={headingClass(b.level)}>{textOf(s)}</span>
      if (b?.type === 'list_item')
        return (
          <span className="flex gap-2" style={{ paddingLeft: Math.max(b.level ?? 0, 0) * 20 }}>
            <span className="min-w-4 shrink-0 text-right tabular-nums">{markers.get(s.segment_id)}</span>
            <span className="min-w-0 flex-1">{textOf(s)}</span>
          </span>
        )
      return textOf(s)
    }

    /** абзац без замечаний — как в Word, без плашки */
    const plain = (s: DocSegment) => {
      const b = s.block
      if (b?.type === 'heading') {
        const H = HEADING_TAG[headingLevel(b.level) - 1]
        return (
          <H key={s.segment_id} data-segment={s.segment_id} className={cn(headingClass(b.level), 'scroll-my-6 pt-2 text-ink')}>
            {textOf(s)}
          </H>
        )
      }
      return (
        <div key={s.segment_id} data-segment={s.segment_id} className="w-full scroll-my-6 text-[13px] leading-5 text-ink">
          {content(s)}
        </div>
      )
    }

    /** картинка или чертёж: как есть, по клику — крупно */
    const image = (s: DocSegment) => {
      const img = s.block!.image
      const marks = marksOf.get(s.segment_id)!
      const caption = s.text.trim() || img?.alt || ''
      const first = marks.length ? firstMark(marks) : null
      return (
        <figure key={s.segment_id} data-segment={s.segment_id} className="flex w-full scroll-my-6 flex-col items-center gap-1.5">
          {img?.src ? (
            <button
              type="button"
              title="Открыть крупно"
              onClick={() => setZoom({ src: img.src, alt: caption })}
              className={cn(
                'max-w-full cursor-zoom-in overflow-hidden rounded-[10px] bg-white ring-1 ring-border transition-shadow hover:ring-2 hover:ring-primary',
                first && (marks.some(isError) ? 'ring-4 ring-error-soft' : 'ring-4 ring-accent-soft'),
              )}
            >
              <img
                src={img.src}
                alt={caption || 'Рисунок из документа'}
                loading="lazy"
                width={img.width}
                height={img.height}
                className="block h-auto max-h-[480px] w-auto max-w-full object-contain"
              />
            </button>
          ) : (
            <div className="rounded-[10px] bg-muted px-4 py-3 text-[12px] text-muted-foreground">Рисунок не загрузился</div>
          )}
          {caption && <figcaption className="text-center text-[12px] leading-[18px] text-muted-foreground">{caption}</figcaption>}
          {first && (
            <button
              type="button"
              onClick={() => onToggle(pick(marks))}
              className={cn('rounded-full px-2.5 py-0.5 text-[12px] font-semibold text-ink', markTone(marks, s.segment_id === anchor))}
            >
              Замечание № {first.n}
            </button>
          )}
          {subtitle(s.segment_id)}
        </figure>
      )
    }

    /** таблица целиком; ячейка с замечанием подсвечена, клик — замечание, двойной клик — править */
    const table = (u: Extract<Unit, { kind: 'table' }>) => {
      const grid = tableGrid(u.segs)
      const anchored = u.segs.find((s) => s.segment_id === anchor)
      return (
        <div key={u.segs[0].segment_id} className="flex w-full flex-col gap-1">
          <div className="w-full overflow-x-auto">
            <table className="w-full border-collapse bg-card text-[12px] leading-[18px] text-ink">
              <tbody>
                {grid.map((row, r) => (
                  <tr key={r}>
                    {row.map((cell) => {
                      const Cell = cell.header ? 'th' : 'td'
                      const marked = cell.segs.filter((s) => marksOf.get(s.segment_id)!.length)
                      const marks = uniq(marked.flatMap((s) => marksOf.get(s.segment_id)!))
                      const first = marks.length ? firstMark(marks) : null
                      const target = marked.find((s) => marksOf.get(s.segment_id)!.includes(first!)) ?? marked[0]
                      const isSelected = cell.segs.some((s) => s.segment_id === anchor)
                      const editingHere = cell.segs.some((s) => s.segment_id === editing?.segment)
                      const paragraphs = cell.segs.map(
                        (s) =>
                          (first && editor(s, first.finding_id)) || (
                            <span key={s.segment_id} data-segment={s.segment_id} className="block scroll-my-6">
                              {content(s)}
                            </span>
                          ),
                      )
                      const base = cn(
                        'border border-border px-2 py-1.5 text-left align-top',
                        cell.header ? 'font-semibold' : 'font-normal',
                      )
                      if (!first)
                        return (
                          <Cell key={cell.key} rowSpan={cell.rowSpan} colSpan={cell.colSpan} className={base}>
                            {paragraphs}
                          </Cell>
                        )
                      return (
                        <Cell
                          key={cell.key}
                          rowSpan={cell.rowSpan}
                          colSpan={cell.colSpan}
                          tabIndex={0}
                          role="button"
                          aria-pressed={isSelected}
                          title="Клик — замечание, двойной клик — править"
                          onClick={(e) => {
                            if (editingHere || e.detail > 1) return // клики в поле правки и второй клик двойного
                            onToggle(pick(marks))
                          }}
                          onDoubleClick={() => !editingHere && setEditing({ segment: target.segment_id, text: textOf(target) })}
                          onKeyDown={(e) => {
                            if (e.target !== e.currentTarget) return
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              onToggle(pick(marks))
                            }
                          }}
                          className={cn(
                            base,
                            'cursor-pointer transition-colors duration-700 hover:brightness-[0.97]',
                            markTone(marks, isSelected),
                          )}
                        >
                          {paragraphs}
                          {many(marks)}
                        </Cell>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {anchored && subtitle(anchored.segment_id)}
        </div>
      )
    }

    // блоки без замечаний подряд — одна серая плашка «Без замечаний · N абзацев», раскрывается по клику
    const renderQuiet = (run: Unit[]) => {
      const segs = run.flatMap(unitSegments)
      const key = segs[0].segment_id
      const open = segs.some((s) => opened.has(s.segment_id))
      const single = run.flatMap((u) => (u.kind === 'segment' ? [u.seg] : []))
      const tables = run.length - single.length
      const paragraphs = single.filter((s) => structured || !isHeadingOnly(s)).length || (tables ? 0 : single.length)
      const label = `Без замечаний · ${[
        paragraphs && count(paragraphs, ['абзац', 'абзаца', 'абзацев']),
        tables && count(tables, ['таблица', 'таблицы', 'таблиц']),
      ]
        .filter(Boolean)
        .join(', ')}`
      const toggle = () =>
        setOpened((prev) => {
          const next = new Set(prev)
          for (const s of segs) {
            if (open) next.delete(s.segment_id)
            else next.add(s.segment_id)
          }
          return next
        })

      if (!open) {
        // разделы внутри плашки — подсказка, что в ней; текущий раздел уже виден заголовком выше.
        // В размеченном документе заголовки и так стоят между плашками.
        const sections = structured
          ? []
          : [...new Set(single.map((s) => s.section.trim()).filter(looksLikeHeading))].filter((x) => x !== lastHeading)
        nodes.push(
          <button
            key={key}
            type="button"
            aria-expanded={false}
            onClick={toggle}
            data-quiet={segs.map((s) => s.segment_id).join(' ')}
            className="flex w-full items-center gap-2 rounded-[14px] bg-muted px-3 py-2.5 text-left transition-colors hover:brightness-[0.98]"
          >
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <span className="shrink-0 text-[13px] leading-5 font-semibold text-ink">{label}</span>
            {sections.length > 0 && (
              <span className="min-w-0 truncate text-[12px] leading-5 text-muted-foreground" title={sections.join(' · ')}>
                {sections.join(' · ')}
              </span>
            )}
          </button>,
        )
        // lastHeading не трогаем: это последний видимый заголовок — следующий блок покажет свой раздел, если он другой
        return
      }

      const inner: ReactNode[] = []
      run.forEach((u, i) => {
        if (u.kind === 'table') {
          inner.push(table(u))
          return
        }
        const s = u.seg
        if (structured) {
          inner.push(plain(s))
          return
        }
        const section = s.section.trim()
        if (isHeadingOnly(s)) {
          lastHeading = section
          inner.push(
            <h3 key={s.segment_id} data-segment={s.segment_id} className={h3(i === 0)}>
              {s.text}
            </h3>,
          )
          return
        }
        if (section && section !== lastHeading && looksLikeHeading(section)) {
          lastHeading = section
          inner.push(
            <h3 key={`${s.segment_id}-h`} className={h3(i === 0)}>
              {section}
            </h3>,
          )
        }
        inner.push(
          <p key={s.segment_id} data-segment={s.segment_id} className="w-full scroll-my-6 text-[13px] leading-5 text-ink">
            {textOf(s)}
          </p>,
        )
      })
      nodes.push(
        <div key={key} className="flex w-full flex-col gap-3 rounded-[14px] bg-muted px-3 pt-2.5 pb-3">
          <button
            type="button"
            aria-expanded
            onClick={toggle}
            className="-mx-1 flex items-center gap-2 self-start rounded-md px-1 text-left hover:text-ink"
          >
            <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <span className="text-[13px] leading-5 font-semibold text-ink">{label}</span>
            <span className="text-[12px] leading-5 text-muted-foreground">· свернуть</span>
          </button>
          {inner}
        </div>,
      )
    }

    let run: Unit[] = []
    const flush = () => {
      if (run.length) renderQuiet(run)
      run = []
    }

    units.forEach((u) => {
      const marked = unitSegments(u).some((s) => marksOf.get(s.segment_id)!.length)
      if (!marked && !shownAlways(u)) {
        run.push(u)
        return
      }
      flush()

      if (u.kind === 'table') {
        nodes.push(table(u))
        return
      }
      const s = u.seg
      if (s.block?.type === 'image') {
        nodes.push(image(s))
        return
      }
      const marks = marksOf.get(s.segment_id)!
      if (!marks.length) {
        nodes.push(plain(s)) // заголовок размеченного документа
        return
      }

      const section = s.section.trim()
      const sectionHeading = !structured && section && section !== lastHeading && looksLikeHeading(section)
      if (sectionHeading) lastHeading = section

      // абзац с замечанием: цветная плашка; у выбранного — насыщенный цвет с обводкой и подпись «Не сходится с: …»
      const first = firstMark(marks)
      const isSelected = s.segment_id === anchor
      const fixed = marks.some((m) => justFixed.has(m.finding_id))
      const isHeading = s.block?.type === 'heading'
      nodes.push(
        <Fragment key={s.segment_id}>
          {sectionHeading && <h3 className={h3(nodes.length === 0)}>{section}</h3>}
          <div data-segment={s.segment_id} className={cn('flex w-full scroll-my-6 flex-col gap-1', isHeading && 'pt-2')}>
            <div className="flex w-full flex-col overflow-hidden rounded-[14px]">
              {editor(s, first.finding_id) ?? (
                <button
                  type="button"
                  aria-pressed={isSelected}
                  title="Клик — замечание, двойной клик — править"
                  onClick={(e) => {
                    if (e.detail > 1) return // второй клик двойного — не закрываем панель
                    onToggle(pick(marks))
                  }}
                  onDoubleClick={() => setEditing({ segment: s.segment_id, text: textOf(s) })}
                  className={cn(
                    'flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors duration-700 hover:brightness-[0.97]',
                    markTone(marks, isSelected),
                  )}
                >
                  <span className="min-w-0 flex-1 text-[13px] leading-5 text-ink">{content(s)}</span>
                  {many(marks)}
                  {fixed && (
                    <span className="shrink-0 rounded-full bg-[#78cf46] px-2.5 py-0.5 text-[12px] font-semibold text-white">
                      ✓ исправлено
                    </span>
                  )}
                </button>
              )}
            </div>
            {subtitle(s.segment_id)}
          </div>
        </Fragment>,
      )
    })
    flush()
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
      <Dialog open={!!zoom} onOpenChange={(o) => !o && setZoom(null)}>
        <DialogContent
          aria-describedby={undefined}
          className="max-h-[calc(100vh-2rem)] overflow-auto p-3 sm:max-w-[min(1400px,calc(100vw-4rem))]"
        >
          <DialogTitle className="pr-8 text-[13px] font-semibold text-ink">{zoom?.alt || 'Рисунок из документа'}</DialogTitle>
          {zoom && (
            <img src={zoom.src} alt={zoom.alt} className="mx-auto block h-auto max-h-[calc(100vh-7rem)] w-auto max-w-full object-contain" />
          )}
        </DialogContent>
      </Dialog>
    </article>
  )
}
