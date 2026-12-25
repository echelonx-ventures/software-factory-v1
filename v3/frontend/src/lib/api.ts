import axios from "axios";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const client = axios.create({
  baseURL: API_URL,
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

// Inject auth token from cookie-based auth
client.interceptors.request.use((config) => {
  if (typeof window !== "undefined") {
    const token = localStorage.getItem("sf_token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

// Handle 401 responses
client.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401 && typeof window !== "undefined") {
      localStorage.removeItem("sf_token");
      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

// -- Auth --

export async function login(email: string, password: string) {
  const res = await client.post("/auth/login", { email, password });
  if (typeof window !== "undefined") {
    localStorage.setItem("sf_token", res.data.access_token);
  }
  return res.data;
}

export async function signup(
  email: string,
  password: string,
  name: string
) {
  const res = await client.post("/auth/signup", { email, password, name });
  if (typeof window !== "undefined") {
    localStorage.setItem("sf_token", res.data.access_token);
  }
  return res.data;
}

// -- Projects --

export async function listProjects() {
  const res = await client.get("/projects");
  return res.data;
}

export async function createProject(name: string, prompt: string) {
  const res = await client.post("/projects", { name, prompt });
  return res.data;
}

export async function getProject(id: string) {
  const res = await client.get(`/projects/${id}`);
  return res.data;
}

export async function buildProject(id: string) {
  const res = await client.post(`/projects/${id}/build`);
  return res.data;
}

export async function getProjectStatus(id: string) {
  const res = await client.get(`/projects/${id}/status`);
  return res.data;
}

export async function downloadProject(id: string) {
  const token = typeof window !== "undefined" ? localStorage.getItem("sf_token") : null;
  return `${API_URL}/projects/${id}/download}${token ? `?token=${token}` : ""}`;
}

export async function getQaReport(id: string) {
  const res = await client.get(`/projects/${id}/qa`);
  return res.data;
}

// -- Dashboard --

export async function getDashboard() {
  const res = await client.get("/dashboard/overview");
  return res.data;
}

export { client };
