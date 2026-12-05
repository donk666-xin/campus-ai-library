"use client";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, setCsrfToken, type AuthResult, type User, errorMessage } from "@/lib/api";

type AuthState = {
  user: User | null; loading: boolean; error: string;
  refresh: () => Promise<void>; accept: (result: AuthResult) => void; logout: () => Promise<void>;
  siteName: string; registrationEnabled: boolean; logoUrl: string | null; tagline: string;
};
const AuthContext = createContext<AuthState | null>(null);
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [siteName, setSiteName] = useState("Campus AI Library");
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [tagline, setTagline] = useState("校园知识，共同建设");
  const [registrationEnabled, setRegistrationEnabled] = useState(true);
  const accept = useCallback((result: AuthResult) => { setCsrfToken(result.csrf_token); setUser(result.user); setError(""); }, []);
  const refresh = useCallback(async () => {
    try { accept(await api<AuthResult>("/auth/me")); }
    catch (err) { setUser(null); setCsrfToken(""); if (!(err instanceof ApiError && err.status === 401)) setError(errorMessage(err)); }
    finally { setLoading(false); }
  }, [accept]);
  useEffect(() => {
    let active = true;
    api<AuthResult>("/auth/me").then((result) => { if (active) accept(result); })
      .catch((err) => { if (active && !(err instanceof ApiError && err.status === 401)) setError(errorMessage(err)); })
      .finally(() => { if (active) setLoading(false); });
    api<{ name: string; registration_enabled: boolean; logo_url: string | null; tagline: string; primary_color: string }>("/site")
      .then((site) => { setSiteName(site.name); setRegistrationEnabled(site.registration_enabled); setLogoUrl(site.logo_url); setTagline(site.tagline); if (/^#[0-9a-fA-F]{6}$/.test(site.primary_color)) document.documentElement.style.setProperty("--primary", site.primary_color); })
      .catch(() => {});
    return () => { active = false; };
  }, [accept]);
  const logout = async () => {
    try { await api<void>("/auth/logout", { method: "POST" }); }
    catch (err) { if (!(err instanceof ApiError && err.status === 401)) throw err; }
    setUser(null); setCsrfToken("");
  };
  return <AuthContext.Provider value={{ user, loading, error, refresh, accept, logout, siteName, registrationEnabled, logoUrl, tagline }}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("AuthProvider is required");
  return auth;
}
