import { ArrowIcon } from '@/components/icons'
import { cn } from '@/lib/utils'

type Tone = 'accent' | 'soft' | 'white'

const TONE: Record<Tone, { card: string; title: string; caption: string; button: string }> = {
  accent: { card: 'bg-primary text-white', title: 'text-white', caption: 'text-white', button: 'bg-white' },
  soft: { card: 'bg-accent-soft text-ink', title: 'text-ink', caption: 'text-ink/75', button: 'bg-white' },
  white: { card: 'bg-card text-ink', title: 'text-ink', caption: 'text-muted-foreground', button: 'bg-muted' },
}

/** Карточка с цифрой (docs/design.md): заголовок капсом, стрелка, цифра 75 px, подпись */
export function KpiCard({
  title,
  value,
  caption,
  tone = 'white',
  active,
  onOpen,
  actionLabel,
}: {
  title: string
  /** число или готовая строка («38 %», «1,7») */
  value: number | string | undefined
  caption: string
  tone?: Tone
  active?: boolean
  /** без onOpen стрелки нет — карточка только показывает цифру */
  onOpen?: () => void
  actionLabel?: string
}) {
  const t = TONE[tone]
  return (
    <div
      className={cn(
        'flex min-w-0 flex-1 flex-col justify-center gap-1.5 rounded-3xl pt-4 pr-[18px] pb-5 pl-5 transition-shadow',
        t.card,
        active && 'ring-2 ring-primary ring-offset-2 ring-offset-background',
      )}
    >
      <div className="flex h-[29px] items-center gap-2 pb-2">
        <p className={cn('min-w-0 flex-1 truncate text-[12px] leading-[1.5] font-bold tracking-[0.05em]', t.title)}>
          {title}
        </p>
        {onOpen && (
          <button
            type="button"
            onClick={onOpen}
            aria-label={actionLabel}
            title={actionLabel}
            className={cn(
              'flex size-8 shrink-0 items-center justify-center rounded-full text-ink transition-transform hover:scale-105',
              'focus-visible:ring-2 focus-visible:ring-ink focus-visible:outline-none',
              t.button,
            )}
          >
            <ArrowIcon className="size-4" />
          </button>
        )}
      </div>
      <p className="h-[60px] text-[75px] leading-[0.8] font-semibold tracking-[-0.03em] tabular-nums">
        {value ?? '–'}
      </p>
      <p className={cn('truncate text-[12px] leading-[1.5]', t.caption)}>{caption}</p>
    </div>
  )
}
