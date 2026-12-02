import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { allPageIds } from "./pages";
import { OWNER, defaultAccess, roles } from "./roles";

// Mock until the backend exists: the current role and the owner's page
// toggles live in localStorage. Later both come from the API.
const ROLE_KEY = "brancheye.role";
// Bump the version when the default access changes (e.g. a new page), so
// browsers holding the old saved list pick up the new defaults.
const ACCESS_KEY = "brancheye.access.v2";

const AccessContext = createContext(null);

function cleanAccess(value) {
  const result = {};
  for (const role of roles) {
    const list = Array.isArray(value?.[role.id]) ? value[role.id] : defaultAccess[role.id];
    result[role.id] = list.filter((id) => allPageIds.includes(id));
  }
  return result;
}

function loadAccess() {
  try {
    return cleanAccess(JSON.parse(localStorage.getItem(ACCESS_KEY)));
  } catch {
    return cleanAccess(defaultAccess);
  }
}

function loadRole() {
  const saved = localStorage.getItem(ROLE_KEY);
  return saved === OWNER || roles.some((role) => role.id === saved) ? saved : "ceo";
}

export function AccessProvider({ children }) {
  const [role, setRole] = useState(loadRole);
  const [access, setAccess] = useState(loadAccess);

  useEffect(() => localStorage.setItem(ROLE_KEY, role), [role]);
  useEffect(() => localStorage.setItem(ACCESS_KEY, JSON.stringify(access)), [access]);

  // Keep other open tabs in sync when the owner changes access there.
  useEffect(() => {
    function onStorage(event) {
      if (event.key === ACCESS_KEY) setAccess(loadAccess());
    }
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const togglePage = useCallback((roleId, pageId) => {
    setAccess((current) => {
      const list = current[roleId] ?? [];
      const next = list.includes(pageId) ? list.filter((id) => id !== pageId) : [...list, pageId];
      return { ...current, [roleId]: next };
    });
  }, []);

  const setRolePages = useCallback((roleId, pageIds) => {
    setAccess((current) => ({ ...current, [roleId]: pageIds }));
  }, []);

  const resetRole = useCallback((roleId) => {
    setAccess((current) => ({ ...current, [roleId]: [...defaultAccess[roleId]] }));
  }, []);

  const value = useMemo(
    () => ({
      role,
      setRole,
      isOwner: role === OWNER,
      access,
      canSee: (pageId) => role !== OWNER && (access[role] ?? []).includes(pageId),
      togglePage,
      setRolePages,
      resetRole,
    }),
    [role, access, togglePage, setRolePages, resetRole],
  );

  return <AccessContext.Provider value={value}>{children}</AccessContext.Provider>;
}

export function useAccess() {
  const value = useContext(AccessContext);
  if (!value) throw new Error("useAccess must be used inside AccessProvider");
  return value;
}
