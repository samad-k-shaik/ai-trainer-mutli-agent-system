import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router'

import { Layout } from '@/components/layout'
import { Toaster } from '@/components/ui/sonner'
import { ActionDetailPage } from '@/pages/action-detail'
import { ComposePage } from '@/pages/compose'
import { QueuePage } from '@/pages/queue'
import { SessionsPage } from '@/pages/sessions'
import { SettingsPage } from '@/pages/settings'
import { StudentsPage } from '@/pages/students'
import { TemplatesPage } from '@/pages/templates'

import './index.css'

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 2_000, retry: 1 } },
})

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <QueuePage /> },
      { path: '/actions/:id', element: <ActionDetailPage /> },
      { path: '/compose', element: <ComposePage /> },
      { path: '/students', element: <StudentsPage /> },
      { path: '/sessions', element: <SessionsPage /> },
      { path: '/templates', element: <TemplatesPage /> },
      { path: '/settings', element: <SettingsPage /> },
    ],
  },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
      <Toaster richColors />
    </QueryClientProvider>
  </StrictMode>,
)
