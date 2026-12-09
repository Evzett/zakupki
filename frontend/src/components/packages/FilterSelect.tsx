import { ChevronIcon } from '@/components/icons'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'

export const ALL = 'all'

/** Серый селект фильтра (макет, экран 01): подпись 10 px сверху, значение 13 px, шеврон */
export function FilterSelect({
  label,
  value,
  allLabel,
  options,
  onChange,
}: {
  label: string
  value: string
  allLabel?: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger
        aria-label={label}
        icon={<ChevronIcon className="size-4 shrink-0 text-ink" />}
        className="h-auto gap-2.5 rounded-[14px] border-0 bg-muted py-[7px] pr-3 pl-3.5 text-left hover:bg-[#ebecef] data-[size=default]:h-auto"
      >
        <span className="flex flex-col leading-[1.5] font-semibold whitespace-nowrap">
          <span className="text-[10px] text-muted-foreground">{label}</span>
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
