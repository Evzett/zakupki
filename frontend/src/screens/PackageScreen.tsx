import { useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'

import { api } from '@/api/client'
import {
  useDecision,
  useFindings,
  useJobFiles,
  useNorms,
  usePackage,
  useReturnPackage,
  useSegments,
} from '@/api/queries'
import type { Decision, PackageDetail, WrittenPlace } from '@/api/types'
import { BackIcon, DownloadIcon } from '@/components/icons'
import { FasDecisionView, FasStrip } from '@/components/FasCheck'
import { DocumentView, type FindingMode } from '@/components/package/DocumentView'
import { FilesList } from '@/components/package/FilesList'
import { FindingsPanel } from '@/components/package/FindingsPanel'
import { ReportDownloads } from '@/components/package/ReportDownloads'
import { PackageMetaFields, PackageTitle } from '@/components/package/PackageHead'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { isFasFile, perFileCounts } from '@/lib/findings'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

const TABS = [
  { id: 'document', label: 'Документ' },
  { id: 'matrix', label: 'Расхождения между файлами' },
  { id: 'etalon', label: 'Сверка с типовым ТЗ' },
  { id: 'norms', label: 'НПА' },
  { id: 'report', label: 'Отчёт' },
] as const

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center gap-1.5 font-golos whitespace-nowrap">
      <span className="text-[12px] leading-[17px] tracking-[-0.02em] text-info-label">{label}</span>
      <span className="text-[14px] leading-4 font-medium tracking-[-0.02em] text-info-value">{value}</span>
    </div>
  )
}

