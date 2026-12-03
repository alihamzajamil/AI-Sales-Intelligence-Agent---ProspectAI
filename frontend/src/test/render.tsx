import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { vi } from 'vitest'

import { AuthContext, type AuthState } from '@/auth/context'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { User } from '@/lib/api/types'
import { routes } from '@/router'
import { ThemeProvider } from '@/theme/ThemeProvider'

import { manager } from './fixtures'

/**
 * Renders the real route tree at `path` as a signed-in user. Auth is a static context value
 * rather than the refresh-cookie flow, which has its own tests in the client suite.
 */
export function renderApp(path: string, { user = manager }: { user?: User } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  const auth: AuthState = {
    status: 'authenticated',
    user,
    isManager: user.role === 'admin' || user.role === 'manager',
    isAdmin: user.role === 'admin',
    login: vi.fn(),
    logout: vi.fn(),
  }
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const view = render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <AuthContext value={auth}>
          <TooltipProvider>
            <RouterProvider router={router} />
          </TooltipProvider>
        </AuthContext>
      </QueryClientProvider>
    </ThemeProvider>,
  )
  return { ...view, router, queryClient, user: userEvent.setup() }
}
