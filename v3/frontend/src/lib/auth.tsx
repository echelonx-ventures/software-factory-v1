"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { getMe, logout as apiLogout, type User } from "@/lib/api";

const PUBLIC_PATHS = ["/", "/login", "/signup", "/forgot-password", "/reset-password", "/terms", "/privacy", "/refunds"];

interface AuthContextType {
  user: User | null;
  /** True until the signed-in user is known. */
  loading: boolean;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const isPublic = PUBLIC_PATHS.includes(usePathname());
  const [user, setUser] = useState<User | null>(null);
  const [settled, setSettled] = useState(false);

  useEffect(() => {
    if (isPublic || user) return;
    // An expired session redirects to /login; on other failures the page still
    // renders and reports its own errors.
    getMe()
      .then(setUser)
      .catch((error) => console.error("Could not load the current user", error))
      .finally(() => setSettled(true));
  }, [isPublic, user]);

  const logout = async () => {
    await apiLogout();
    window.location.assign("/login");
  };

  return (
    <AuthContext.Provider value={{ user, loading: !isPublic && !settled, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
