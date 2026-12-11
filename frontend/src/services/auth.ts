
import {
  apiRequest,
  ACCESS_TOKEN_KEY,
  USER_STORAGE_KEY,
} from "./api";

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  role: string;
}

interface LoginResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

// Store authenticated user information.
export function saveAuthUser(user: AuthUser): void {
  sessionStorage.setItem(
    USER_STORAGE_KEY,
    JSON.stringify(user)
  );
}

// Retrieve stored user information.
export function getAuthUser(): AuthUser | null {
  const stored = sessionStorage.getItem(USER_STORAGE_KEY);

  if (!stored) return null;

  try {
    return JSON.parse(stored) as AuthUser;
  } catch {
    return null;
  }
}

// Clear the local authentication session.
export function clearAuthUser(): void {
  sessionStorage.removeItem(ACCESS_TOKEN_KEY);
  sessionStorage.removeItem(USER_STORAGE_KEY);
}

// Register a candidate account using the backend API.
export async function registerCandidate(
  fullName: string,
  email: string,
  password: string
): Promise<AuthUser> {
  return apiRequest<AuthUser>("/auth/register", {
    method: "POST",
    body: JSON.stringify({
      full_name: fullName,
      email,
      password,
    }),
  });
}

// Authenticate recruiter or candidate using the real backend.
export async function login(
  email: string,
  password: string
): Promise<AuthUser> {
  clearAuthUser();

  const response = await apiRequest<LoginResponse>(
    "/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }
  );

  sessionStorage.setItem(
    ACCESS_TOKEN_KEY,
    response.access_token
  );

  saveAuthUser(response.user);
  return response.user;
}

// Verify the current session with the backend.
export async function getCurrentUser(): Promise<AuthUser> {
  const token = sessionStorage.getItem(ACCESS_TOKEN_KEY);
  if (!token) {
    throw new Error("Not authenticated.");
  }

  const user = await apiRequest<AuthUser>("/auth/me");
  saveAuthUser(user);
  return user;
}

// Revoke the backend session and clear local state.
export async function logout(): Promise<void> {
  const token = sessionStorage.getItem(ACCESS_TOKEN_KEY);
  try {
    if (token) {
      await apiRequest("/auth/logout", {
        method: "POST",
      });
    }
  } finally {
    clearAuthUser();
  }
}
