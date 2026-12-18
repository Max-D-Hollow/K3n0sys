import { useCallback, useEffect, useMemo, useState, lazy, Suspense } from "react";
import {
  Activity,
  BookOpen,
  ChevronDown,
  ExternalLink,
  Globe2,
  KeyRound,
  Layers3,
  Menu,
  Plus,
  Radar,
  RefreshCw,
  Settings2,
  Shield,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { ApiError, api, getToken, setToken, shortId } from "./api";
import type { CaseItem, StatusInfo, Surface } from "./types";
import { CaseDialog } from "./components/CaseDialog";
import { Console } from "./components/Console";
import { Blackboard } from "./components/Blackboard";
import { Interceptor } from "./components/Interceptor";
import { Badge, Dot, Modal, Spinner } from "./components/ui";

const Globe = lazy(() => import("./components/Globe").then((module) => ({ default: module.Globe })));

const SURFACES: Array<{ id: Surface; label: string; hint: string; icon: typeof Terminal }> = [
  { id: "consola", label: "Consola", hint: "Agente y evidencia", icon: Terminal },
  { id: "globo", label: "Globo", hint: "Geografía del caso", icon: Globe2 },
  { id: "blackboard", label: "Blackboard", hint: "Pensar y conectar", icon: BookOpen },
  { id: "interceptor", label: "Interceptor", hint: "Tráfico y campañas", icon: Radar },
];

interface Toast {
  id: number;
  message: string;
  tone: "ok" | "warn" | "danger";
}

export default function App() {
  const [token, setTokenState] = useState(getToken());
  const [tokenInput, setTokenInput] = useState("");
  const [authError, setAuthError] = useState("");
  const [cases, setCases] = useState<CaseItem[]>([]);
  const [currentId, setCurrentId] = useState<string>(() => localStorage.getItem("kenosys.case") || "");
  const [surface, setSurface] = useState<Surface>(
    () => (localStorage.getItem("kenosys.surface") as Surface) || "consola",
  );
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<StatusInfo | null>(null);
  const [revision, setRevision] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [navOpen, setNavOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [error, setError] = useState("");

  const toast = useCallback((message: string, tone: "ok" | "warn" | "danger" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((current) => [...current.slice(-3), { id, message, tone }]);
    window.setTimeout(() => setToasts((current) => current.filter((item) => item.id !== id)), 4200);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const result = await api<{ cases: CaseItem[] }>("/api/cases");
      setCases(result.cases || []);
      setError("");
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        setAuthError("Token inválido o caducado.");
        setTokenState("");
        return;
      }
      setError(exc instanceof Error ? exc.message : "No se pudo cargar la lista de casos.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      const result = await api<StatusInfo>("/api/version");
      setStatus(result);
    } catch {
      /* status is best-effort */
    }
  }, []);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    void refresh();
    void loadStatus();
  }, [token, refresh, loadStatus]);

  useEffect(() => {
    if (!token) return;
    const timer = window.setInterval(() => void loadStatus(), 30000);
    return () => window.clearInterval(timer);
  }, [token, loadStatus]);

  useEffect(() => {
    if (!token) return;
    let source: EventSource | null = null;
    let retry: number | null = null;
    const connect = () => {
      source = new EventSource(`/api/events?token=${encodeURIComponent(token)}`);
      const bump = () => setRevision((value) => value + 1);
      source.onmessage = bump;
      for (const name of [
        "flow.captured",
        "board.updated",
        "run.updated",
        "console.prompt",
        "console.interrupt",
        "intruder.queued",
        "proxy.started",
        "proxy.stopped",
      ]) {
        source.addEventListener(name, bump);
      }
      source.onerror = () => {
        source?.close();
        retry = window.setTimeout(connect, 4000);
      };
    };
    connect();
    return () => {
      source?.close();
      if (retry) window.clearTimeout(retry);
    };
  }, [token]);

  useEffect(() => {
    if (currentId) localStorage.setItem("kenosys.case", currentId);
  }, [currentId]);

  useEffect(() => {
    localStorage.setItem("kenosys.surface", surface);
  }, [surface]);

  const current = useMemo(
    () => cases.find((item) => item.id === currentId) || null,
    [cases, currentId],
  );

  useEffect(() => {
    if (!current && cases.length > 0) setCurrentId(cases[0].id);
  }, [current, cases]);

  function authenticate(event: React.FormEvent) {
    event.preventDefault();
    const value = tokenInput.trim();
    if (!value) return;
    setToken(value);
    setTokenState(value);
    setAuthError("");
    setLoading(true);
  }

  if (!token) {
    return (
      <div className="gate">
        <div className="gate-card">
          <div className="gate-brand">
            <Shield size={22} />
            <span>Kenosys</span>
          </div>
          <h1>Banco de trabajo local</h1>
          <p>
            Kenosys escucha en la red privada de tu tailnet y exige el token de esta sesión. Pega el enlace
            completo con <code>?token=…</code> o el token suelto.
          </p>
          <form className="stack" onSubmit={authenticate}>
            <label className="field">
              <span className="field-label">Token de sesión</span>
              <input
                autoFocus
                type="password"
                value={tokenInput}
                onChange={(event) => setTokenInput(event.target.value)}
                placeholder="kns_… o http://…/?token=…"
              />
            </label>
            {authError && <div className="notice notice-danger">{authError}</div>}
            <button className="primary-button" type="submit" disabled={!tokenInput.trim()}>
              <KeyRound size={15} /> Entrar
            </button>
          </form>
          <p className="gate-note">
            El token se guarda solo en esta pestaña (<code>sessionStorage</code>) y se elimina de la barra de
            direcciones al entrar.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className={`case-rail${navOpen ? " open" : ""}`}>
        <div className="rail-brand">
          <div className="brand-mark"><Shield size={18} /></div>
          <div>
            <strong>Kenosys</strong>
            <span>v{status?.version || "0.1.0"}</span>
          </div>
          <button className="icon-button rail-close" onClick={() => setNavOpen(false)} aria-label="Cerrar menú">
            <X size={16} />
          </button>
        </div>

        <button className="new-case" onClick={() => setCreating(true)}>
          <Plus size={15} /> Nuevo caso
        </button>

        <div className="rail-section">
          <span className="rail-label">Casos <em>{cases.length}</em></span>
          <div className="case-list">
            {cases.length === 0 && !loading && (
              <p className="rail-empty">Sin casos. Crea uno para empezar.</p>
            )}
            {cases.map((item) => (
              <button
                key={item.id}
                className={`case-item${item.id === currentId ? " active" : ""}`}
                onClick={() => {
                  setCurrentId(item.id);
                  setNavOpen(false);
                }}
              >
                <span className="case-item-name">{item.name}</span>
                <span className="case-item-meta">
                  <Badge tone={item.mode === "lab" ? "warn" : "accent"}>{item.mode}</Badge>
                  <em>{shortId(item.id)}</em>
                </span>
              </button>
            ))}
            {loading && <Spinner label="Cargando casos" />}
          </div>
        </div>

        <div className="rail-footer">
          <button className="rail-action" onClick={() => setSettingsOpen(true)}>
            <Settings2 size={15} /> Ajustes y estado
          </button>
          <button className="rail-action" onClick={() => { void refresh(); void loadStatus(); }}>
            <RefreshCw size={15} /> Refrescar
          </button>
          <div className="rail-status">
            <span><Dot tone={status?.database?.ok ? "ok" : "danger"} /> PostgreSQL {status?.database?.server || "—"}</span>
            <span><Dot tone={status?.tor?.socks ? "ok" : "warn"} /> Tor {status?.tor?.bootstrapped ? "listo" : "parcial"}</span>
            <span><Dot tone={status?.opencode?.ok ? "ok" : "warn"} /> opencode {status?.opencode?.ok ? "ok" : "no"}</span>
          </div>
        </div>
      </aside>

      <main className="app-main">
        <header className="topbar">
          <div className="topbar-left">
            <button className="icon-button mobile-only" onClick={() => setNavOpen(true)} aria-label="Abrir menú">
              <Menu size={18} />
            </button>
            {current ? (
              <button className="case-switcher" onClick={() => setNavOpen(true)}>
                <span className="case-switcher-dot" />
                <span>{current.name}</span>
                <ChevronDown size={14} />
              </button>
            ) : (
              <span className="case-switcher muted">Sin caso activo</span>
            )}
            {current && (
              <div className="scope-pills">
                {current.scope?.domains?.slice(0, 2).map((domain) => (
                  <Badge key={domain} tone="muted">{domain}</Badge>
                ))}
                {current.scope?.ips?.slice(0, 2).map((ip) => (
                  <Badge key={ip} tone="muted">{ip}</Badge>
                ))}
              </div>
            )}
          </div>
          <nav className="surface-nav" aria-label="Superficies">
            {SURFACES.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                className={surface === id ? "active" : ""}
                onClick={() => setSurface(id)}
                title={label}
              >
                <Icon size={15} />
                <span>{label}</span>
              </button>
            ))}
          </nav>
          <div className="topbar-right">
            {status?.desktop?.url && (
              <a
                className={`ghost-button${status.desktop.open ? "" : " desktop-closed"}`}
                href={status.desktop.url}
                target="_blank"
                rel="noreferrer"
                title={
                  status.desktop.open
                    ? "Abrir el escritorio noVNC existente"
                    : "El servicio noVNC no está activo; el enlace abrirá cuando lo esté"
                }
              >
                <Layers3 size={14} /> {status.desktop.open ? "Escritorio" : "Escritorio · off"}
                <ExternalLink size={12} />
              </a>
            )}
            {status && (
              <div className="topbar-health">
                <span className={status.tor?.socks ? "text-ok" : "text-warn"}>
                  <Activity size={13} /> Tor
                </span>
                <span className={status.opencode?.ok ? "text-ok" : "text-warn"}>
                  <Dot tone={status.opencode?.ok ? "ok" : "warn"} /> opencode
                </span>
              </div>
            )}
          </div>
        </header>

        {error && <div className="notice notice-danger shell-notice">{error}</div>}

        <div className="surface">
          {!current && !loading && (
            <div className="blank-surface">
              <div className="blank-mark"><Shield size={26} /></div>
              <h1>Un caso antes que una herramienta</h1>
              <p>
                Todo en Kenosys pertenece a un caso: alcance, activos, evidencia, tráfico y conversación. Crea el
                primero para abrir las cuatro superficies.
              </p>
              <button className="primary-button" onClick={() => setCreating(true)}>
                <Plus size={15} /> Crear caso
              </button>
            </div>
          )}
          {current && surface === "consola" && (
            <Console
              caseItem={current}
              revision={revision}
              status={status}
              onToast={toast}
              onSurface={setSurface}
              onCaseChanged={() => void refresh()}
            />
          )}
          {current && surface === "globo" && (
            <Suspense fallback={<div className="blank-surface"><Spinner label="Cargando globo" /></div>}>
              <Globe
                caseItem={current}
                revision={revision}
                status={status}
                onToast={toast}
                onCaseChanged={() => void refresh()}
              />
            </Suspense>
          )}
          {current && surface === "blackboard" && (
            <Blackboard
              caseItem={current}
              revision={revision}
              onToast={toast}
              onCaseChanged={() => void refresh()}
            />
          )}
          {current && surface === "interceptor" && (
            <Interceptor
              caseItem={current}
              revision={revision}
              status={status}
              onToast={toast}
              onCaseChanged={() => void refresh()}
            />
          )}
        </div>

        <footer className="app-foot">
          <span>{current ? `${current.name} · ${current.status}` : "Kenosys"}</span>
          <span>
            {status?.host}:{status?.port} · bind tailnet · token por sesión
          </span>
          {current && (
            <button className="link-button danger-text" onClick={() => setDeleteOpen(true)}>
              <Trash2 size={12} /> Cerrar caso
            </button>
          )}
        </footer>
      </main>

      {creating && (
        <CaseDialog
          onClose={() => setCreating(false)}
          onCreated={(item) => {
            setCreating(false);
            setCases((current) => [item, ...current]);
            setCurrentId(item.id);
            setSurface("consola");
            toast("Caso creado. La consola ya está abierta.", "ok");
            void refresh();
          }}
        />
      )}

      {settingsOpen && (
        <SettingsPanel
          status={status}
          onClose={() => setSettingsOpen(false)}
          onRefresh={() => { void loadStatus(); void refresh(); }}
          onToast={toast}
        />
      )}

      {deleteOpen && current && (
        <DeleteCase
          caseItem={current}
          onClose={() => setDeleteOpen(false)}
          onDeleted={() => {
            setDeleteOpen(false);
            setCurrentId("");
            toast("Caso archivado/eliminado.", "warn");
            void refresh();
          }}
        />
      )}

      <div className="toast-stack" role="status" aria-live="polite">
        {toasts.map((item) => (
          <div key={item.id} className={`toast toast-${item.tone}`}>
            <span>{item.message}</span>
            <button className="icon-button" onClick={() => setToasts((current) => current.filter((t) => t.id !== item.id))}>
              <X size={13} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function SettingsPanel({
  status,
  onClose,
  onRefresh,
  onToast,
}: {
  status: StatusInfo | null;
  onClose: () => void;
  onRefresh: () => void;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
}) {
  const [toml, setToml] = useState("");
  const [saving, setSaving] = useState(false);
  const [path, setPath] = useState("");

  useEffect(() => {
    void api<{ toml: string; path: string }>("/api/settings")
      .then((result) => {
        setToml(result.toml || "");
        setPath(result.path);
      })
      .catch(() => undefined);
  }, []);

  async function save() {
    setSaving(true);
    try {
      await api<{ restart_required: boolean; detail: string }>("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ toml }),
      });
      onToast("Configuración guardada.", "ok");
      onRefresh();
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "TOML rechazado.", "danger");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Estado y ajustes" subtitle={path} onClose={onClose} wide>
      <div className="stack">
        <div className="status-grid">
          <StatusCell label="Base de datos" ok={status?.database?.ok} detail={status?.database?.server} extra={status?.database?.postgis} />
          <StatusCell label="Tor" ok={status?.tor?.socks} detail={status?.tor?.detail} extra={status?.tor?.exit_ip || ""} />
          <StatusCell label="netns kns" ok={status?.netns?.ready} detail={status?.netns?.detail} />
          <StatusCell label="opencode" ok={status?.opencode?.ok} detail={status?.opencode?.version || status?.opencode?.detail} />
          <StatusCell label="Proxy" ok={status?.proxy?.running} detail={status?.proxy?.detail} extra={`${status?.proxy?.host}:${status?.proxy?.port}`} />
          <StatusCell label="noVNC" ok={status?.desktop?.open} detail={status?.desktop?.url || "cerrado"} />
        </div>

        <label className="field">
          <span className="field-label">Configuración TOML</span>
          <textarea rows={16} value={toml} onChange={(event) => setToml(event.target.value)} spellCheck={false} className="toml-editor" />
        </label>
        <footer className="modal-actions">
          <button className="ghost-button" onClick={onRefresh}><RefreshCw size={14} /> Refrescar estado</button>
          <button className="primary-button" onClick={() => void save()} disabled={saving}>
            {saving ? <Spinner label="Guardando" /> : "Guardar configuración"}
          </button>
        </footer>
      </div>
    </Modal>
  );
}

function StatusCell({
  label,
  ok,
  detail,
  extra,
}: {
  label: string;
  ok?: boolean;
  detail?: string;
  extra?: string;
}) {
  return (
    <div className="status-cell">
      <span className="status-cell-label"><Dot tone={ok ? "ok" : "warn"} /> {label}</span>
      <strong>{detail || "—"}</strong>
      {extra && <em>{extra}</em>}
    </div>
  );
}

function DeleteCase({
  caseItem,
  onClose,
  onDeleted,
}: {
  caseItem: CaseItem;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void api<Record<string, unknown>>(`/api/cases/${caseItem.id}/delete-preview`)
      .then(setPreview)
      .catch(() => undefined);
  }, [caseItem.id]);

  async function remove() {
    setBusy(true);
    try {
      await api(`/api/cases/${caseItem.id}`, { method: "DELETE" });
      onDeleted();
    } catch {
      onClose();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Cerrar caso" subtitle={caseItem.name} onClose={onClose}>
      <div className="stack">
        <div className="notice notice-danger">
          Esta acción elimina el caso y sus datos asociados. Escribe <code>{caseItem.slug}</code> para confirmar.
        </div>
        {preview && (
          <pre className="block-pre compact">{JSON.stringify(preview, null, 2)}</pre>
        )}
        <label className="field">
          <span className="field-label">Confirmación</span>
          <input value={confirm} onChange={(event) => setConfirm(event.target.value)} placeholder={caseItem.slug} />
        </label>
        <footer className="modal-actions">
          <button className="ghost-button" onClick={onClose}>Cancelar</button>
          <button className="danger-button" disabled={confirm !== caseItem.slug || busy} onClick={() => void remove()}>
            <Trash2 size={14} /> Eliminar caso
          </button>
        </footer>
      </div>
    </Modal>
  );
}
