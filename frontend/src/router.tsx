import type { ComponentType } from 'react'
import { createBrowserRouter, type RouteObject } from 'react-router'

import { RequireAuth } from '@/auth/RequireAuth'
import { AppShell } from '@/components/layout/AppShell'
import { RouteError } from '@/pages/RouteError'

// Pages are split into their own chunks, so the login screen doesn't download the app.
function page(load: () => Promise<{ default: ComponentType }>): Pick<RouteObject, 'lazy'> {
  return { lazy: async () => ({ Component: (await load()).default }) }
}

export const routes: RouteObject[] = [
  { path: '/login', ...page(() => import('@/pages/LoginPage')), errorElement: <RouteError /> },
  {
    element: <RequireAuth />,
    errorElement: <RouteError />,
    children: [
      {
        element: <AppShell />,
        children: [
          { index: true, ...page(() => import('@/pages/DashboardPage')) },
          { path: 'leads', ...page(() => import('@/pages/LeadsPage')) },
          { path: 'leads/:leadId', ...page(() => import('@/pages/LeadDetailPage')) },
          { path: 'companies', ...page(() => import('@/pages/CompaniesPage')) },
          { path: 'companies/:companyId', ...page(() => import('@/pages/CompanyDetailPage')) },
          { path: 'agent', ...page(() => import('@/pages/AgentPage')) },
          { path: 'agent/:runId', ...page(() => import('@/pages/AgentPage')) },
          { path: 'outreach', ...page(() => import('@/pages/OutreachPage')) },
          { path: 'pipeline', ...page(() => import('@/pages/PipelinePage')) },
          { path: 'follow-ups', ...page(() => import('@/pages/FollowUpsPage')) },
          { path: 'approvals', ...page(() => import('@/pages/ApprovalsPage')) },
          { path: 'evaluation', ...page(() => import('@/pages/EvaluationPage')) },
          { path: 'settings', ...page(() => import('@/pages/SettingsPage')) },
          { path: '*', ...page(() => import('@/pages/NotFoundPage')) },
        ],
      },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
