import React, { useState } from "react";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  Activity,
  Bell,
  BookOpen,
  Camera,
  Cpu,
  FileText,
  Layers,
  LayoutDashboard,
  PlaySquare,
  Puzzle,
  Settings,
  LogOut,
} from "lucide-react";
import { apiRequest } from "./services/api";
import { useAuthStore } from "./stores/authStore";
import { Badge, Button, Card } from "./components/ui/Primitives";
import { DashboardPage } from "./pages/Dashboard";
import { CamerasPage } from "./pages/Cameras";
import { AIModelsPage } from "./pages/AIModels";
import { LogicLibraryPage } from "./pages/LogicLibrary";
import { PipelineBuilderPage } from "./pages/PipelineBuilder";
import { LiveMonitoringPage } from "./pages/LiveMonitoring";
import { EventsPage } from "./pages/Events";
import { DeploymentsPage } from "./pages/Deployments";
import { LogsPage } from "./pages/Logs";
import { SettingsPage } from "./pages/Settings";
import { UserGuidePage } from "./pages/UserGuide";

const queryClient = new QueryClient();

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/cameras", label: "Cameras", icon: Camera },
  { to: "/models", label: "AI Models", icon: Cpu },
  { to: "/logic", label: "Logic Library", icon: Puzzle },
  { to: "/pipeline-builder", label: "Pipeline Builder", icon: Layers },
  { to: "/live", label: "Live Monitoring", icon: PlaySquare },
  { to: "/events", label: "Events", icon: Bell },
  { to: "/deployments", label: "Deployments", icon: Activity },
  { to: "/logs", label: "Logs", icon: FileText },
  { to: "/settings", label: "Settings", icon: Settings },
  { to: "/guide", label: "User Guide", icon: BookOpen },
];

const LoginScreen: React.FC = () => {
  const setAuth = useAuthStore((s) => s.setAuth);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("changeme123");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await apiRequest<{ access_token: string; user: { id: string; username: string; role: "admin" | "operator" | "viewer" } }>(
        "/api/v1/auth/login",
        { method: "POST", body: JSON.stringify({ username, password }) }
      );
      setAuth(res.access_token, res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#0b0f14] p-4">
      <Card className="w-full max-w-md space-y-5 p-6">
        <div className="space-y-1">
          <div className="text-xs font-semibold uppercase tracking-widest text-[#76b900]">NVIDIA DeepStream</div>
          <h1 className="text-xl font-bold text-[#e6edf3]">DeepStream Studio</h1>
          <p className="text-xs text-[#93a1b3]">Sign in to manage pipelines, cameras, models, and analytics modules.</p>
        </div>
        <form onSubmit={submit} className="space-y-3">
          <div>
            <label htmlFor="login-user" className="mb-1 block text-xs text-[#cbd5e1]">Username</label>
            <input
              id="login-user"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-2 text-sm text-[#e6edf3]"
            />
          </div>
          <div>
            <label htmlFor="login-pass" className="mb-1 block text-xs text-[#cbd5e1]">Password</label>
            <input
              id="login-pass"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-2 text-sm text-[#e6edf3]"
            />
          </div>
          {error && <p role="alert" className="text-xs text-[#fca5a5]">{error}</p>}
          <Button type="submit" className="w-full" disabled={loading}>
            {loading ? "Authenticating…" : "Sign In"}
          </Button>
        </form>
      </Card>
    </main>
  );
};

const AppShell: React.FC = () => {
  const { user, logout } = useAuthStore();
  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: () => apiRequest<{ runtime_mode: string; version: string }>("/health"),
    refetchInterval: 10000,
  });

  if (!user) return <LoginScreen />;

  return (
    <div className="flex min-h-screen bg-[#0b0f14] text-[#e6edf3]">
      <a href="#main-content" className="visually-hidden rounded bg-[#76b900] px-3 py-1.5 text-xs font-bold text-[#0b0f14]">
        Skip to main content
      </a>

      <aside className="flex w-60 shrink-0 flex-col border-r border-[#243040] bg-[#131a22]">
        <div className="border-b border-[#243040] px-4 py-4">
          <div className="text-[11px] font-bold uppercase tracking-widest text-[#76b900]">DeepStream Studio</div>
          <div className="mt-1 flex items-center gap-2">
            <Badge tone={health?.runtime_mode === "deepstream" ? "green" : "amber"}>
              {health?.runtime_mode === "deepstream" ? "GPU DeepStream" : "Simulation Mode"}
            </Badge>
          </div>
        </div>

        <nav aria-label="Primary" className="flex-1 space-y-1 p-2.5">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition-colors ${
                  isActive
                    ? "bg-[#76b900]/15 text-[#9ee81f] border border-[#76b900]/30"
                    : "text-[#cbd5e1] hover:bg-[#19222d]"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-[#243040] p-3 flex items-center justify-between text-xs">
          <div>
            <div className="font-semibold text-[#e6edf3]">{user.username}</div>
            <div className="text-[11px] text-[#93a1b3]">{user.role}</div>
          </div>
          <Button variant="ghost" size="sm" onClick={logout} aria-label="Sign out">
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </aside>

      <main id="main-content" tabIndex={-1} className="flex-1 overflow-y-auto p-6">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/cameras" element={<CamerasPage />} />
          <Route path="/models" element={<AIModelsPage />} />
          <Route path="/logic" element={<LogicLibraryPage />} />
          <Route path="/pipeline-builder" element={<PipelineBuilderPage />} />
          <Route path="/live" element={<LiveMonitoringPage />} />
          <Route path="/events" element={<EventsPage />} />
          <Route path="/deployments" element={<DeploymentsPage />} />
          <Route path="/logs" element={<LogsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/guide" element={<UserGuidePage />} />
        </Routes>
      </main>
    </div>
  );
};

export const App: React.FC = () => (
  <QueryClientProvider client={queryClient}>
    <BrowserRouter>
      <AppShell />
    </BrowserRouter>
  </QueryClientProvider>
);

export default App;
