import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { endpoints as E } from '../api/endpoints';
import { http, setUnauthorizedHandler } from '../api/http';
import { isApiError } from '../api/problem';
import type { CurrentUser, RoleName } from '../api/types';
import { can as canFn, userRoles, type Permission } from './rbac';

type AuthState = 'loading' | 'authenticated' | 'anonymous';

interface AuthContextValue {
  state: AuthState;
  user: CurrentUser | null;
  roles: RoleName[];
  /** Причина перехода на экран входа (например, истёкшая сессия). */
  reason: 'expired' | null;
  can: (p: Permission) => boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** /auth/me может вернуть пользователя напрямую или в обёртке { user }. */
function unwrapUser(body: unknown): CurrentUser | null {
  if (!body || typeof body !== 'object') return null;
  const o = body as Record<string, unknown>;
  const u = (o.user && typeof o.user === 'object' ? o.user : o) as CurrentUser;
  if (!u.roles && Array.isArray(o.roles)) u.roles = o.roles as string[];
  return u;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<AuthState>('loading');
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [reason, setReason] = useState<'expired' | null>(null);

  const refresh = useCallback(async () => {
    try {
      const me = unwrapUser(await http.get<unknown>(E.auth.me));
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
      await http.post(E.auth.login, { username, password });
      setReason(null);
      qc.clear();
      await refresh();
    },
    [qc, refresh],
  );

  const logout = useCallback(async () => {
    try {
      await http.post(E.auth.logout);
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
