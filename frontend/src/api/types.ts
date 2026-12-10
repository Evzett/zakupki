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

export type PackagePatch = Partial<Pick<PackageItem, 'title' | 'purchase_number' | 'customer'>>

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
  /** сверка с решением ФАС из пакета (ZAKUP-123); нет решения — null / нет поля */
  fas?: FasSummary | null
}

export interface FasItem {
  file: string
  summary: string
  /** замечание ревизора, совпавшее с нарушением из решения */
  found_by: string | null
  /** ревизор не нашёл, замечание добавлено по цитате из решения */
  added: boolean
  added_id: string | null
}

export interface FasSummary {
  files: string[]
  /** null — решение распознано, но нарушения не извлекались (проверка без модели) */
  violations: number | null
  found: number | null
  added: number
  /** решения, которые не разобрались */
  errors: string[]
  items: FasItem[]
}

export type FileParseStatus = 'parsed' | 'converted' | 'skipped_graphic' | 'failed'

export interface JobFile {
  name: string
  short: string
  status: FileParseStatus
  segments: number
  note: string
  findings: number
  /** fas_decision — решение ФАС: не проверяется как ТЗ, это эталон для сверки (ZAKUP-123);
   *  fas_paper — жалоба / предписание / уведомление ФАС: тоже не проверяется как ТЗ */
  role?: 'fas_decision' | 'fas_paper' | null
}

export interface SegmentMark {
  finding_id: string
  severity: Severity
  n: number
  decision: Decision
}

/** Строение документа как в Word (ZAKUP-110, ZAKUP-111). Нет поля — бэкенд отдал плоский текст. */
export interface DocBlock {
  type: 'heading' | 'paragraph' | 'list_item' | 'table_cell' | 'image'
  /** heading: 1…6; list_item: вложенность с 0 */
  level?: number
  /** list_item: нумерованный список */
  ordered?: boolean
  /** list_item: маркер как в Word — «1.», «а)», «—»; нет — посчитаем сами */
  marker?: string
  /** table_cell: таблица по порядку в файле, строка и столбец ячейки, объединение */
  table?: { index: number; row: number; col: number; row_span?: number; col_span?: number; header?: boolean }
  /** image: картинка или чертёж; src — путь, который отдаёт бэкенд */
  image?: { src: string; alt?: string; width?: number; height?: number }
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
  block?: DocBlock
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
  how_to_fix: {
    text: string
    verified: boolean
    verified_note: string
    fix_group: string | null
    /** готовые замены в тексте: после «Исправить» показываем исправленный абзац */
    edits?: { segment_id: string; old: string; new: string }[]
  } | null
  risk: string
  decision: Decision
  decision_comment: string | null
  /** kind: law | koap | fas | norm; summary — пояснение; typical — типовая практика ФАС из справочника */
  sources: { title: string; url?: string; kind?: string; summary?: string; typical?: boolean }[]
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

// Аналитика ЕИС — GET /api/eis/stats, GET /api/eis/notices (reviser/eis/stats.py)
export interface EisQuery {
  year?: string
  method?: string
}

export interface EisType {
  type: string
  name: string
  findings: number
  /** закупок, где встретился тип */
  packages: number
  /** доля проверенных закупок, % */
  share_pct: number
}

export interface EisCustomer {
  customer: string
  checked: number
  with_findings: number
  share_pct: number
  findings: number
}

export interface EisStats {
  generated_at: string
  notices: { total: number } & Record<string, number>
  checked: number
  with_findings: number
  with_findings_pct: number
  with_errors: number
  with_errors_pct: number
  findings_total: number
  findings_per_package: number
  types: EisType[]
  customers: EisCustomer[]
  old_norms: {
    packages: number
    share_pct: number
    top: { code: string; status: 'cancelled' | 'replaced'; replaced_by: string | null; packages: number }[]
  }
  methods: { method: string; checked: number; share_pct: number }[]
  files: { total: number; to_check: number; scans: number; size_mb: number }
  kpi: { checked: number; downloaded: number; share_errors: number; share_old_norms: number; cost_rub: number; cost_per_package_rub: number }
  /** доли — от 0 до 1 */
  by_month: { month: string; share_errors: number; checked: number }[]
}

export interface EisNotice {
  reg_number: string
  /** страница закупки в ЕИС */
  url: string
  object: string | null
  customer: string | null
  method: string | null
  price: number | null
  /** «12.11.2026» — как в ЕИС */
  published: string | null
  findings: number
  errors: number
  types: { type: string; name: string; count: number }[]
  /** пакет ревизора с тем же номером закупки → экран пакета; null — закупка есть только в выгрузке */
  package_id: string | null
}

export interface EisNoticesQuery extends EisQuery {
  type?: string
  customer?: string
  page?: number
}

export interface EisNoticesList {
  items: EisNotice[]
  total: number
  page: number
  per_page: number
  type: string | null
  type_name: string | null
  customer: string | null
}
