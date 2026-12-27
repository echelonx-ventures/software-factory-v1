export interface User {
  id: string;
  email: string;
  full_name: string | null;
}

export type ProjectStatus = "draft" | "queued" | "building" | "done" | "failed";

export interface Project {
  id: string;
  name: string;
  prompt: string;
  status: ProjectStatus;
  created_at: string;
}

export interface BuildModule {
  module: string;
  status: "queued" | "building" | "done" | "failed";
  duration_ms: number | null;
}

export interface QACheck {
  name: string;
  file: string;
  passed: boolean;
  errors: string[];
}

export interface Build {
  status: ProjectStatus;
  error: string | null;
  progress_percent: number;
  modules: BuildModule[];
  qa: { passed: boolean; summary: string; checks: QACheck[] } | null;
}

export interface Artifact {
  id: string;
  path: string;
  size: number;
}

export interface Overview {
  builds_this_month: number;
  success_rate: number;
  active_projects: number;
  total_projects: number;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** Individual problems, e.g. password rules that weren't met. */
    readonly violations: string[] = []
  ) {
    super(message);
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch {
    throw new ApiError("Could not connect. Check your internet connection.", 0);
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new ApiError(
      body?.error?.message || "Something went wrong. Please try again.",
      res.status,
      body?.error?.details?.violations
    );
  }
  return body.data as T;
}

/** Calls the API through /api/backend, which attaches the session. */
async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  try {
    return await request<T>(`/api/backend${path}`, {
      method,
      ...(body === undefined
        ? {}
        : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      window.location.assign("/login");
    }
    throw error;
  }
}

/** Message to show for anything thrown by this module. */
export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

// -- Auth --

type AuthResult = { user: User } | { mfa_required: true; pending_token: string };

function auth<T>(action: string, data: object = {}): Promise<T> {
  return request<T>("/api/auth", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, ...data }),
  });
}

export const login = (email: string, password: string) =>
  auth<AuthResult>("login", { email, password });

export const verifyMfa = (pending_token: string, totp_code: string) =>
  auth<{ user: User }>("mfa", { pending_token, totp_code });

export const signup = (email: string, password: string, full_name: string) =>
  auth<{ user: User }>("signup", { email, password, full_name });

export const requestPasswordReset = (email: string) =>
  auth<{ message: string }>("forgot", { email });

export const resetPassword = (token: string, new_password: string) =>
  auth<{ message: string }>("reset", { token, new_password });

export const logout = () => auth<void>("logout");

export const getMe = () => api<User>("/auth/me");

// -- Projects --

export const listProjects = () => api<Project[]>("/projects?limit=200");

export const createProject = (name: string, prompt: string) =>
  api<Project>("/projects", "POST", { name, prompt });

export const getProject = (id: string) => api<Project>(`/projects/${id}`);

export const deleteProject = (id: string) => api<void>(`/projects/${id}`, "DELETE");

export const buildProject = (id: string) => api<void>(`/projects/${id}/build`, "POST");

export const getBuild = (id: string) => api<Build>(`/projects/${id}/status`);

export const listArtifacts = (id: string) => api<Artifact[]>(`/projects/${id}/artifacts`);

export const downloadUrl = (id: string) => `/api/backend/projects/${id}/download`;

// -- Dashboard --

export const getDashboard = () => api<Overview>("/dashboard/overview");
