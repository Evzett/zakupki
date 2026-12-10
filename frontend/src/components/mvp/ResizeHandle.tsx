import { useState } from 'react'

/** Ширина колонки, которую специалист выставил перетаскиванием; запоминается в браузере */
export function usePanelWidth(key: string, initial: number, min: number, max: number) {
  const [w, setW] = useState(() => {
    const saved = Number(localStorage.getItem(`width:${key}`))
    return saved >= min && saved <= max ? saved : initial
  })
  const set = (v: number) => {
    const c = Math.round(Math.min(max, Math.max(min, v)))
    setW(c)
    localStorage.setItem(`width:${key}`, String(c))
  }
  return [w, set] as const
}

/** Полоска между колонками: тянуть мышью — меняет ширину; двойной клик — вернуть как было */
export function ResizeHandle({
  width,
  onChange,
  side,
  initial,
  label,
}: {
  width: number
  onChange: (w: number) => void
  /** с какой стороны от полоски колонка: left — список файлов, right — панель замечания */
  side: 'left' | 'right'
  initial: number
  label: string
}) {
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      title="Потяните, чтобы изменить ширину. Двойной клик — как было"
      onDoubleClick={() => onChange(initial)}
      onPointerDown={(e) => {
        e.preventDefault()
        const startX = e.clientX
        const startW = width
        const el = e.currentTarget
        el.setPointerCapture(e.pointerId)
        const move = (ev: PointerEvent) => onChange(startW + (side === 'left' ? 1 : -1) * (ev.clientX - startX))
        const up = () => {
          el.removeEventListener('pointermove', move)
          el.removeEventListener('pointerup', up)
          document.body.style.cursor = ''
        }
        document.body.style.cursor = 'col-resize'
        el.addEventListener('pointermove', move)
        el.addEventListener('pointerup', up)
      }}
      className="group -mx-2 flex w-3 shrink-0 cursor-col-resize touch-none items-center justify-center select-none"
    >
      <span className="h-10 w-1 rounded-full bg-border transition-colors group-hover:bg-primary/50" />
    </div>
  )
}
