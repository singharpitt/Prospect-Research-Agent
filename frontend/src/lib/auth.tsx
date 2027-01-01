/**
 * Authentication state for the single operator.
 *
 * Asks the API whether a login is configured and whether this browser is in a
 * session. When login is disabled the app behaves exactly as before — the API
 * is reached through the proxy's token — so this context is inert in that case.
 */

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";

import { api, ApiError, type AuthStatus } from "./api";

interface AuthContextValue {
  loading: boolean;
  loginEnabled: boolean;
  authenticated: boolean;
  emailRequired: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<AuthStatus>({
    login_enabled: false,
    authenticated: true,
    email_required: false,
  });

  const refresh = useCallback(async () => {
    try {
      const me = await api.get<AuthStatus>("/api/auth/me");
      setStatus(me);
    } catch {
      // If /me itself cannot be reached, assume a login is needed rather than
      // silently showing the app; a closed door is the safe default.
      setStatus({ login_enabled: true, authenticated: false, email_required: true });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (email: string, password: string) => {
      await api.post("/api/auth/login", { email, password });
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(async () => {
    try {
      await api.post("/api/auth/logout");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
    }
    await refresh();
  }, [refresh]);

  return (
    <AuthContext.Provider
      value={{
        loading,
        loginEnabled: status.login_enabled,
        authenticated: status.authenticated,
        emailRequired: status.email_required,
        login,
        logout,
        refresh,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
