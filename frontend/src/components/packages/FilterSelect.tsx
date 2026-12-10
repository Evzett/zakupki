import { ChevronIcon } from '@/components/icons'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'

export const ALL = 'all'

/**
 * Селект фильтра: подпись 10 px сверху, значение 13 px, шеврон. Серый — внутри белой карточки (экран 01),
 * сиреневый — прямо на фоне страницы (экран «Аналитика ЕИС»: серый на сером не виден).
 */
export function FilterSelect({
  label,
  value,
  allLabel,
  options,
  onChange,
  tone = 'grey',
}: {
  label: string
  value: string
  allLabel?: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
  tone?: 'grey' | 'soft'
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger
        aria-label={label}
        icon={<ChevronIcon className="size-4 shrink-0 text-ink" />}
        className={cn(
          'h-auto gap-2.5 rounded-[14px] border-0 py-[7px] pr-3 pl-3.5 text-left data-[size=default]:h-auto',
          tone === 'soft' ? 'bg-accent-soft hover:bg-secondary' : 'bg-muted hover:bg-[#ebecef]',
        )}
      >
        <span className="flex flex-col leading-[1.5] font-semibold whitespace-nowrap">
          <span className={cn('text-[10px]', tone === 'soft' ? 'text-primary' : 'text-muted-foreground')}>{label}</span>
          <span className="text-[13px] text-ink">
            <SelectValue />
          </span>
        </span>
      </SelectTrigger>
      <SelectContent position="popper" align="start" className="rounded-2xl p-1">
        {allLabel && (
          <SelectItem value={ALL} className="rounded-xl text-[13px]">
            {allLabel}
          </SelectItem>
        )}
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value} className="rounded-xl text-[13px]">
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
