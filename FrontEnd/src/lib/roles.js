// Role names from the Supabase enum `app_role`: admin, manager, employee, viewer.
export const ROLES = {
  ADMIN: "admin",
  MANAGER: "manager",
  EMPLOYEE: "employee",
  VIEWER: "viewer",
};

// Roles that can open the Admin page no matter what.
export const ADMIN_ROLES = [ROLES.ADMIN, ROLES.MANAGER];

// Admin page = admins and managers only. Employees and viewers never get in,
// even when they are the departing employee on a handover.
export function canAccessAdmin(role) {
  return ADMIN_ROLES.includes(role);
}

export function canAuthorQuizzes(role) {
  return role === ROLES.ADMIN || role === ROLES.MANAGER;
}
