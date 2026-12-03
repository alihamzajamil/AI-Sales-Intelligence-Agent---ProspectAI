import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import {
  login as apiLogin,
  logout as apiLogout,
  onSessionChange,
  refreshSession,
  type CurrentUser,
} from '@/lib/api/client'

import { AuthContext, type AuthState } from './context'

// Resuming the session from the refresh cookie must happen once per page load. React's
// StrictMode mounts components twice in development, and a second refresh would present
// an already-rotated token, which the backend treats as token theft.
let initialSession: Promise<CurrentUser | null> | null = null

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<{ status: AuthState['status']; user: CurrentUser | null }>({
    status: 'loading',
    user: null,
  })

  useEffect(() => {
    const unsubscribe = onSessionChange((user) => {
      setState({ status: user ? 'authenticated' : 'anonymous', user })
      // Cached data belongs to the previous user; never show it to the next one.
      if (!user) queryClient.clear()
    })
    initialSession ??= refreshSession()
    void initialSession.then((user) =>
      setState({ status: user ? 'authenticated' : 'anonymous', user }),
    )
    return unsubscribe
  }, [queryClient])

  const login = useCallback(async (email: string, password: string) => {
    await apiLogin(email, password)
  }, [])

  const logout = useCallback(async () => {
    await apiLogout()
  }, [])

  const value = useMemo<AuthState>(
    () => ({
      ...state,
      login,
      logout,
      isManager: state.user?.role === 'admin' || state.user?.role === 'manager',
      isAdmin: state.user?.role === 'admin',
    }),
    [state, login, logout],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}
