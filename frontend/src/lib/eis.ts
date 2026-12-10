import { useSearchParams } from 'react-router'

import type { EisQuery } from '@/api/types'

/** Срез выгрузки ЕИС из адреса: ?year=2026&method=… — общий для аналитики и списка закупок */
export function useEisQuery(): EisQuery {
  const [params] = useSearchParams()
  return { year: params.get('year') ?? undefined, method: params.get('method') ?? undefined }
}
