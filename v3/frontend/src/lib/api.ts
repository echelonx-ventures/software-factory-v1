export interface User {
  id: string;
  email: string;
  full_name: string | null;
  org_id: string;
  is_platform_admin: boolean;
  /** Building and paying have to wait until this is false. */
  must_confirm_email: boolean;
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

export const sendEmailCode = () => api<void>("/auth/email/send-code", "POST");
export const confirmEmail = (code: string) => api<void>("/auth/email/confirm", "POST", { code });

export const updateMe = (full_name: string) => api<void>("/auth/me", "PATCH", { full_name });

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

// -- Billing --

export interface Usage {
  builds: number;
  tokens: number;
}

export interface CurrentPlan {
  plan: string;
  monthly_cost: number;
  quota: { builds: number | null; tokens_k: number | null };
}

export const getUsage = (orgId: string) => api<Usage>(`/billing/usage?org_id=${orgId}`);

export const getCurrentPlan = (orgId: string) => api<CurrentPlan>(`/billing/plan?org_id=${orgId}`);

export interface Subscription {
  id: string;
  plan: string;
  amount: number;
  currency: string;
  status: "pending" | "active" | "past_due" | "ended";
  provider: string;
  checkout_url: string | null;
  period_end: string | null;
  cancel_at_period_end: boolean;
  /** Only for payments an administrator confirms. */
  instructions: string | null;
  reference: string | null;
}

export interface Billing {
  current: Subscription | null;
  pending: Subscription | null;
  providers: { id: string; name: string }[];
  payments: {
    amount: number;
    currency: string;
    paid_at: string;
    receipt_url: string | null;
    plan: string;
    invoice: { id: string; number: string } | null;
  }[];
  /** Null while tax is turned off. */
  tax: { details: BillingDetails | null; quotes: Record<string, Quote> } | null;
}

export interface BillingDetails {
  name: string;
  address: string;
  country: string;
  region: string;
  tax_number: string;
}

/** Amounts are decimal strings, so that nothing is lost to rounding. */
export interface Quote {
  net: string;
  taxes: { name: string; percent: string; amount: string }[];
  total: string;
  reverse_charge: boolean;
  note: string;
}

export interface Invoice extends Quote {
  id: string;
  number: string;
  issued_on: string;
  paid_on: string;
  seller: { name: string; address: string; country: string; tax_number: string | null; email: string | null };
  buyer: {
    name: string;
    address: string;
    country: string;
    region: string;
    region_code: string;
    tax_number: string;
  } | null;
  description: string;
  service_code: string | null;
  currency: string;
  footer: string | null;
}

interface Place {
  code: string;
  name: string;
}
export interface Places {
  countries: Place[];
  /** Only for countries where a region must be chosen from a list. */
  regions: Record<string, Place[]>;
}

export const getPlaces = () => api<Places>("/site/places");
export const saveBillingDetails = (orgId: string, details: BillingDetails) =>
  api<Billing>(`/billing/details?org_id=${orgId}`, "PUT", details);
export const getInvoice = (id: string, asAdmin: boolean) =>
  api<Invoice>(`/${asAdmin ? "admin" : "billing"}/invoices/${id}`);

export const getBilling = (orgId: string) => api<Billing>(`/billing/subscription?org_id=${orgId}`);
export const startCheckout = (org_id: string, plan: string, provider_id: string) =>
  api<Billing>("/billing/checkout", "POST", { org_id, plan, provider_id });
export const refreshSubscription = (id: string) =>
  api<Billing>(`/billing/subscriptions/${id}/refresh`, "POST");
export const cancelSubscription = (id: string) =>
  api<Billing>(`/billing/subscriptions/${id}/cancel`, "POST");

// -- Admin --

export type FieldValue = string | number | boolean | null;
export type FieldValues = Record<string, FieldValue>;

export interface FieldSpec {
  key: string;
  label: string;
  kind: "text" | "longtext" | "url" | "email" | "secret" | "integer" | "number" | "boolean" | "select" | "model";
  required: boolean;
  default: FieldValue;
  help: string;
  choices?: { value: string; label: string }[];
}

export interface ProviderType {
  label: string;
  help: string;
  presets: { label: string; values: FieldValues }[];
  fields: FieldSpec[];
}

export interface Catalog {
  provider_kinds: Record<string, { label: string; help: string; types: Record<string, ProviderType> }>;
  setting_groups: { label: string; fields: FieldSpec[] }[];
  sign_in_callback: string | null;
  payment_webhook: string | null;
}

export interface Provider {
  id: string;
  kind: string;
  type: string;
  name: string;
  enabled: boolean;
  values: FieldValues;
  saved_secrets: string[];
  tested_at: string | null;
  test_error: string | null;
}

export interface Plan {
  code: string;
  name: string;
  price_monthly: number;
  currency: string;
  builds: number | null;
  tokens_k: number | null;
  api_requests: number | null;
  features: string[];
  is_public: boolean;
  is_default: boolean;
}

export interface AdminOrganization {
  id: string;
  name: string;
  plan: string;
  owner_email: string | null;
  builds_this_month: number;
}

type ProviderForm = { name: string; values: FieldValues; enabled: boolean };

export const completeSetup = (code: string) =>
  api<void>("/admin/setup", "POST", { code, public_url: window.location.origin });

export const getCatalog = () => api<Catalog>("/admin/catalog");
export const listProviders = () => api<Provider[]>("/admin/providers");
export const addProvider = (kind: string, type: string, form: ProviderForm) =>
  api<{ id: string }>("/admin/providers", "POST", { kind, type, ...form });
export const updateProvider = (id: string, form: ProviderForm) =>
  api<{ id: string }>(`/admin/providers/${id}`, "PUT", form);
export const deleteProvider = (id: string) => api<void>(`/admin/providers/${id}`, "DELETE");
export const orderProviders = (ids: string[]) => api<void>("/admin/providers/order", "PUT", { ids });
export const testProvider = (id: string) =>
  api<{ ok: boolean; message: string }>(`/admin/providers/${id}/test`, "POST");
export const listModels = (type: string, values: FieldValues, provider_id?: string) =>
  api<{ models: string[] }>("/admin/providers/models", "POST", { type, values, provider_id });

export const getSettings = () => api<FieldValues>("/admin/settings");
export const saveSettings = (values: FieldValues) => api<FieldValues>("/admin/settings", "PUT", values);

export const getPlans = () => api<Plan[]>("/admin/plans");
export const savePlans = (plans: Plan[]) => api<Plan[]>("/admin/plans", "PUT", plans);

export const listOrganizations = (search: string) =>
  api<AdminOrganization[]>(`/admin/organizations?search=${encodeURIComponent(search)}`);
export const changePlan = (orgId: string, plan: string) =>
  api<void>(`/billing/plan?org_id=${orgId}`, "POST", { plan });

export interface ManualPayment {
  id: string;
  reference: string;
  organization: string;
  email: string | null;
  plan: string;
  amount: number;
  currency: string;
  status: "pending" | "active" | "past_due";
  period_end: string | null;
  created_at: string;
}

export const listManualPayments = () => api<ManualPayment[]>("/admin/manual-payments");
export const recordManualPayment = (id: string) =>
  api<ManualPayment[]>(`/admin/manual-payments/${id}/record`, "POST");

export interface Backup {
  id: string;
  status: "requested" | "running" | "done" | "failed";
  file_name: string | null;
  size: number | null;
  /** Names of the storage providers that have a copy. */
  copies: string[];
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export const listBackups = () => api<Backup[]>("/admin/backups");
export const requestBackup = () => api<Backup[]>("/admin/backups", "POST");

export interface TaxRule {
  country: string;
  region: string;
  taxes: { name: string; percent: string }[];
  reverse_charge: boolean;
  note: string;
}

export const listTaxRules = () => api<TaxRule[]>("/admin/tax-rules");
export const saveTaxRules = (rules: TaxRule[]) => api<TaxRule[]>("/admin/tax-rules", "PUT", rules);
export const listInvoices = (first: string, last: string) =>
  api<Invoice[]>(`/admin/invoices?first=${first}&last=${last}`);
export const invoicesCsvUrl = (first: string, last: string) =>
  `/api/backend/admin/invoices.csv?first=${first}&last=${last}`;
