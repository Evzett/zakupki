import { Outlet } from 'react-router'

import { isMock } from '@/api/client'
import { Sidebar } from './Sidebar'

/** Макет 1440 × 960: сайдбар 245 px, отступ 18 px, справа 24 px */
export function AppLayout() {
  return (
    <div className="flex min-h-screen bg-background">
      <Sidebar />
      <main className="flex h-screen min-w-0 flex-1 flex-col overflow-y-auto pt-3 pr-6 pb-4 pl-[18px]">
        <Outlet />
      </main>
      {isMock && (
        <div className="pointer-events-none fixed right-3 bottom-3 rounded-full bg-ink/80 px-3 py-1 text-[11px] font-semibold text-white">
          демо-данные
        </div>
      )}
    </div>
  )
}
