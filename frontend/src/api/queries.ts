import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { Decision, EisNoticesQuery, EisQuery, PackageDetail, PackagePatch, PackagesQuery } from './types'

export const keys = {
  packages: (q: PackagesQuery) => ['packages', 'list', q] as const,
  summary: ['packages', 'summary'] as const,
  filters: ['packages', 'filters'] as const,
  package: (id: string) => ['packages', 'one', id] as const,
  job: (jobId: string) => ['job', jobId] as const,
  files: (jobId: string) => ['job', jobId, 'files'] as const,
  segments: (jobId: string, file: string) => ['job', jobId, 'segments', file] as const,
  findings: (jobId: string) => ['job', jobId, 'findings'] as const,
  norms: (jobId: string) => ['job', jobId, 'norms'] as const,
  matrix: (jobId: string) => ['job', jobId, 'matrix'] as const,
  eisStats: (q: EisQuery) => ['eis', 'stats', q] as const,
  eisNotices: (q: EisNoticesQuery) => ['eis', 'notices', q] as const,
}

/** Пока что-то проверяется, обновляем список раз в 3 с */
const POLL_MS = 3000

export function usePackages(q: PackagesQuery) {
  return useQuery({
    queryKey: keys.packages(q),
    queryFn: () => api.packages(q),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      query.state.data?.items.some((p) => p.status === 'checking') ? POLL_MS : false,
  })
}

export function useSummary() {
  return useQuery({ queryKey: keys.summary, queryFn: api.summary })
}

export function useFilters() {
  return useQuery({ queryKey: keys.filters, queryFn: api.filters, staleTime: 60_000 })
}

export function usePackage(id: string) {
  return useQuery({
    queryKey: keys.package(id),
    queryFn: () => api.package(id),
    refetchInterval: (query) => (query.state.data?.status === 'checking' ? POLL_MS : false),
  })
}

export function useJobFiles(jobId: string | null) {
  return useQuery({ queryKey: keys.files(jobId ?? ''), queryFn: () => api.jobFiles(jobId!), enabled: !!jobId })
}

export function useSegments(jobId: string | null, file: string | null) {
  return useQuery({
    queryKey: keys.segments(jobId ?? '', file ?? ''),
    queryFn: () => api.segments(jobId!, file!),
    enabled: !!jobId && !!file,
  })
}

export function useFindings(jobId: string | null) {
  return useQuery({ queryKey: keys.findings(jobId ?? ''), queryFn: () => api.findings(jobId!), enabled: !!jobId })
}

export function useNorms(jobId: string | null) {
  return useQuery({ queryKey: keys.norms(jobId ?? ''), queryFn: () => api.norms(jobId!), enabled: !!jobId })
}

export function useMatrix(jobId: string | null) {
  return useQuery({ queryKey: keys.matrix(jobId ?? ''), queryFn: () => api.matrix(jobId!), enabled: !!jobId })
}

export function useDecision(jobId: string, packageId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { findingId: string; decision: Decision; comment?: string }) =>
      api.decide(jobId, v.findingId, v.decision, v.comment),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.job(jobId) })
      qc.invalidateQueries({ queryKey: keys.package(packageId) })
      qc.invalidateQueries({ queryKey: ['packages', 'list'] })
      qc.invalidateQueries({ queryKey: keys.summary })
    },
  })
}

export function useReturnPackage(packageId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (comment?: string) => api.returnPackage(packageId, comment),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['packages'] })
    },
  })
}

/** Правка шапки пакета; список, фильтры и сводка тоже обновляются */
export function usePatchPackage(packageId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (fields: PackagePatch) => api.patchPackage(packageId, fields),
    onSuccess: (item) => {
      qc.setQueryData<PackageDetail>(keys.package(packageId), (old) => (old ? { ...old, ...item } : old))
      qc.invalidateQueries({ queryKey: ['packages'] })
    },
  })
}

/** Выгрузка ЕИС меняется раз в сутки — данные свежие 5 минут */
const EIS_STALE_MS = 5 * 60_000

export function useEisStats(q: EisQuery) {
  return useQuery({
    queryKey: keys.eisStats(q),
    queryFn: () => api.eisStats(q),
    placeholderData: keepPreviousData,
    staleTime: EIS_STALE_MS,
  })
}

export function useEisNotices(q: EisNoticesQuery) {
  return useQuery({
    queryKey: keys.eisNotices(q),
    queryFn: () => api.eisNotices(q),
    placeholderData: keepPreviousData,
    staleTime: EIS_STALE_MS,
  })
}
