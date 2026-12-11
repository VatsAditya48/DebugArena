
const normalizeApiHost = (host: string): string => {
  const trimmed = host.trim().replace(/^https?:\/\//, "").replace(/\/$/, "");
  return trimmed.includes(".") ? trimmed : `${trimmed}.onrender.com`;
};

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.VITE_API_HOST
    ? `https://${normalizeApiHost(import.meta.env.VITE_API_HOST)}/api/v1`
    : "http://127.0.0.1:8000/api/v1")
).replace(/\/$/, "");

export const ACCESS_TOKEN_KEY = "debugarena_access_token";
export const USER_STORAGE_KEY = "debugarena_user";
export const AUTH_INVALIDATED_EVENT = "debugarena:auth-invalidated";

export interface ValidationErrorDetail {
  location: string;
  message: string;
  type: string;
}

export class ApiError extends Error {
  status: number;
  details?: ValidationErrorDetail[];

  constructor(
    message: string,
    status: number,
    details?: ValidationErrorDetail[]
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

export async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers);

  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  // Automatically attach the JWT to protected API requests.
  const token =
    typeof window !== "undefined"
      ? window.sessionStorage.getItem(ACCESS_TOKEN_KEY)
      : null;

  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    let details: ValidationErrorDetail[] | undefined;

    try {
      const errorData = await response.json();

      if (typeof errorData.detail === "string") {
        message = errorData.detail;
      } else if (
        Array.isArray(errorData.error?.details) &&
        errorData.error.details.length > 0
      ) {
        details = errorData.error.details as ValidationErrorDetail[];
        message = details
          .map((item) => {
            const field = item.location.replace(/^body\./, "");
            return field ? `${field}: ${item.message}` : item.message;
          })
          .join("; ");
      } else if (typeof errorData.error?.message === "string") {
        message = errorData.error.message;
      } else if (typeof errorData.message === "string") {
        message = errorData.message;
      }
    } catch {
      // Keep the fallback message if the response is not JSON.
    }

    if (
      response.status === 401 &&
      typeof window !== "undefined" &&
      endpoint !== "/auth/login" &&
      endpoint !== "/auth/register"
    ) {
      window.sessionStorage.removeItem(ACCESS_TOKEN_KEY);
      window.sessionStorage.removeItem(USER_STORAGE_KEY);
      window.dispatchEvent(new CustomEvent(AUTH_INVALIDATED_EVENT));
    }

    throw new ApiError(message, response.status, details);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export type AssessmentMode = "standard" | "guided_debugging";

export interface Assessment {
  id: string;
  title: string;
  description: string | null;
  language: string;
  difficulty: "easy" | "medium" | "hard";
  duration_minutes: number;
  question_count: number;
  status: "draft" | "published";
  mode: AssessmentMode;
  created_at: string;
  updated_at: string;
}

export interface AssessmentCreate {
  title: string;
  description?: string | null;
  language: string;
  difficulty: "easy" | "medium" | "hard";
  duration_minutes: number;
  question_count: number;
  mode?: AssessmentMode;
}
