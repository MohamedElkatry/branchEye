// The sign-in endpoints of the .NET API (backend/README.md, "Sign-in").

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details ?? [];
  }
}

async function request(method, path, body) {
  let response;
  try {
    response = await fetch(`/api/auth/${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "unreachable", "We can't reach BranchEye right now. Check your connection and try again.");
  }

  // Several answers have no body: 202, 204, and the 401 from the session cookie check.
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  throw new ApiError(response.status, data?.error ?? "unexpected", data?.message ?? "Something went wrong on our side. Please try again.", data?.details);
}

export const login = (email, password) => request("POST", "login", { email, password });
export const logout = () => request("POST", "logout");
export const getMe = () => request("GET", "me");
export const forgotPassword = (email) => request("POST", "forgot-password", { email });
export const resetPassword = (email, token, newPassword) => request("POST", "reset-password", { email, token, newPassword });
export const changePassword = (currentPassword, newPassword) => request("POST", "change-password", { currentPassword, newPassword });
