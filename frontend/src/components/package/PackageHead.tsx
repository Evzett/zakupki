// Шапка пакета (ZAKUP-117): название, номер закупки и заказчик правятся на месте.
// Клик по полю → ввод → Enter или уход с поля сохраняет, Esc отменяет. Значения по умолчанию — из разбора файлов;
// если не нашли — серая подсказка «Укажите …».
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { toast } from 'sonner'

import { usePatchPackage } from '@/api/queries'
import type { PackageDetail, PackagePatch } from '@/api/types'
import { cn } from '@/lib/utils'

function EditableText({
  value,
  placeholder,
  onSave,
  className,
  required,
  label,
  prefix = '',
}: {
  value: string | null
  placeholder: string
  /** true — сохранили, false — сервер отказал, поле остаётся открытым */
  onSave: (v: string | null) => Promise<boolean>
  className?: string
  required?: boolean
  label: string
  /** Показывается перед значением вне правки, например «№ » */
  prefix?: string
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const editing = draft !== null

  useEffect(() => {
    if (editing) input.current?.select()
  }, [editing])

  async function commit() {
    if (draft === null || saving) return
    const next = draft.trim() || null
    if (next === (value ?? null)) return setDraft(null)
    if (required && !next) {
      toast.error(`${label}: не может быть пустым`)
      return input.current?.focus()
    }
    setSaving(true)
    const ok = await onSave(next)
    setSaving(false)
    if (ok) setDraft(null)
    else input.current?.focus()
  }

  if (editing)
    return (
      <input
        ref={input}
        aria-label={label}
        value={draft}
        placeholder={placeholder}
        disabled={saving}
        size={Math.max(draft.length, placeholder.length) + 2}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault()
            commit()
          } else if (e.key === 'Escape') {
            e.preventDefault()
            e.stopPropagation()
            setDraft(null)
          }
        }}
        className={cn(
          '-mx-1.5 max-w-full min-w-0 rounded-md bg-card px-1.5 outline-none ring-2 ring-primary/40 placeholder:font-normal placeholder:text-muted-foreground disabled:opacity-60',
          className,
        )}
      />
    )

  return (
    <button
      type="button"
      title="Нажмите, чтобы изменить"
      aria-label={`${label}: ${value || placeholder}`}
      onClick={() => setDraft(value ?? '')}
      className={cn(
        '-mx-1.5 min-w-0 cursor-text truncate rounded-md px-1.5 text-left transition-colors hover:bg-muted',
        !value && 'font-normal text-muted-foreground italic',
        className,
      )}
    >
      {value ? prefix + value : placeholder}
    </button>
  )
}

function usePatch(pkg: PackageDetail) {
  const patch = usePatchPackage(pkg.id)
  return (fields: PackagePatch) =>
    patch.mutateAsync(fields).then(
      () => true,
      (e: Error) => {
        toast.error('Не удалось сохранить', { description: e.message })
        return false
      },
    )
}

/** Название пакета — заголовок h1, правится по клику */
export function PackageTitle({ pkg }: { pkg: PackageDetail }) {
  const save = usePatch(pkg)
  return (
    <h1 className="flex min-w-0 text-[28px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">
      <EditableText
        label="Название пакета"
        value={pkg.title}
        placeholder="Укажите название пакета"
        required
        onSave={(v) => save({ title: v ?? '' })}
      />
    </h1>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-1.5 font-golos whitespace-nowrap">
      <span className="text-[12px] leading-[17px] tracking-[-0.02em] text-info-label">{label}</span>
      <span className="flex min-w-0 text-[14px] leading-5 font-medium tracking-[-0.02em] text-info-value">{children}</span>
    </div>
  )
}

/** «Закупка № …» и «Заказчик …» в строке под названием */
export function PackageMetaFields({ pkg }: { pkg: PackageDetail }) {
  const save = usePatch(pkg)
  return (
    <>
      <Field label="Закупка">
        <EditableText
          label="Номер закупки"
          value={pkg.purchase_number}
          placeholder="Укажите номер закупки"
          prefix="№ "
          onSave={(v) => save({ purchase_number: v })}
          className="tabular-nums"
        />
      </Field>
      <Field label="Заказчик">
        <EditableText
          label="Заказчик"
          value={pkg.customer}
          placeholder="Укажите заказчика"
          onSave={(v) => save({ customer: v })}
          className="max-w-[420px]"
        />
      </Field>
    </>
  )
}
