// The .NET API (backend/README.md, "Sign-in", "Users", "Company profile", "Settings" and "Branches and products").

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details ?? [];
  }
}

// What to show for a failed request on a signed-in page. After a 401 the session is over: a fresh load shows the sign-in page.
export function messageOf(error) {
  if (error.status === 401) window.location.reload();
  return [error.message, ...(error.details ?? [])].join(" ");
}

async function request(method, path, body) {
  let response;
  try {
    response = await fetch(`/api/${path}`, {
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

export const login = (email, password) => request("POST", "auth/login", { email, password });
export const logout = () => request("POST", "auth/logout");
export const getMe = () => request("GET", "auth/me");
export const forgotPassword = (email) => request("POST", "auth/forgot-password", { email });
export const resetPassword = (email, token, newPassword) => request("POST", "auth/reset-password", { email, token, newPassword });
export const changePassword = (currentPassword, newPassword) => request("POST", "auth/change-password", { currentPassword, newPassword });

// Admin only (the users.manage permission). Each change returns the user as saved.
export const getUsers = () => request("GET", "users");
export const getRoles = () => request("GET", "roles");
export const inviteUser = (user) => request("POST", "users", user);
export const updateUser = (id, user) => request("PUT", `users/${id}`, user);
export const resendInvitation = (id) => request("POST", `users/${id}/resend-invitation`);
export const deactivateUser = (id) => request("POST", `users/${id}/deactivate`);
export const reactivateUser = (id) => request("POST", `users/${id}/reactivate`);

// Admin only (the company.manage permission).
export const getCompany = () => request("GET", "company");
export const updateCompany = (company) => request("PUT", "company", company);

// Everyone gets the branches they can see; changing them needs the company.manage permission. An update replaces every field.
export const getBranches = () => request("GET", "branches");
export const createBranch = (branch) => request("POST", "branches", branch);
export const updateBranch = (id, branch) => request("PUT", `branches/${id}`, branch);

// Everyone can read these; changing them needs the company.manage permission. An update replaces every target and limit.
export const getSettings = () => request("GET", "settings");
export const updateSettings = (settings) => request("PUT", "settings", settings);

// The lists a company keeps: "cost-centers", "waste-reasons", "sales-channels", "payment-methods" and "product-categories".
// Everyone can read them; changing them needs the company.manage permission.
export const getList = (list) => request("GET", list);
export const createListItem = (list, name) => request("POST", list, { name });
export const updateListItem = (list, id, item) => request("PUT", `${list}/${id}`, item);

// Everyone can read the products; changing them needs the company.manage permission. An update replaces every field.
export const getProducts = () => request("GET", "products");
export const createProduct = (product) => request("POST", "products", product);
export const updateProduct = (id, product) => request("PUT", `products/${id}`, product);
