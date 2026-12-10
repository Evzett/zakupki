import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'

import { isMock } from '@/api/client'
import {
  useDecision,
  useFilters,
  useFindings,
  useJobFiles,
  useNorms,
  usePackage,
  usePackages,
  useSegments,
} from '@/api/queries'
import type { Decision, PackageDetail, PackagesQuery, Period, WrittenPlace } from '@/api/types'
import { ALL, FilterSelect } from '@/components/packages/FilterSelect'
import { PackagesTable } from '@/components/packages/PackagesTable'
import { FasDecisionView, FasStrip } from '@/components/FasCheck'
import { BackIcon, DownloadIcon, FilterIcon, SearchIcon, UploadIcon, XIcon } from '@/components/icons'
import { MvpCompare } from '@/components/mvp/MvpCompare'
import { MvpDocument } from '@/components/mvp/MvpDocument'
import { MvpFiles } from '@/components/mvp/MvpFiles'
import { ResizeHandle, usePanelWidth } from '@/components/mvp/ResizeHandle'
import { MvpFindingPanel, type FileRemark } from '@/components/mvp/MvpFindingPanel'
import { DownloadDialog, FixAllDialog, UploadDialog } from '@/components/mvp/MvpModals'
import { PackageMetaFields, PackageTitle } from '@/components/package/PackageHead'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatDateTime } from '@/lib/format'
import { isFasFile } from '@/lib/findings'
import { cn } from '@/lib/utils'

const PERIODS: { value: Period; label: string }[] = [
  { value: 'today', label: 'За сегодня' },
  { value: 'week', label: 'За неделю' },
  { value: 'month', label: 'За месяц' },
  { value: 'all', label: 'За всё время' },
]
const FILTER_KEYS = ['status', 'customer', 'object', 'period', 'q'] as const

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center gap-1.5 font-golos whitespace-nowrap">
      <span className="text-[12px] leading-[17px] tracking-[-0.02em] text-info-label">{label}</span>
      <span className="text-[14px] leading-4 font-medium tracking-[-0.02em] text-info-value">{value}</span>
    </div>
  )
}

function TopBar({ title, root }: { title?: string; root?: boolean }) {
  return (
    <header className="flex h-16 w-full shrink-0 items-center gap-6 border-b border-border bg-card px-8">
      <Link to="/mvp" className="text-[16px] font-semibold whitespace-nowrap text-ink hover:text-primary">
        ИИ-ревизор
      </Link>
      {!root && (
        <nav className="flex items-center gap-2 text-[14px] whitespace-nowrap">
          <Link to="/mvp" className="text-primary hover:underline">
            Пакеты
          </Link>
          {title && (
            <>
              <span className="text-muted-foreground">/</span>
              <span className="font-semibold text-ink">{title}</span>
            </>
          )}
        </nav>
      )}
      <span className="flex-1" />
      <div className="flex items-center gap-2.5">
        <span className="flex size-8 items-center justify-center rounded-full bg-lavender text-[12px] font-semibold text-primary">
          ИА
        </span>
        <span className="text-[14px] text-ink">Иванова А. С.</span>
      </div>
    </header>
  )
}

function Frame({ title, root, children }: { title?: string; root?: boolean; children: ReactNode }) {
  return (
    <div className="flex h-screen flex-col bg-background">
      <TopBar title={title} root={root} />
      <main className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-8 pt-5 pb-6">{children}</main>
      {isMock && (
        <div className="pointer-events-none fixed right-3 bottom-3 rounded-full bg-ink/80 px-3 py-1 text-[11px] font-semibold text-white">
          демо-данные
        </div>
      )}
    </div>
  )
}

