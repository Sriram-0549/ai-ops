import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./app/AuthContext";
import { WorkspaceProvider } from "./app/WorkspaceContext";
import { AppShell } from "./components/AppShell";
import { LoginPage, RegisterPage } from "./features/auth/AuthPages";
import { OverviewPage } from "./features/dashboard/OverviewPage";
import { AIAgentPage } from "./features/ai-troubleshooting/AIAgentPage";
import { AuditAdminPage } from "./features/admin/AuditAdminPage";
import { ApprovalsPage } from "./features/approvals/ApprovalsPage";
import { ConnectionsPage } from "./features/connections/ConnectionsPage";
import { DeploymentsPage } from "./features/deployments/DeploymentsPage";
import { ExecutionsPage } from "./features/executions/ExecutionsPage";
import { IncidentsPage } from "./features/incidents/IncidentsPage";
import { LogsPage } from "./features/logs/LogsPage";
import { MonitoringPage } from "./features/monitoring/MonitoringPage";
import { OperationsPage } from "./features/operations/OperationsPage";
import { ProjectsPage } from "./features/projects/ProjectsPage";
import { SecretsVaultPage } from "./features/security/SecretsVaultPage";
import { ProfilePage } from "./features/users/ProfilePage";
import { WorkspacesPage } from "./features/workspaces/WorkspacesPage";

function ProtectedRoutes() {
  const { user, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="min-h-screen bg-neutral-50 flex items-center justify-center text-sm text-neutral-500">
        Verifying session...
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return (
    <WorkspaceProvider>
      <AppShell>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/workspaces" element={<WorkspacesPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="/deployments" element={<DeploymentsPage />} />
          <Route path="/operations" element={<OperationsPage />} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/logs" element={<LogsPage />} />
          <Route path="/ai-agent" element={<AIAgentPage />} />
          <Route path="/incidents" element={<IncidentsPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/executions" element={<ExecutionsPage />} />
          <Route path="/audit-admin" element={<AuditAdminPage />} />
          <Route path="/secrets" element={<SecretsVaultPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AppShell>
    </WorkspaceProvider>
  );
}

function PublicOnlyRoute({ children }: { children: React.ReactNode }) {
  const { user, isLoading } = useAuth();
  if (isLoading) return null;
  if (user) return <Navigate to="/" replace />;
  return <>{children}</>;
}

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route
          path="/login"
          element={
            <PublicOnlyRoute>
              <LoginPage />
            </PublicOnlyRoute>
          }
        />
        <Route
          path="/register"
          element={
            <PublicOnlyRoute>
              <RegisterPage />
            </PublicOnlyRoute>
          }
        />
        <Route path="/*" element={<ProtectedRoutes />} />
      </Routes>
    </AuthProvider>
  );
}

export default App;
