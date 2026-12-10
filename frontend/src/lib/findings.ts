import type { FindingCard, JobFile } from '@/api/types'

export const sevText = (f: Pick<FindingCard, 'severity'>) => (f.severity === 'error' ? 'text-error' : 'text-primary')
export const sevBg = (f: Pick<FindingCard, 'severity'>) => (f.severity === 'error' ? 'bg-error' : 'bg-primary')

/** Открытые (без решения) замечания по файлу: ошибки и «проверить» отдельно. Как views.is_open на сервере */
export function perFileCounts(findings: FindingCard[] | undefined) {
  const map = new Map<string, { errors: number; review: number }>()
  for (const f of findings ?? []) {
    if (f.decision !== 'open') continue
    for (const file of new Set(f.what_written.map((w) => w.file))) {
      const c = map.get(file) ?? { errors: 0, review: 0 }
      if (f.severity === 'error') c.errors++
      else c.review++
      map.set(file, c)
    }
  }
  return map
}

/** Файл пакета от ФАС (решение, жалоба, предписание): как ТЗ не проверяется (ZAKUP-123) */
export const isFasFile = (f: JobFile | undefined) => f?.role === 'fas_decision' || f?.role === 'fas_paper'