function Header({
  pkg,
  onFixAll,
  onDownload,
}: {
  pkg: PackageDetail
  onFixAll: () => void
  onDownload: () => void
}) {
  return (
    <div className="flex w-full items-center gap-2">
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <Link
          to="/mvp"
          className="flex w-fit items-center gap-1.5 text-[12px] leading-[1.5] font-semibold text-muted-foreground hover:text-ink"
        >
          <BackIcon className="size-4" />
          Все пакеты
        </Link>
        <div className="flex min-w-0 items-center gap-3">
          <PackageTitle pkg={pkg} />
          <StatusBadge
            status={pkg.status}
            label={{ has_errors: 'Есть замечания', returned: 'Замечания выгружены', clean: 'Без замечаний' }[pkg.status as string] ?? pkg.status_ru}
            dot={false}
            raw
            className={pkg.status === 'clean' ? 'bg-[#78cf46] text-white' : undefined}
          />
        </div>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1">
          <PackageMetaFields pkg={pkg} />
          <Info label="Файлов" value={String(pkg.files_count)} />
          {pkg.checked_at && <Info label="Проверено" value={formatDateTime(pkg.checked_at, ' в ')} />}
        </div>
      </div>
      <Button size="pill" className="bg-[#deddfd] text-primary hover:bg-[#cfcefb]" onClick={onFixAll}>
        Исправить все
      </Button>
      <Button size="pill" onClick={onDownload}>
        <DownloadIcon className="size-4" />
        Скачать результат
      </Button>
    </div>
  )
}

