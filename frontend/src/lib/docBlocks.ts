/** Строение документа для средней колонки (ZAKUP-121): таблицы целиком, нумерация списков. */
import type { DocSegment } from '@/api/types'

export interface CellPos {
  index: number
  row: number
  col: number
  rowSpan: number
  colSpan: number
  header: boolean
}

// reviser/ingest.py: «файл#t{таблица}r{строка}c{ячейка}p{абзац в ячейке}»
const TABLE_ID = /#t(\d+)r(\d+)c(\d+)p\d+$/

/** Где лежит ячейка: из block.table, а у плоского текста — из segment_id ячейки таблицы. */
export function cellOf(s: DocSegment): CellPos | null {
  const t = s.block?.table
  if (t)
    return {
      index: t.index,
      row: t.row,
      col: t.col,
      rowSpan: Math.max(t.row_span ?? 1, 1),
      colSpan: Math.max(t.col_span ?? 1, 1),
      header: !!t.header,
    }
  if (s.kind !== 'table') return null
  const m = TABLE_ID.exec(s.segment_id)
  if (!m) return null
  return { index: +m[1], row: +m[2], col: +m[3], rowSpan: 1, colSpan: 1, header: false }
}

export type Unit = { kind: 'segment'; seg: DocSegment } | { kind: 'table'; index: number; segs: DocSegment[] }

/** Сегменты подряд из одной таблицы — один блок: таблица не рвётся на ячейки. */
export function toUnits(segments: DocSegment[]): Unit[] {
  const out: Unit[] = []
  for (const s of segments) {
    const cell = cellOf(s)
    const last = out.at(-1)
    if (!cell) out.push({ kind: 'segment', seg: s })
    else if (last?.kind === 'table' && last.index === cell.index) last.segs.push(s)
    else out.push({ kind: 'table', index: cell.index, segs: [s] })
  }
  return out
}

export const unitSegments = (u: Unit): DocSegment[] => (u.kind === 'table' ? u.segs : [u.seg])

export interface GridCell {
  key: string
  rowSpan: number
  colSpan: number
  header: boolean
  /** абзацы ячейки; пусто — ячейка в Word пустая или продолжение объединённой */
  segs: DocSegment[]
}

/** Сетка таблицы: пустые ячейки дорисованы, чтобы столбцы не съезжали. */
export function tableGrid(segs: DocSegment[]): GridCell[][] {
  const cells = new Map<string, GridCell & { row: number; col: number }>()
  for (const s of segs) {
    const c = cellOf(s)!
    const key = `${c.row}:${c.col}`
    const cell = cells.get(key)
    if (cell) cell.segs.push(s)
    else cells.set(key, { key, row: c.row, col: c.col, rowSpan: c.rowSpan, colSpan: c.colSpan, header: c.header, segs: [s] })
  }
  const all = [...cells.values()]
  const rows = Math.max(...all.map((c) => c.row + c.rowSpan))
  const cols = Math.max(...all.map((c) => c.col + c.colSpan))
  const taken = new Set<string>()
  const grid: GridCell[][] = []
  for (let r = 0; r < rows; r++) {
    const line: GridCell[] = []
    for (let c = 0; c < cols; c++) {
      if (taken.has(`${r}:${c}`)) continue
      const cell = cells.get(`${r}:${c}`) ?? { key: `${r}:${c}`, rowSpan: 1, colSpan: 1, header: false, segs: [] }
      for (let dr = 0; dr < cell.rowSpan; dr++)
        for (let dc = 0; dc < cell.colSpan; dc++) taken.add(`${r + dr}:${c + dc}`)
      line.push(cell)
    }
    grid.push(line)
  }
  return grid
}

const BULLETS = ['•', '◦', '▪']

/** Маркеры пунктов списка: свой из Word, иначе «1.» / «•» со счётом подряд идущих пунктов по уровням. */
export function listMarkers(segments: DocSegment[]): Map<string, string> {
  const out = new Map<string, string>()
  let counters: number[] = []
  for (const s of segments) {
    const b = s.block
    if (b?.type !== 'list_item') {
      counters = []
      continue
    }
    const level = Math.max(b.level ?? 0, 0)
    counters = counters.slice(0, level + 1)
    while (counters.length <= level) counters.push(0)
    counters[level] += 1
    out.set(s.segment_id, b.marker ?? (b.ordered ? `${counters[level]}.` : BULLETS[level % BULLETS.length]))
  }
  return out
}
