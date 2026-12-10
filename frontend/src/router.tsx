import { createBrowserRouter, Navigate } from 'react-router'

import { AppLayout } from '@/components/layout/AppLayout'
import { AnalyticsScreen } from '@/screens/AnalyticsScreen'
import { EisNoticesScreen } from '@/screens/EisNoticesScreen'
import { MvpScreen } from '@/screens/MvpScreen'
import { PackageScreen } from '@/screens/PackageScreen'
import { PackagesScreen } from '@/screens/PackagesScreen'
import { PlaceholderScreen } from '@/screens/PlaceholderScreen'

export const router = createBrowserRouter([
  // MVP-демо (Figma «MVP — экраны и A/B», вариант Б) — без левого меню и вкладок
  { path: 'mvp', element: <MvpScreen /> },
  { path: 'mvp/:id', element: <MvpScreen /> },
  {
    element: <AppLayout />,
    children: [
      { index: true, element: <Navigate to="/packages" replace /> },
      { path: 'packages', element: <PackagesScreen /> },
      { path: 'packages/:id', element: <PackageScreen /> },
      { path: 'new', element: <PlaceholderScreen title="Новая проверка" text="Загрузка файлов, режим проверки и ход проверки — экран 07 макета." /> },
      { path: 'analytics', element: <AnalyticsScreen /> },
      { path: 'analytics/notices', element: <EisNoticesScreen /> },
      { path: 'norms', element: <PlaceholderScreen title="База НПА" text="Справочник ГОСТ, СП, СНиП и законов со статусами." /> },
      { path: 'help', element: <PlaceholderScreen title="Как это работает" text="Как ревизор находит ошибки в пакете ТЗ." /> },
      { path: '*', element: <PlaceholderScreen title="Страница не найдена" text="Такой страницы нет." /> },
    ],
  },
])