/** MVP-экран пакета (вариант А из Figma «MVP — экраны и A/B»): замечание открывается в панели справа */
function MvpPackage({ id }: { id: string }) {
  const [params, setParams] = useSearchParams()
  // tick — чтобы повторный «Показать в документе» на то же место снова прокручивал
  const [focus, setFocus] = useState<{ file: string; segment: string; tick?: number } | null>(null)
  const [wide, setWide] = useState(false)
  const [view, setView] = useState<'document' | 'compare'>('document')
  const [fixOpen, setFixOpen] = useState(false)
  const [dlOpen, setDlOpen] = useState(false)
  const [filesW, setFilesW] = usePanelWidth('files', 255, 180, 460)
  const [panelW, setPanelW] = usePanelWidth('panel', 440, 340, 760)

  const pkgQ = usePackage(id)
  const pkg = pkgQ.data
  const jobId = pkg?.job?.stage === 'done' ? pkg.job.id : null

  const filesQ = useJobFiles(jobId)
  const findingsQ = useFindings(jobId)
  const normsQ = useNorms(jobId)
  const decision = useDecision(jobId ?? '', id)

  const files = filesQ.data?.files
  const all = findingsQ.data?.items

  // только что исправленные: зелёная подсветка на 3 с (S2e)
  const [justFixed, setJustFixed] = useState<Set<string>>(new Set())
  const fixTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const flashFixed = useCallback((ids: string[]) => {
    setJustFixed(new Set(ids))
    if (fixTimer.current) clearTimeout(fixTimer.current)
    fixTimer.current = setTimeout(() => setJustFixed(new Set()), 3000)
  }, [])
  useEffect(() => () => { if (fixTimer.current) clearTimeout(fixTimer.current) }, [])

  // открытый файл — только из адреса: при входе в пакет ничего не открыто (ZAKUP-118)
  const fileName = params.get('file')
  const file = files?.find((f) => f.name === fileName)
  const explicit = all?.find((f) => f.finding_id === params.get('f'))

  const segQ = useSegments(jobId, file && (file.status === 'parsed' || file.status === 'converted') ? file.name : null)

  // замечания открытого файла по порядку в тексте — счётчик «N из M» и «Остальные замечания файла»
  const remarks = useMemo<FileRemark[]>(() => {
    if (!all || !fileName) return []
    const byId = new Map(all.map((f) => [f.finding_id, f]))
    const out: FileRemark[] = []
    const seen = new Set<string>()
    for (const s of segQ.data?.segments ?? []) {
      for (const m of s.marks) {
        const f = byId.get(m.finding_id)
        if (!f || f.decision === 'dismissed' || seen.has(f.finding_id)) continue
        seen.add(f.finding_id)
        out.push({ finding: f, where: s.where })
      }
    }
    // текст ещё не загрузился — по полям замечания
    if (!segQ.data) {
      for (const f of all) {
        const w = f.what_written.find((x) => x.file === fileName)
        if (w && f.decision !== 'dismissed') out.push({ finding: f, where: w.where })
      }
    }
    return out
  }, [all, fileName, segQ.data])
  const panelIndex = explicit ? remarks.findIndex((r) => r.finding.finding_id === explicit.finding_id) : -1

  const focusSegment =
    focus?.file === fileName
      ? focus.segment
      : (explicit?.what_written.find((w) => w.file === fileName)?.segment_id ?? null)

  function update(next: { file?: string; f?: string }, clear?: 'f') {
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        if (next.file) p.set('file', next.file)
        if (next.f) p.set('f', next.f)
        if (clear) p.delete(clear)
        return p
      },
      { replace: true },
    )
  }

  function closePanel() {
    update({}, 'f')
    setFocus(null)
  }

  // клик по абзацу: открыть замечание в панели, повторный клик по тому же — закрыть панель
  function toggle(findingId: string) {
    if (findingId === explicit?.finding_id) return closePanel()
    select(findingId)
  }

  function select(findingId: string) {
    const f = all?.find((x) => x.finding_id === findingId)
    if (!f) return
    const place = f.what_written.find((w) => w.file === fileName) ?? f.what_written[0]
    update({ f: findingId, file: place?.file })
    if (place) setFocus({ file: place.file, segment: place.segment_id })
  }

  // из сверки с решением ФАС: открыть замечание в его файле
  function openFinding(findingId: string) {
    setView('document')
    select(findingId)
  }

  // после решения панель переходит к следующему открытому замечанию файла — идти подряд; нет таких — закрывается
  function advance(fromId: string) {
    const i = remarks.findIndex((r) => r.finding.finding_id === fromId)
    const ordered = [...remarks.slice(i + 1), ...remarks.slice(0, Math.max(i, 0))]
    const next = ordered.find((r) => r.finding.decision === 'open' && r.finding.finding_id !== fromId)
    if (next) select(next.finding.finding_id)
    else closePanel()
  }

  function openPlace(w: WrittenPlace) {
    update({ file: w.file })
    setFocus({ file: w.file, segment: w.segment_id, tick: Date.now() })
  }

  // отмена: вернуть замечания в «открытые»
  async function undo(ids: string[]) {
    for (const fid of ids) await decision.mutateAsync({ findingId: fid, decision: 'open' }).catch(() => {})
    setJustFixed(new Set())
    toast('Правки отменены')
  }

  function fixedToast(ids: string[], title: string) {
    const left = (all ?? []).filter((f) => f.decision === 'open' && !ids.includes(f.finding_id)).length
    flashFixed(ids)
    toast.success(title, {
      description: left ? `Осталось ${left} — их нужно посмотреть вручную.` : 'Открытых замечаний не осталось.',
      action: { label: 'Отменить', onClick: () => void undo(ids) },
      duration: 6000,
    })
  }

  function decide(d: Decision, comment?: string) {
    if (!explicit || !jobId) return Promise.resolve()
    const fid = explicit.finding_id
    return decision
      .mutateAsync({ findingId: fid, decision: d, comment })
      .then(() => {
        if (d === 'accepted') {
          advance(fid) // абзац подсветится зелёным, панель — к следующему замечанию
          fixedToast([fid], 'Исправлено')
        } else if (d === 'dismissed') {
          advance(fid)
          toast('Отмечено: не ошибка', { action: { label: 'Отменить', onClick: () => void undo([fid]) } })
        } else update({ f: fid })
      })
      .catch((e: Error) => toast.error('Решение не сохранилось', { description: e.message }))
  }

  // правка абзаца по двойному клику: текст — в комментарий к решению (так он доходит до сервера)
  function editParagraph(fid: string, _segment: string, text: string) {
    if (!jobId) return Promise.resolve()
    return decision
      .mutateAsync({ findingId: fid, decision: 'accepted', comment: `Ручная правка: «${text}»` })
      .then(() => {
        advance(fid)
        fixedToast([fid], 'Правка сохранена')
      })
      .catch((e: Error) => toast.error('Правка не сохранилась', { description: e.message }))
  }

  // Esc закрывает панель замечания
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !params.get('f')) return
      if ((e.target as HTMLElement | null)?.closest('[role="dialog"], textarea, input')) return
      closePanel()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  function selectFile(name: string) {
    update({ file: name }, 'f')
    setFocus(null)
    setView('document')
  }

  // «Исправить все» (M2): принять выбранные замечания — правки уйдут в Word
  async function applyFixes(ids: string[]) {
    if (!jobId) return
    const ok: string[] = []
    for (const fid of ids) {
      await decision
        .mutateAsync({ findingId: fid, decision: 'accepted' })
        .then(() => ok.push(fid))
        .catch(() => {})
    }
    setView('document')
    if (ok.length) fixedToast(ok, `Исправлено автоматически: ${ok.length}`)
    if (ok.length < ids.length) toast.error(`Не применилось правок: ${ids.length - ok.length}`)
  }

  if (pkgQ.error) {
    return (
      <Frame>
        <div className="rounded-[24px] bg-card px-8 py-10 text-[14px]">
          <p className="font-semibold text-ink">Пакет не открылся</p>
          <p className="text-muted-foreground">{pkgQ.error.message}</p>
        </div>
      </Frame>
    )
  }

  if (!pkg) {
    return (
      <Frame>
        <Skeleton className="h-[83px] w-[640px] rounded-[24px]" />
        <Skeleton className="flex-1 rounded-[24px]" />
      </Frame>
    )
  }

  return (
    <Frame title={pkg.title}>
      <Header pkg={pkg} onFixAll={() => setFixOpen(true)} onDownload={() => setDlOpen(true)} />
      {jobId && pkg.fas && <FasStrip fas={pkg.fas} onOpenFinding={openFinding} />}
      {jobId ? (
        <div className="flex min-h-0 flex-1 gap-3.5">
          {!wide && (
            <MvpFiles
              files={files}
              findings={all}
              selected={view === 'compare' ? null : fileName}
              onSelect={selectFile}
              onCompare={() => setView('compare')}
              width={filesW}
            />
          )}
          {!wide && (
            <ResizeHandle width={filesW} onChange={setFilesW} side="left" initial={255} label="Ширина списка файлов" />
          )}
          {view === 'document' && !fileName ? (
            <div className="flex min-w-0 flex-1 flex-col items-center justify-center gap-2 rounded-[24px] bg-card px-9 py-6 text-center">
              <p className="text-[16px] font-semibold text-ink">Выберите файл слева</p>
              <p className="max-w-[420px] text-[14px] text-muted-foreground">
                Откроется текст документа с подсвеченными замечаниями. Все расхождения между файлами — в «Таблице сравнения».
              </p>
            </div>
          ) : view === 'document' && file && isFasFile(file) ? (
            <div className="flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-[24px] bg-card px-9 py-6">
              <h2 className="text-[18px] leading-[1.4] font-semibold [overflow-wrap:anywhere] text-ink">{file.short}</h2>
              <FasDecisionView file={file} fas={pkg.fas} onOpenFinding={openFinding} />
            </div>
          ) : view === 'compare' ? (
            <MvpCompare
              jobId={jobId}
              onOpenCell={(f, seg) => {
                setView('document')
                update({ file: f }, 'f')
                setFocus({ file: f, segment: seg })
              }}
            />
          ) : (
            <MvpDocument
              file={file}
              segments={segQ.data?.segments}
              loading={segQ.isPending}
              error={segQ.error ?? filesQ.error}
              findings={all}
              norms={normsQ.data?.items}
              selectedId={explicit?.finding_id ?? null}
              focusSegment={focusSegment}
              focusTick={focus?.tick}
              expanded={wide}
              onToggle={toggle}
              onToggleExpand={() => setWide((v) => !v)}
              onEdit={editParagraph}
              justFixed={justFixed}
              pending={decision.isPending}
            />
          )}
          {view === 'document' && explicit && explicit.decision !== 'dismissed' && (
            <ResizeHandle width={panelW} onChange={setPanelW} side="right" initial={440} label="Ширина панели замечания" />
          )}
          {view === 'document' && explicit && explicit.decision !== 'dismissed' && (
            <MvpFindingPanel
              width={panelW}
              finding={explicit}
              index={panelIndex >= 0 ? panelIndex + 1 : null}
              remarks={remarks}
              onClose={closePanel}
              onSelect={select}
              onOpenPlace={openPlace}
              jobId={jobId}
              onDecide={decide}
              pending={decision.isPending}
            />
          )}
        </div>
      ) : (
        <div className="rounded-[24px] bg-card px-8 py-10 text-[14px] text-ink">
          {pkg.status === 'checking' ? 'Идёт проверка — страница обновится сама.' : 'Пакет ещё не проверяли.'}
        </div>
      )}

      <FixAllDialog
        open={fixOpen}
        onOpenChange={setFixOpen}
        findings={all}
        onApply={applyFixes}
        pending={decision.isPending}
      />
      <DownloadDialog open={dlOpen} onOpenChange={setDlOpen} findings={all} jobId={jobId} />
    </Frame>
  )
}

