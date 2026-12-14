import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { workspaceApi, type Workspace } from "../lib/api";
import { useAuth } from "./AuthContext";

interface WorkspaceContextValue {
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  isLoading: boolean;
  selectWorkspace: (workspaceId: string) => void;
  refreshWorkspaces: () => Promise<Workspace[]>;
  hasPermission: (code: string) => boolean;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);
const ACTIVE_WS_KEY = "nexus_active_workspace_id";

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeId, setActiveId] = useState<string | null>(() =>
    sessionStorage.getItem(ACTIVE_WS_KEY)
  );
  const [isLoading, setIsLoading] = useState(false);

  const refreshWorkspaces = useCallback(async () => {
    if (!user) {
      setWorkspaces([]);
      return [];
    }
    setIsLoading(true);
    try {
      const list = await workspaceApi.list();
      setWorkspaces(list);
      setActiveId((prev) => {
        const stillExists = prev && list.some((w) => w.id === prev);
        const next = stillExists ? prev : list[0]?.id ?? null;
        if (next) {
          sessionStorage.setItem(ACTIVE_WS_KEY, next);
        } else {
          sessionStorage.removeItem(ACTIVE_WS_KEY);
        }
        return next;
      });
      return list;
    } finally {
      setIsLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void refreshWorkspaces();
  }, [refreshWorkspaces]);

  const selectWorkspace = useCallback((workspaceId: string) => {
    setActiveId(workspaceId);
    sessionStorage.setItem(ACTIVE_WS_KEY, workspaceId);
  }, []);

  const activeWorkspace = workspaces.find((w) => w.id === activeId) ?? workspaces[0] ?? null;

  const hasPermission = useCallback(
    (code: string) => {
      if (!activeWorkspace) return false;
      return activeWorkspace.permissions.includes(code);
    },
    [activeWorkspace]
  );

  return (
    <WorkspaceContext.Provider
      value={{
        workspaces,
        activeWorkspace,
        isLoading,
        selectWorkspace,
        refreshWorkspaces,
        hasPermission,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace must be used within WorkspaceProvider");
  }
  return ctx;
}
