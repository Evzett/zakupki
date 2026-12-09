import type { ComponentType, SVGProps } from 'react'
import { NavLink } from 'react-router'

import { useSummary } from '@/api/queries'
import { isMock } from '@/api/client'
import { BookIcon, ChartIcon, FolderIcon, HelpIcon, UploadIcon } from '@/components/icons'
import { cn } from '@/lib/utils'

type Icon = ComponentType<SVGProps<SVGSVGElement>>

function NavItem({ to, icon: Icon, label, badge }: { to: string; icon: Icon; label: string; badge?: number }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        cn(
          'group flex w-full items-center gap-3 rounded-full py-[11px] pr-3 pl-3.5 text-[14px] leading-[1.5] transition-colors',
          'focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none',
          isActive
            ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground'
            : 'font-medium text-sidebar-foreground hover:bg-white/6',
        )
      }
    >
      {({ isActive }) => (
        <>
          <Icon className={cn('size-4 shrink-0', isActive ? 'text-ink' : 'text-sidebar-muted')} />
          <span className="min-w-0 flex-1 truncate">{label}</span>
          {badge != null && (
            <span
              className={cn(
                'rounded-full bg-primary px-2 py-0.5 text-[11px] leading-[1.5] font-bold',
                isActive ? 'text-primary-foreground' : 'text-white',
              )}
            >
              {badge}
            </span>
          )}
        </>
      )}
    </NavLink>
  )
}

function SectionLabel({ children }: { children: string }) {
  return (
    <div className="w-full px-2.5 pt-3 pb-2 text-[11px] leading-[1.5] font-semibold tracking-[0.08em] text-sidebar-muted">
      {children}
    </div>
  )
}

export function Sidebar() {
  const summary = useSummary()

  return (
    <aside className="sticky top-0 flex h-screen w-[245px] shrink-0 flex-col items-start gap-1 rounded-tr-[4px] bg-sidebar px-3.5 pt-6 pb-3.5">
      <div className="flex flex-col px-2 pb-2.5 leading-[1.5] whitespace-nowrap">
        <span className="text-[16px] font-bold text-white">ИИ-ревизор</span>
        <span className="text-[11px] text-sidebar-muted">проверка ТЗ по 44-ФЗ</span>
      </div>

      <SectionLabel>МЕНЮ</SectionLabel>
      <nav className="flex w-full flex-col gap-1">
        <NavItem to="/packages" icon={FolderIcon} label="Пакеты" badge={summary.data?.total} />
        <NavItem to="/new" icon={UploadIcon} label="Новая проверка" />
        <NavItem to="/analytics" icon={ChartIcon} label="Аналитика ЕИС" />
        {/* справочника НПА на сервере пока нет (P2) — число только в демо-данных */}
        <NavItem to="/norms" icon={BookIcon} label="База НПА" badge={isMock ? 214 : undefined} />
      </nav>

      <SectionLabel>ПОМОЩЬ</SectionLabel>
      <NavItem to="/help" icon={HelpIcon} label="Как это работает" />

      <div className="flex-1" />

      {/* входа пока нет (демо без авторизации, ТЗ раздел 5) — профиль из макета */}
      <div className="flex w-full items-center gap-2.5 rounded-2xl bg-ink px-3 py-2.5">
        <div className="flex size-[34px] shrink-0 items-center justify-center rounded-full bg-lavender text-[12px] font-bold text-primary">
          ИА
        </div>
        <div className="flex min-w-0 flex-col leading-[1.5] whitespace-nowrap">
          <span className="text-[13px] font-semibold text-white">Иванова А. С.</span>
          <span className="text-[11px] text-sidebar-muted">специалист АГЗ</span>
        </div>
      </div>
    </aside>
  )
}
