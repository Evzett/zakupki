import type { PackageStatus } from '@/api/types'
import { cn } from '@/lib/utils'

// Цвета статусов — макет, экран 01 (столбец «Статус»)
const STYLE: Record<PackageStatus, string> = {
  has_errors: 'bg-error text-white',
  failed: 'bg-error text-white',
  checking: 'bg-accent-soft text-primary',
  review: 'bg-accent-soft text-primary',
  returned: 'bg-returned text-muted-foreground',
  clean: 'bg-muted text-ink',
  new: 'bg-muted text-muted-foreground',
}

const SHORT: Partial<Record<PackageStatus, string>> = { returned: 'Возвращён' }

export function StatusBadge({
  status,
  label,
  dot = true,
  className,
}: {
  status: PackageStatus
  label: string
  dot?: boolean
  className?: string
}) {
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center gap-1.5 rounded-full px-[11px] py-[5px] text-[12px] leading-[1.5] font-semibold whitespace-nowrap',
        STYLE[status],
        className,
      )}
    >
      {dot && <span className="size-1.5 shrink-0 rounded-full bg-current" aria-hidden />}
      {SHORT[status] ?? label}
    </span>
  )
}
