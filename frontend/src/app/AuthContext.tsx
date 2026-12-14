import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import {
  authApi,
  getStoredRefreshToken,
  refreshSessionToken,
  setAuthTokens,
  userApi,
  type UserProfile,
} from "../lib/api";

interface AuthContextValue {
  user: UserProfile | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, fullName: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function restoreSession() {
      const rt = getStoredRefreshToken();
      if (!rt) {
        if (active) setIsLoading(false);
        return;
      }
      const pair = await refreshSessionToken();
      if (active) {
        setUser(pair ? pair.user : null);
        setIsLoading(false);
      }
    }
    void restoreSession();
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await authApi.login({ email, password });
    setAuthTokens(res.access_token, res.refresh_token);
    setUser(res.user);
  }, []);

  const register = useCallback(async (email: string, fullName: string, password: string) => {
    const res = await authApi.register({ email, full_name: fullName, password });
    setAuthTokens(res.access_token, res.refresh_token);
    setUser(res.user);
  }, []);

  const logout = useCallback(async () => {
    const rt = getStoredRefreshToken();
    try {
      if (rt) {
        await authApi.logout(rt);
      }
    } finally {
      setAuthTokens(null, null);
      setUser(null);
    }
  }, []);

  const refreshUser = useCallback(async () => {
    const profile = await userApi.getMe();
    setUser(profile);
  }, []);

  return (
    <AuthContext.Provider value={{ user, isLoading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