function ReturnDialog({ pkg, jobId }: { pkg: PackageDetail; jobId: string | null }) {
  const [open, setOpen] = useState(false)
  const [comment, setComment] = useState('')
  const ret = useReturnPackage(pkg.id)
  const returned = pkg.status === 'returned'

  async function submit() {
    try {
      await ret.mutateAsync(comment.trim() || undefined)
      setOpen(false)
      const url = jobId ? api.reviewZipUrl(jobId) : null
      toast.success('Пакет возвращён заказчику', {
        description: 'Отправьте заказчику Word с замечаниями и правками.',
        action: url ? { label: 'Скачать Word', onClick: () => window.location.assign(url) } : undefined,
      })
    } catch (e) {
      toast.error('Не удалось вернуть пакет', { description: (e as Error).message })
    }
  }

  return (
    <>
      <Button variant="dark" size="pill" disabled={returned} onClick={() => setOpen(true)}>
        {returned ? 'Возвращён заказчику' : 'Вернуть заказчику'}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="rounded-3xl sm:max-w-[460px]">
          <DialogHeader>
            <DialogTitle>Вернуть пакет заказчику?</DialogTitle>
            <DialogDescription>
              Пакет получит статус «Возвращён». Письмо заказчику ревизор не отправляет — скачайте Word с замечаниями и
              отправьте его сами.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Комментарий для истории пакета (необязательно)"
            className="min-h-20 rounded-[14px]"
          />
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="soft" size="pill-sm">
                Отмена
              </Button>
            </DialogClose>
            <Button variant="dark" size="pill-sm" disabled={ret.isPending} onClick={submit}>
              Вернуть заказчику
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Header({ pkg, jobId }: { pkg: PackageDetail; jobId: string | null }) {
  const zip = jobId ? api.reviewZipUrl(jobId) : null
  return (
    <header className="flex items-end gap-2.5">
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <Link
          to="/packages"
          className="flex w-fit items-center gap-1.5 text-[12px] leading-[1.5] font-semibold text-muted-foreground hover:text-ink"
        >
          <BackIcon className="size-4" />
          Все пакеты
        </Link>
        <div className="flex min-w-0 items-center gap-3">
          <PackageTitle pkg={pkg} />
          <StatusBadge status={pkg.status} label={pkg.status_ru} dot={false} />
        </div>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1">
          <PackageMetaFields pkg={pkg} />
          <Info label="Файлов" value={String(pkg.files_count)} />
          {pkg.checked_at && <Info label="Проверено" value={formatDateTime(pkg.checked_at, ' в ')} />}
        </div>
      </div>
      <ReturnDialog pkg={pkg} jobId={jobId} />
      {zip ? (
        <Button asChild size="pill">
          <a href={zip} download>
            <DownloadIcon className="size-4" />
            Скачать Word с замечаниями
          </a>
        </Button>
      ) : (
        <Button
          size="pill"
          disabled={!jobId}
          onClick={() => toast.info('В демо-режиме файлов нет', { description: 'Запустите сервер: python -m reviser serve' })}
        >
          <DownloadIcon className="size-4" />
          Скачать Word с замечаниями
        </Button>
      )}
    </header>
  )
}

function NotReady({ pkg }: { pkg: PackageDetail }) {
  const text =
    pkg.status === 'checking'
      ? `Идёт проверка: ${(pkg.progress?.step ?? 'в очереди').toLowerCase()} · ${pkg.progress?.percent ?? 0} %. Страница обновится сама.`
      : pkg.status === 'failed'
        ? `Проверка завершилась ошибкой${pkg.job?.error ? `: ${pkg.job.error}` : ''}.`
        : 'Пакет ещё не проверяли.'
  return <div className="rounded-3xl bg-card px-8 py-10 text-[14px] text-ink">{text}</div>
}

// A/B-тест (docs/ab-test.md): как открывать замечание — панелью справа (А) или под абзацем (Б)
const VIEWS: { id: FindingMode; label: string }[] = [
  { id: 'panel', label: 'Панель справа' },
  { id: 'inline', label: 'Раскрытие вниз' },
]

function ViewToggle({ view, onChange }: { view: FindingMode; onChange: (v: FindingMode) => void }) {
  return (
    <div className="flex items-center gap-2.5">
      <span className="text-[12px] font-medium text-muted-foreground">Замечание открывается</span>
      <div role="group" aria-label="Как открывать замечание" className="flex gap-0.5 rounded-full bg-card p-[5px]">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            aria-pressed={view === v.id}
            onClick={() => onChange(v.id)}
            className={cn(
              'rounded-full px-3 py-[7px] text-[13px] leading-[1.5] font-semibold transition-colors',
              view === v.id ? 'bg-primary text-white' : 'text-ink hover:bg-muted',
            )}
          >
            {v.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function DocumentTab({ pkg, jobId }: { pkg: PackageDetail; jobId: string }) {
  const [params, setParams] = useSearchParams()
  const [focus, setFocus] = useState<{ file: string; segment: string } | null>(null)

  const filesQ = useJobFiles(jobId)
  const findingsQ = useFindings(jobId)
  const normsQ = useNorms(jobId)
  const decision = useDecision(jobId, pkg.id)

  const files = filesQ.data?.files
  const all = findingsQ.data?.items

  // открытый файл: из адреса, иначе файл с наибольшим числом замечаний (как на макете — «Прил. 2»)
  const defaultFile = useMemo(() => {
    if (!files?.length) return null
    const c = perFileCounts(all)
    const total = (n: string) => (c.get(n)?.errors ?? 0) + (c.get(n)?.review ?? 0)
    const readable = files.filter((f) => f.status === 'parsed' || f.status === 'converted')
    return [...readable].sort((a, b) => total(b.name) - total(a.name))[0]?.name ?? files[0].name
  }, [files, all])
  const fileName = params.get('file') ?? defaultFile
  const file = files?.find((f) => f.name === fileName)

  const view: FindingMode = params.get('view') === 'inline' ? 'inline' : 'panel'

  const inFile = useMemo(
    () => all?.filter((f) => f.what_written.some((w) => w.file === fileName)) ?? [],
    [all, fileName],
  )
  // замечание, выбранное явно (из адреса). Панель справа всегда что-то показывает (первое в файле),
  // а под абзацем (сценарий Б) замечание раскрывается только по клику — без автооткрытия.
  const explicit = all?.find((f) => f.finding_id === params.get('f'))
  const selected = view === 'inline' ? explicit : (explicit ?? inFile[0])

  const segQ = useSegments(jobId, file && (file.status === 'parsed' || file.status === 'converted') ? file.name : null)

  const focusSegment =
    focus?.file === fileName
      ? focus.segment
      : (selected?.what_written.find((w) => w.file === fileName)?.segment_id ?? null)

  function update(next: { file?: string; f?: string }) {
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        if (next.file) p.set('file', next.file)
        if (next.f) p.set('f', next.f)
        return p
      },
      { replace: true },
    )
  }

  function setView(next: FindingMode) {
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        if (next === 'inline') p.set('view', 'inline')
        else p.delete('view')
        return p
      },
      { replace: true },
    )
  }

  function selectFinding(id: string) {
    const f = all?.find((x) => x.finding_id === id)
    if (!f) return
    const here = f.what_written.find((w) => w.file === fileName)
    const place = here ?? f.what_written[0]
    update({ f: id, file: place?.file })
    if (place) setFocus({ file: place.file, segment: place.segment_id })
  }

  // сценарий Б: повторный клик по раскрытому замечанию сворачивает его (стрелка у абзаца)
  function toggleFinding(id: string) {
    if (view === 'inline' && id === explicit?.finding_id) {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev)
          p.delete('f')
          return p
        },
        { replace: true },
      )
      setFocus(null)
      return
    }
    selectFinding(id)
  }

  function openPlace(w: WrittenPlace) {
    update({ file: w.file })
    setFocus({ file: w.file, segment: w.segment_id })
  }

  function decide(d: Decision, comment?: string) {
    if (!selected) return Promise.resolve()
    // после решения сервер пересортирует список — закрепляем карточку за этим замечанием
    update({ f: selected.finding_id })
    return decision
      .mutateAsync({ findingId: selected.finding_id, decision: d, comment })
      .catch((e: Error) => toast.error('Решение не сохранилось', { description: e.message }))
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3.5">
      {pkg.fas && <FasStrip fas={pkg.fas} onOpenFinding={selectFinding} />}
      <ViewToggle view={view} onChange={setView} />
      <div className="flex min-h-[560px] flex-1 gap-3.5">
        <FilesList
          files={files}
          findings={all}
          selected={fileName}
          onSelect={(name) => {
            update({ file: name })
            setFocus(null)
          }}
        />
        {file && isFasFile(file) ? (
          <div className="flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-3xl bg-card px-8 py-6">
            <h2 className="text-[18px] leading-[1.4] font-semibold text-ink">{file.short}</h2>
            <FasDecisionView file={file} fas={pkg.fas} onOpenFinding={selectFinding} />
          </div>
        ) : (
          <DocumentView
            file={file}
            segments={segQ.data?.segments}
            loading={segQ.isPending}
            error={segQ.error ?? filesQ.error}
            selectedId={selected?.finding_id ?? null}
            focusSegment={focusSegment}
            onSelect={toggleFinding}
            mode={view}
            inline={
              view === 'inline'
                ? { finding: explicit, onOpenPlace: openPlace, onDecide: decide, pending: decision.isPending }
                : undefined
            }
          />
        )}
        {view === 'panel' && (
          <FindingsPanel
            all={all}
            inFile={inFile}
            selected={selected}
            norms={normsQ.data?.items}
            loading={findingsQ.isPending}
            error={findingsQ.error}
            onSelect={selectFinding}
            onOpenPlace={openPlace}
            onDecide={decide}
            pending={decision.isPending}
          />
        )}
      </div>
    </div>
  )
}