/** Главный экран MVP (Figma: MVP · S1 Пакеты) — список пакетов, строка ведёт в /mvp/:id */
function MvpList() {
  const [params, setParams] = useSearchParams()
  const query: PackagesQuery = {
    status: params.get('status') ?? undefined,
    customer: params.get('customer') ?? undefined,
    object: params.get('object') ?? undefined,
    period: (params.get('period') as Period | null) ?? 'all',
    q: params.get('q') ?? undefined,
  }

  const [search, setSearch] = useState(query.q ?? '')
  const [upOpen, setUpOpen] = useState(false)
  const debounced = useDebounced(search.trim(), 300)
  useEffect(() => {
    setParams(
      (prev) => {
        if ((prev.get('q') ?? '') === debounced) return prev
        const next = new URLSearchParams(prev)
        if (debounced) next.set('q', debounced)
        else next.delete('q')
        return next
      },
      { replace: true },
    )
  }, [debounced, setParams])

  function setParam(key: (typeof FILTER_KEYS)[number], value: string | undefined) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (!value || value === ALL) next.delete(key)
        else next.set(key, value)
        return next
      },
      { replace: true },
    )
  }

  const list = usePackages(query)
  const filters = useFilters()
  const filtered = FILTER_KEYS.some((k) => params.has(k))
  const [dropFiles, setDropFiles] = useState<File[] | undefined>()
  const [drag, setDrag] = useState(false)

  // S0: пакетов ещё нет — стартовый экран из Figma (ZAKUP-118)
  if (list.data && list.data.total === 0 && !filtered) {
    const open = (fl: FileList | null) => {
      setDropFiles(fl ? Array.from(fl) : undefined)
      setUpOpen(true)
    }
    return (
      <Frame root>
        <div className="flex min-h-0 flex-1 flex-col items-center gap-4 pt-6">
          <h1 className="text-[24px] leading-8 font-semibold text-ink">Проверка ТЗ перед публикацией закупки</h1>
          <p className="max-w-[620px] text-center text-[14px] leading-5 text-muted-foreground">
            Загрузите пакет документов заказчика. Ревизор найдёт противоречия между файлами, устаревшие ГОСТ и СП, размытые
            формулировки и битые ссылки — и предложит правки.
          </p>
          <label
            onDragOver={(e) => {
              e.preventDefault()
              setDrag(true)
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDrag(false)
              open(e.dataTransfer.files)
            }}
            className={cn(
              'mt-2 flex w-full flex-1 cursor-pointer flex-col items-center justify-center gap-3 rounded-[32px] border-2 border-dashed transition-colors',
              drag ? 'border-primary bg-accent-soft' : 'border-primary/50 bg-accent-soft/60 hover:bg-accent-soft',
            )}
          >
            <input
              type="file"
              multiple
              accept=".doc,.docx,.rtf,.pdf,.zip,.rar,.7z"
              className="hidden"
              onChange={(e) => {
                open(e.target.files)
                e.target.value = ''
              }}
            />
            <span className="flex size-16 items-center justify-center rounded-full bg-card">
              <UploadIcon className="size-6 text-ink" />
            </span>
            <span className="text-[16px] font-semibold text-ink">Перетащите файлы пакета сюда</span>
            <span className="text-[12px] text-muted-foreground">DOCX, DOC, RTF, PDF · до 50 МБ · можно архивом ZIP, RAR, 7z</span>
            <span className="mt-2 rounded-full bg-ink px-5 py-2.5 text-[14px] font-semibold text-white">Выбрать файлы</span>
          </label>
          {isMock && (
            <Link to="/mvp/kheta" className="text-[14px] text-muted-foreground">
              Нет своего пакета? <span className="font-semibold text-primary">Посмотреть на примере →</span>
            </Link>
          )}
        </div>
        <UploadDialog open={upOpen} onOpenChange={setUpOpen} initialFiles={dropFiles} />
      </Frame>
    )
  }

  return (
    <Frame root>
      <header className="flex items-center gap-2.5">
        <h1 className="min-w-0 flex-1 text-[30px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">
          Все пакеты
        </h1>
        <label className="flex h-10 w-[280px] shrink-0 cursor-text items-center gap-2.5 rounded-full bg-card px-4 focus-within:ring-2 focus-within:ring-primary">
          <SearchIcon className="size-4 shrink-0 text-muted-foreground" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по пакетам"
            aria-label="Поиск по названию, номеру закупки и заказчику"
            className="min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-muted-foreground [&::-webkit-search-cancel-button]:hidden"
          />
        </label>
        <Button size="pill" onClick={() => setUpOpen(true)}>
          <UploadIcon className="size-4" />
          Загрузить пакет
        </Button>
      </header>

      <UploadDialog
        open={upOpen}
        onOpenChange={(v) => {
          setUpOpen(v)
          if (!v) setDropFiles(undefined)
        }}
        initialFiles={dropFiles}
      />

      <section className="flex flex-1 flex-col gap-3.5 overflow-x-auto rounded-3xl bg-card px-5 pt-5 pb-3.5" aria-label="Все пакеты">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 pr-1.5 text-[13px] font-semibold text-primary">
            <FilterIcon className="size-4" />
            Фильтры
          </div>
          <FilterSelect
            label="Статус"
            allLabel="Все статусы"
            value={query.status ?? ALL}
            options={(filters.data?.statuses ?? []).map((x) => ({ value: x.id, label: x.label }))}
            onChange={(v) => setParam('status', v)}
          />
          <FilterSelect
            label="Заказчик"
            allLabel="Все заказчики"
            value={query.customer ?? ALL}
            options={(filters.data?.customers ?? []).map((x) => ({ value: x, label: x }))}
            onChange={(v) => setParam('customer', v)}
          />
          <FilterSelect label="Загружен" value={query.period ?? 'all'} options={PERIODS} onChange={(v) => setParam('period', v)} />
          <FilterSelect
            label="Объект"
            allLabel="Все объекты"
            value={query.object ?? ALL}
            options={(filters.data?.objects ?? []).map((x) => ({ value: x, label: x.charAt(0).toUpperCase() + x.slice(1) }))}
            onChange={(v) => setParam('object', v)}
          />
          <button
            type="button"
            onClick={() => {
              setParams({}, { replace: true })
              setSearch('')
            }}
            className="flex items-center gap-1.5 rounded-full py-1 pr-1 pl-1.5 text-[13px] font-semibold text-primary hover:underline"
          >
            <XIcon className="size-4" />
            Сбросить
          </button>
        </div>

        <PackagesTable
          items={list.data?.items}
          loading={list.isPending}
          error={list.error}
          onRetry={() => list.refetch()}
          filtered={filtered}
          hrefBase="/mvp"
          mvp
        />
      </section>
    </Frame>
  )
}

export function MvpScreen() {
  const { id } = useParams()
  return id ? <MvpPackage id={id} /> : <MvpList />
}
