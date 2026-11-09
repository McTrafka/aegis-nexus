import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client';
import { setUnauthorizedHandler } from '../api/http';
import { isApiError } from '../api/problem';
import type { RoleName, UserSummary } from '../api/types';
import { can as canFn, userRoles, type Operation } from './rbac';

type AuthState = 'loading' | 'authenticated' | 'anonymous';

interface AuthContextValue {
  state: AuthState;
  user: UserSummary | null;
  roles: RoleName[];
  /** Причина перехода на экран входа (например, истёкшая сессия). */
  reason: 'expired' | null;
  /** Право на операцию API по матрице backend (contract/permissions.json). */
  can: (op: Operation) => boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<AuthState>('loading');
  const [user, setUser] = useState<UserSummary | null>(null);
  const [reason, setReason] = useState<'expired' | null>(null);

  const refresh = useCallback(async () => {
    try {
      const me = await api.auth.me();
      setUser(me);
      setState(me ? 'authenticated' : 'anonymous');
    } catch (e) {
      setUser(null);
      setState('anonymous');
      if (!isApiError(e) || (e.status !== 401 && e.status !== 403)) throw e;
    }
  }, []);

  useEffect(() => {
    refresh().catch(() => undefined);
  }, [refresh]);

  // Глобальный 401: сессия истекла → очистить кэш и показать вход
  useEffect(() => {
    setUnauthorizedHandler(() => {
      qc.clear();
      setUser(null);
      setReason('expired');
      setState('anonymous');
    });
    return () => setUnauthorizedHandler(null);
  }, [qc]);

  const login = useCallback(
    async (username: string, password: string) => {
      await api.auth.login({ username, password });
      setReason(null);
      qc.clear();
      await refresh();
    },
    [qc, refresh],
  );

  const logout = useCallback(async () => {
    try {
      await api.auth.logout();
    } finally {
      qc.clear();
      setUser(null);
      setReason(null);
      setState('anonymous');
    }
  }, [qc]);

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      user,
      reason,
      roles: userRoles(user),
      can: (p) => canFn(user, p),
      login,
      logout,
      refresh,
    }),
    [state, user, reason, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth вне AuthProvider');
  return ctx;
}
