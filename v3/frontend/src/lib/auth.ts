"use client";

import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  type ReactNode,
} from "react";
import { login as apiLogin, signup as apiSignup } from "@/lib/api";

interface User {
  email: string;
  name?: string;
}

interface AuthContextType {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, name: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextType>({
  user: null,
  token: null,
  loading: true,
  login: async () => {},
  signup: async () => {},
  logout: () => {},
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Check for existing token on mount
    const stored = localStorage.getItem("sf_token");
    if (stored) {
      setToken(stored);
      // Decode basic user info from token if possible
      try {
        const payload = JSON.parse(atob(stored.split(".")[1]));
        setUser({ email: payload.email || payload.sub || "", name: payload.name });
      } catch {
        setUser({ email: "" });
      }
    }
    setLoading(false);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const data = await apiLogin(email, password);
    setToken(data.access_token);
    setUser({ email });
  }, []);

  const signup = useCallback(
    async (email: string, password: string, name: string) => {
      const data = await apiSignup(email, password, name);
      setToken(data.access_token);
      setUser({ email, name });
    },
    []
  );

  const logout = useCallback(() => {
    localStorage.removeItem("sf_token");
    setToken(null);
    setUser(null);
    window.location.href = "/login";
  }, []);

  return (
    <AuthContext.Provider value={{ user, token, loading, login, signup, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
