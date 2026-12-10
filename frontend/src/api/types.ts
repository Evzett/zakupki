// Ответы API — reviser/packages.py и reviser/views.py (ТЗ: docs/backend-spec.md, раздел 4)

export type PackageStatus = 'new' | 'checking' | 'has_errors' | 'review' | 'clean' | 'returned' | 'failed'
export type Severity = 'error' | 'warning' | 'review'
export type Decision = 'open' | 'accepted' | 'dismissed'
export type Period = 'today' | 'week' | 'month' | 'all'

export interface PackageCounts {
  errors: number
  review: number
  scans: number
  norms_bad: number
}

export interface PackageItem {
  id: string
  title: string
  purchase_number: string | null
  customer: string | null
  object_type: string | null
  files_count: number
  status: PackageStatus
  status_ru: string
  counts: PackageCounts
  progress: { step: string; percent: number; stage: string } | null
  job_id: string | null
  created_at: string
  updated_at: string
}

export interface PackagesQuery {
  status?: string
  customer?: string
  object?: string
  period?: Period
  q?: string
}

export interface PackagesList {
  items: PackageItem[]
  total: number
  page: number
  per_page: number
}

export interface PackagesSummary {
  has_errors: number
  checking: number
  clean_week: number
  norms_bad_packages: number
  norms_bad: number
  total: number
}

export interface PackagesFilters {
  customers: string[]
  objects: string[]
  statuses: { id: PackageStatus; label: string }[]
}

export interface PackageDetail extends PackageItem {
  checked_at: string | null
  tabs: { document: number; matrix: number; etalon: number | null; norms: number } | null
  job?: { id: string; stage: string; error: string | null; mode: string }
}

export type FileParseStatus = 'parsed' | 'converted' | 'skipped_graphic' | 'failed'

export interface JobFile {
  name: string
  short: string
  status: FileParseStatus
  segments: number
  note: string
  findings: number
}

export interface SegmentMark {
  finding_id: string
  severity: Severity
  n: number
  decision: Decision
}

export interface DocSegment {
  segment_id: string
  n: number
  section: string
  text: string
  kind: string
  page: number | null
  where: string
  marks: SegmentMark[]
}

export interface FileSegments {
  file: string
  short: string
  segments: DocSegment[]
}

export interface WrittenPlace {
  file: string
  short: string
  where: string
  quote: string
  value: string | null
  segment_id: string
}

export interface FindingCard {
  finding_id: string
  n: number
  type: string
  severity: Severity
  title: string
  title_raw: string
  kind_ru: string
  what_written: WrittenPlace[]
  calculation: string
  how_to_fix: { text: string; verified: boolean; verified_note: string; fix_group: string | null } | null
  risk: string
  decision: Decision
  decision_comment: string | null
  sources: { title: string; url?: string }[]
}

// Таблица сравнения файлов — GET /api/jobs/{id}/matrix (reviser/views.py matrix())
export interface MatrixCell {
  value: string
  where: string
  segment_id: string
  quote: string
  bad: boolean
  more: { value: string; where: string; segment_id: string; quote: string; bad: boolean }[]
}

export interface MatrixRow {
  parameter: string
  cells: (MatrixCell | null)[]
  result: { text: string; tone: 'error' | 'review' | 'ok' }
  finding_ids: string[]
}

export interface MatrixData {
  files: string[]
  files_full: string[]
  rows: MatrixRow[]
  counts: { all: number; diff: number; same: number }
}

// Загрузка пакета — POST /api/packages, POST /api/packages/{id}/files
export interface UploadFileInfo {
  name: string
  size: number
  readable: 'ok' | 'convert' | 'unsupported'
  note: string
}

export interface NormItem {
  code: string
  status: 'active' | 'cancelled' | 'replaced' | 'not_found' | 'unchecked'
  replaced_by: string | null
  title: string | null
  action: string
}

export interface NormsList {
  counts: { total: number; bad: number; not_found: number; active: number; unchecked: number }
  items: NormItem[]
}