export function PackageScreen() {
  const { id = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const pkgQ = usePackage(id)
  const pkg = pkgQ.data
  const jobId = pkg?.job?.stage === 'done' ? pkg.job.id : null
  const tab = params.get('tab') ?? 'document'

  if (pkgQ.error) {
    return (
      <div className="flex flex-1 flex-col gap-4">
        <Link to="/packages" className="flex w-fit items-center gap-1.5 text-[12px] font-semibold text-muted-foreground">
          <BackIcon className="size-4" /> Все пакеты
        </Link>
        <div className="rounded-3xl bg-card px-8 py-10 text-[14px]">
          <p className="font-semibold text-ink">Пакет не открылся</p>
          <p className="text-muted-foreground">{pkgQ.error.message}</p>
        </div>
      </div>
    )
  }

  if (!pkg) {
    return (
      <div className="flex flex-1 flex-col gap-3.5">
        <Skeleton className="h-[83px] w-[640px] rounded-3xl" />
        <Skeleton className="h-12 w-[585px] rounded-full" />
        <Skeleton className="flex-1 rounded-3xl" />
      </div>
    )
  }

  return (
    <Tabs
      value={tab}
      onValueChange={(v) =>
        setParams(
          (prev) => {
            const p = new URLSearchParams(prev)
            if (v === 'document') p.delete('tab')
            else p.set('tab', v)
            return p
          },
          { replace: true },
        )
      }
      className="flex min-h-0 flex-1 flex-col gap-3.5"
    >
      <Header pkg={pkg} jobId={jobId} />

      <TabsList className="h-auto gap-0.5 rounded-full bg-card p-[5px]">
        {TABS.map((t) => (
          <TabsTrigger
            key={t.id}
            value={t.id}
            className="h-auto flex-none rounded-full px-2.5 py-[9px] text-[13px] leading-[1.5] font-semibold text-ink hover:bg-muted data-active:bg-primary data-active:text-white data-active:shadow-none data-active:hover:bg-primary"
          >
            {t.label}
          </TabsTrigger>
        ))}
      </TabsList>

      <TabsContent value="document" className="flex min-h-0 flex-1 flex-col">
        {jobId ? <DocumentTab pkg={pkg} jobId={jobId} /> : <NotReady pkg={pkg} />}
      </TabsContent>
      <TabsContent value="report">{jobId ? <ReportDownloads jobId={jobId} /> : <NotReady pkg={pkg} />}</TabsContent>
      {TABS.slice(1, -1).map((t) => (
        <TabsContent key={t.id} value={t.id}>
          <div className="rounded-3xl bg-card px-8 py-10 text-[14px] text-muted-foreground">
            Вкладка «{t.label}» ещё не свёрстана.
          </div>
        </TabsContent>
      ))}
    </Tabs>
  )
}
