import { mockApi } from './mock'
import { EIS_PER_PAGE } from './mockEis'
import type {
  Decision,
  EisNoticesList,
  EisNoticesQuery,
  EisQuery,
  EisStats,
  FileSegments,
  FindingCard,
  JobFile,
  MatrixData,
  NormsList,
  PackageDetail,
  PackageItem,
  PackagePatch,
  PackagesFilters,
  PackagesList,
  PackagesQuery,
  PackagesSummary,
  UploadFileInfo,
} from './types'

export interface Api {
  packages(q: PackagesQuery): Promise<PackagesList>
  summary(): Promise<PackagesSummary>
  filters(): Promise<PackagesFilters>
  package(id: string): Promise<PackageDetail>
  returnPackage(id: string, comment?: string): Promise<PackageItem>
  /** Правка шапки пакета: название, номер закупки, заказчик; null — «не указано» */
  patchPackage(id: string, fields: PackagePatch): Promise<PackageItem>
  jobFiles(jobId: string): Promise<{ files: JobFile[] }>
  segments(jobId: string, file: string): Promise<FileSegments>
  findings(jobId: string): Promise<{ items: FindingCard[]; total: number }>
  norms(jobId: string): Promise<NormsList>
  matrix(jobId: string): Promise<MatrixData>
  decide(
    jobId: string,
    findingId: string,
    decision: Decision,
    comment?: string,
  ): Promise<{ finding: FindingCard; package: PackageItem }>
  /** Загрузить файлы нового пакета → id пакета и список файлов с признаком «читается» */
  uploadPackage(files: File[]): Promise<{ id: string; files: UploadFileInfo[] }>
  /** Запустить проверку пакета → id задачи */
  checkPackage(id: string): Promise<{ job_id: string }>
  /** Ссылка на ZIP с рецензированными Word-файлами; null — скачать нельзя (демо-данные) */
  reviewZipUrl(jobId: string): string | null
  /** Ссылка на сводный отчёт (DOCX или PDF); null — скачать нельзя (демо-данные) */
  reportUrl(jobId: string, format: 'docx' | 'pdf'): string | null
  /** Аналитика ЕИС: цифры по выгрузке закупок */
  eisStats(q: EisQuery): Promise<EisStats>
  /** Закупки выгрузки по типу ошибки или заказчику */
  eisNotices(q: EisNoticesQuery): Promise<EisNoticesList>
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // FormData сам выставляет Content-Type с boundary — JSON-заголовок ему не ставим
  const isForm = typeof FormData !== 'undefined' && init?.body instanceof FormData
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: init?.body && !isForm ? { 'Content-Type': 'application/json', ...init.headers } : init?.headers,
  })
  if (!res.ok) {
    let detail = `Сервер ответил ${res.status}`
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      /* не JSON — оставляем код ответа */
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v)
  const s = p.toString()
  return s ? `?${s}` : ''
}

const enc = encodeURIComponent

const httpApi: Api = {
  packages: (q) =>
    request(`/packages${qs({ ...q, period: q.period === 'all' ? undefined : q.period, per_page: '200' })}`),
  summary: () => request('/packages/summary'),
  filters: () => request('/packages/filters'),
  package: (id) => request(`/packages/${enc(id)}`),
  returnPackage: (id, comment) =>
    request(`/packages/${enc(id)}/return`, { method: 'POST', body: JSON.stringify({ comment: comment || null }) }),
  patchPackage: (id, fields) => request(`/packages/${enc(id)}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  jobFiles: (jobId) => request(`/jobs/${enc(jobId)}/files`),
  segments: (jobId, file) => request(`/jobs/${enc(jobId)}/files/${enc(file)}/segments`),
  findings: (jobId) => request(`/jobs/${enc(jobId)}/findings`),
  norms: (jobId) => request(`/jobs/${enc(jobId)}/norms`),
  matrix: (jobId) => request(`/jobs/${enc(jobId)}/matrix`),
  decide: (jobId, findingId, decision, comment) =>
    request(`/jobs/${enc(jobId)}/findings/${enc(findingId)}/decision`, {
      method: 'POST',
      body: JSON.stringify({ decision, comment: comment || null }),
    }),
  async uploadPackage(files) {
    const fd = new FormData()
    for (const f of files) fd.append('files', f)
    const pkg = await request<{ id: string }>('/packages', { method: 'POST', body: fd })
    // список файлов с признаком «читается» — отдельной ручкой (разбор идёт при проверке)
    const fd2 = new FormData()
    for (const f of files) fd2.append('files', f)
    const res = await request<{ files: UploadFileInfo[] }>(`/packages/${enc(pkg.id)}/files`, { method: 'POST', body: fd2 })
    return { id: pkg.id, files: res.files }
  },
  checkPackage: (id) => request(`/packages/${enc(id)}/check`, { method: 'POST', body: JSON.stringify({ mode: 'full' }) }),
  reviewZipUrl: (jobId) => `/api/jobs/${enc(jobId)}/review.zip`,
  reportUrl: (jobId, format) => `/api/jobs/${enc(jobId)}/report.${format}`,
  eisStats: (q) => request(`/eis/stats${qs({ year: q.year, method: q.method })}`),
  eisNotices: (q) =>
    request(
      `/eis/notices${qs({ type: q.type, customer: q.customer, year: q.year, method: q.method, page: q.page ? String(q.page) : undefined, per_page: String(EIS_PER_PAGE) })}`,
    ),
}

/** VITE_MOCK=1 — демо-данные из макета, без бэкенда (npm run dev:mock) */
export const isMock = import.meta.env.VITE_MOCK === '1'

export const api: Api = isMock ? mockApi : httpApi
