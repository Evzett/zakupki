import { useState } from 'react'
import { toast } from 'sonner'

import { api } from '@/api/client'
import { DownloadIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'

type Format = 'docx' | 'pdf'

const FORMATS: { id: Format; label: string; hint: string }[] = [
  { id: 'docx', label: 'Скачать DOCX', hint: 'можно править в Word' },
  { id: 'pdf', label: 'Скачать PDF', hint: 'для отправки и печати' },
]

/** filename*=utf-8''… из Content-Disposition (FastAPI кодирует кириллицу так) */
function fileName(res: Response, fallback: string): string {
  const cd = res.headers.get('Content-Disposition') ?? ''
  const star = /filename\*=utf-8''([^;]+)/i.exec(cd)
  if (star) return decodeURIComponent(star[1])
  const plain = /filename="?([^";]+)"?/i.exec(cd)
  return plain ? plain[1] : fallback
}

async function errorText(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (typeof body?.detail === 'string') return body.detail
  } catch {
    /* не JSON */
  }
  return `HTTP ${res.status}`
}

/**
 * Сводный отчёт по пакету (ZAKUP-23): DOCX по шаблону docxtpl и тот же документ в PDF (LibreOffice на сервере).
 * Качаем через fetch, а не ссылкой: PDF собирается несколько секунд, и без LibreOffice сервер отвечает 503 —
 * показываем это тостом, а не скачанным JSON с ошибкой.
 */
export function ReportDownloads({ jobId }: { jobId: string }) {
  const [busy, setBusy] = useState<Format | null>(null)

  async function download(format: Format) {
    const url = api.reportUrl(jobId, format)
    if (!url) {
      toast.info('В демо-режиме файлов нет', { description: 'Запустите сервер: python -m reviser serve' })
      return
    }
    setBusy(format)
    try {
      const res = await fetch(url)
      if (!res.ok) throw new Error(await errorText(res))
      const blob = await res.blob()
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = fileName(res, `Отчёт ревизора.${format}`)
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
    } catch (e) {
      toast.error(`Не удалось скачать ${format.toUpperCase()}`, { description: (e as Error).message })
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="flex flex-col gap-4 rounded-3xl bg-card px-8 py-7">
      <div className="flex flex-col gap-1">
        <h2 className="text-[18px] leading-[1.3] font-semibold tracking-[-0.02em] text-ink">Сводный отчёт по пакету</h2>
        <p className="max-w-[640px] text-[13px] leading-[1.5] text-muted-foreground">
          Шапка закупки и файлы пакета, сводка ошибок по типам, таблица противоречий с цитатами из обоих файлов, расчётом
          и рекомендацией, статус НПА со ссылками на замену и что проверить не удалось. Отклонённые замечания («не
          ошибка») в отчёт не попадают.
        </p>
      </div>
      <div className="flex flex-wrap gap-3">
        {FORMATS.map((f) => (
          <div key={f.id} className="flex flex-col items-start gap-1">
            <Button size="pill" disabled={busy !== null} onClick={() => download(f.id)}>
              <DownloadIcon className="size-4" />
              {busy === f.id ? 'Готовим…' : f.label}
            </Button>
            <span className="pl-3 text-[12px] text-muted-foreground">{f.hint}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
