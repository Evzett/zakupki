import type { FindingCard, NormItem, PackageCounts } from '@/api/types'

/** plural(3, ['ошибка', 'ошибки', 'ошибок']) → «ошибки» */
export function plural(n: number, forms: [string, string, string]): string {
  const a = Math.abs(n) % 100
  const b = a % 10
  if (a > 10 && a < 20) return forms[2]
  if (b > 1 && b < 5) return forms[1]
  if (b === 1) return forms[0]
  return forms[2]
}

export const count = (n: number, forms: [string, string, string]) => `${n} ${plural(n, forms)}`

export const ERRORS: [string, string, string] = ['ошибка', 'ошибки', 'ошибок']
export const FINDINGS: [string, string, string] = ['замечание', 'замечания', 'замечаний']
export const FILES: [string, string, string] = ['файл', 'файла', 'файлов']
export const NOTICES: [string, string, string] = ['закупка', 'закупки', 'закупок']

/** 1240 → «1 240», 1.74 → «1,7» */
export const num = (n: number, digits = 0) => n.toLocaleString('ru-RU', { maximumFractionDigits: digits })

const pad = (n: number) => String(n).padStart(2, '0')

/** «09.12, 10:42» — столбец «Загружен» */
export function formatDateTime(iso: string | null | undefined, sep = ', '): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}${sep}${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Вторая строка столбца «Замечания»: «4 ошибки / 3 проверить», «2 ошибки / 1 скан» */
export function countsDetail(c: PackageCounts): string {
  const parts: string[] = []
  if (c.errors) parts.push(count(c.errors, ERRORS))
  if (c.review) parts.push(`${c.review} проверить`)
  if (c.scans) parts.push(`${c.scans} скан`)
  return parts.join(' / ')
}

/** «Ошибка · противоречие между файлами» → «Противоречие между файлами» */
export function kindLabel(kindRu: string): string {
  const tail = kindRu.includes('·') ? kindRu.split('·').slice(1).join('·').trim() : kindRu
  return tail.charAt(0).toUpperCase() + tail.slice(1)
}

/** Подпись под заголовком в списке замечаний: замена для НПА, иначе файлы, где нашли */
export function findingSubtitle(f: FindingCard, norms: NormItem[] | undefined): string {
  if (f.type.startsWith('norm_')) {
    const code = f.title_raw.split(':')[0].trim()
    const norm = norms?.find((n) => n.code === code)
    if (norm?.replaced_by) return `Замена: ${norm.replaced_by}`
    return kindLabel(f.kind_ru)
  }
  const shorts = [...new Set(f.what_written.map((w) => w.short))]
  return shorts.length ? shorts.join(' и ') : kindLabel(f.kind_ru)
}

/** Короткое имя файла с расширением: «Прил. 2 Котельная Хета.doc» */
export function shortWithExt(short: string, name: string): string {
  const ext = /\.[^.]+$/.exec(name)?.[0] ?? ''
  return `${short}${ext}`
}
