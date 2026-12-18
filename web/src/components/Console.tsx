import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowUpRight,
  BookOpen,
  Bot,
  Boxes,
  ChevronRight,
  CircleStop,
  Download,
  ExternalLink,
  FileText,
  FlaskConical,
  Globe2,
  LoaderCircle,
  Play,
  Plus,
  Radar,
  Send,
  ShieldAlert,
  Sparkles,
  Terminal,
  Trash2,
  User,
} from "lucide-react";
import { api, download, formatBytes, formatTime, shortId } from "../api";
import type {
  Asset,
  CaseItem,
  ConsoleMessage,
  Evidence,
  Finding,
  Run,
  StatusInfo,
  Surface,
} from "../types";
import { Badge, Dot, Empty, Field, Spinner } from "./ui";

interface Props {
  caseItem: CaseItem;
  revision: number;
  status: StatusInfo | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onSurface: (surface: Surface) => void;
  onCaseChanged: () => void;
}

type PanelTab = "assets" | "findings" | "evidence" | "runs";

const PROMPTS = [
  "Resume el alcance y propone el primer paso pasivo.",
  "¿Qué activos faltan por confirmar y cómo los verificarías sin tocar el objetivo?",
  "Revisa la evidencia disponible y señala qué afirmaciones aún no están ancladas.",
];

export function Console({ caseItem, revision, status, onToast, onSurface, onCaseChanged }: Props) {
  const [session, setSession] = useState<"case" | "master">("case");
  const [messages, setMessages] = useState<ConsoleMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [tab, setTab] = useState<PanelTab>("assets");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [evidence, setEvidence] = useState<Evidence[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const caseId = caseItem.id;

  const loadConsole = useCallback(async () => {
    setLoading(true);
    try {
      const result = await api<{ messages: ConsoleMessage[]; busy: boolean }>(
        `/api/cases/${caseId}/console?session=${session}`,
      );
      setMessages(result.messages || []);
      setBusy(Boolean(result.busy));
      setError("");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "No se pudo abrir la consola.");
    } finally {
      setLoading(false);
    }
  }, [caseId, session]);

  const loadSide = useCallback(async () => {
    const [a, f, e, r] = await Promise.allSettled([
      api<{ assets: Asset[] }>(`/api/cases/${caseId}/assets`),
      api<{ findings: Finding[] }>(`/api/cases/${caseId}/findings`),
      api<{ evidence: Evidence[] }>(`/api/cases/${caseId}/evidence`),
      api<{ runs: Run[] }>(`/api/cases/${caseId}/runs`),
    ]);
    if (a.status === "fulfilled") setAssets(a.value.assets || []);
    if (f.status === "fulfilled") setFindings(f.value.findings || []);
    if (e.status === "fulfilled") setEvidence(e.value.evidence || []);
    if (r.status === "fulfilled") setRuns(r.value.runs || []);
  }, [caseId]);

  useEffect(() => {
    void loadConsole();
  }, [loadConsole, revision]);

  useEffect(() => {
    void loadSide();
  }, [loadSide, revision]);

  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages]);

  async function send(value?: string) {
    const body = (value ?? text).trim();
    if (!body || sending) return;
    setSending(true);
    try {
      await api(`/api/cases/${caseId}/console?session=${session}`, {
        method: "POST",
        body: JSON.stringify({ text: body }),
      });
      setText("");
      onToast("Mensaje enviado a opencode.", "ok");
      setTimeout(() => void loadConsole(), 500);
      setTimeout(() => void loadConsole(), 2200);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "opencode rechazó el mensaje.", "danger");
    } finally {
      setSending(false);
    }
  }

  async function interrupt() {
    try {
      await api(`/api/cases/${caseId}/console/interrupt?session=${session}`, { method: "POST" });
      onToast("Interrupción enviada.", "warn");
      setTimeout(() => void loadConsole(), 600);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo interrumpir.", "danger");
    }
  }

  async function addAsset(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await api(`/api/cases/${caseId}/assets`, {
        method: "POST",
        body: JSON.stringify({
          kind: String(form.get("kind") || "host"),
          value: String(form.get("value") || "").trim(),
          label: String(form.get("label") || "").trim() || null,
        }),
      });
      event.currentTarget.reset();
      onToast("Activo añadido.", "ok");
      await loadSide();
      onCaseChanged();
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo añadir el activo.", "danger");
    }
  }

  async function addFinding(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await api(`/api/cases/${caseId}/findings`, {
        method: "POST",
        body: JSON.stringify({
          title: String(form.get("title") || "").trim(),
          severity: String(form.get("severity") || "info"),
          confidence: "medium",
          body: String(form.get("body") || "").trim() || null,
          asset_ids: [],
        }),
      });
      event.currentTarget.reset();
      onToast("Hallazgo registrado.", "ok");
      await loadSide();
      onCaseChanged();
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo registrar el hallazgo.", "danger");
    }
  }

  async function sendToBoard(item: Asset | Finding, kind: "asset" | "finding") {
    const card =
      kind === "asset"
        ? {
            title: `${(item as Asset).kind}: ${(item as Asset).value}`,
            body: `Activo del caso **${caseItem.name}**${(item as Asset).label ? ` · ${(item as Asset).label}` : ""}`,
            kind: "asset",
            asset_id: item.id,
            source: "consola",
            x: 90,
            y: 90,
          }
        : {
            title: (item as Finding).title,
            body: (item as Finding).body || `Hallazgo ${(item as Finding).severity || "info"} sin cuerpo.`,
            kind: "finding",
            finding_id: item.id,
            severity: (item as Finding).severity || "info",
            source: "consola",
            x: 120,
            y: 120,
          };
    try {
      await api(`/api/cases/${caseId}/board/cards`, { method: "POST", body: JSON.stringify(card) });
      onToast("Añadido al Blackboard. Ábrelo para colocarlo.", "ok");
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo añadir al Blackboard.", "danger");
    }
  }

  const opencodeOk = status?.opencode?.ok;
  const counts = caseItem.counts;

  return (
    <div className="console-layout">
      <section className="console-main">
        <div className="console-head">
          <div>
            <div className="eyebrow">Consola</div>
            <h1>{caseItem.name}</h1>
          </div>
          <div className="console-head-actions">
            <div className="segmented" role="group" aria-label="Sesión">
              <button className={session === "case" ? "active" : ""} onClick={() => setSession("case")}>
                Caso
              </button>
              <button className={session === "master" ? "active" : ""} onClick={() => setSession("master")}>
                Maestra
              </button>
            </div>
            <button
              className="ghost-button"
              onClick={() => void download(`/api/cases/${caseId}/report.md`, `${caseItem.slug}-report.md`)}
            >
              <FileText size={14} /> Informe
            </button>
            {busy && (
              <button className="danger-button" onClick={interrupt}>
                <CircleStop size={14} /> Interrumpir
              </button>
            )}
          </div>
        </div>

        {!opencodeOk && (
          <div className="notice notice-warn">
            opencode no responde. La consola y el resto de superficies siguen disponibles; revisa el servicio
            local en <code>127.0.0.1:49374</code>.
          </div>
        )}
        {error && <div className="notice notice-danger">{error}</div>}

        <div className="transcript" ref={scrollRef}>
          {loading && messages.length === 0 && (
            <div className="transcript-loading">
              <Spinner label="Abriendo sesión" />
            </div>
          )}
          {!loading && messages.length === 0 && !error && (
            <div className="console-empty">
              <div className="console-empty-mark">
                <Sparkles size={22} />
              </div>
              <h2>La sesión está abierta, no vacía de intención.</h2>
              <p>
                Kenosys no tiene un segundo cerebro: escribe aquí y el mismo mensaje aparece en la sesión{" "}
                <code>{session === "case" ? `caso-${caseItem.slug}` : "Kenosys"}</code> del TUI.
              </p>
              <div className="prompt-grid">
                {PROMPTS.map((prompt) => (
                  <button key={prompt} className="prompt-chip" onClick={() => void send(prompt)}>
                    <Radar size={15} />
                    <span>{prompt}</span>
                    <ChevronRight size={14} />
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((message, index) => (
            <Message key={message.id || `${index}-${message.at}`} message={message} />
          ))}
          {busy && (
            <div className="thinking">
              <LoaderCircle size={15} className="spin" />
              <span>opencode está trabajando. Puedes seguir viendo el caso.</span>
            </div>
          )}
        </div>

        <div className="composer">
          <div className="composer-meta">
            <span className="composer-target">
              <Terminal size={13} /> {session === "case" ? `caso-${caseItem.slug}` : "sesión maestra"}
            </span>
            <span className={opencodeOk ? "text-ok" : "text-warn"}>
              <Dot tone={opencodeOk ? "ok" : "warn"} /> opencode {opencodeOk ? "conectado" : "sin conexión"}
            </span>
          </div>
          <textarea
            ref={composerRef}
            rows={2}
            value={text}
            placeholder="Habla con el caso. Enter envía; Shift+Enter abre línea."
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send();
              }
            }}
          />
          <div className="composer-actions">
            <span className="composer-hint">El agente trabaja bajo el permiso de opencode y el alcance del caso.</span>
            <button className="primary-button" disabled={sending || !text.trim()} onClick={() => void send()}>
              {sending ? <Spinner label="Enviando" /> : <><Send size={14} /> Enviar</>}
            </button>
          </div>
        </div>
      </section>

      <aside className="console-side">
        <div className="side-tabs">
          {(
            [
              ["assets", "Activos", counts?.assets ?? assets.length, Boxes],
              ["findings", "Hallazgos", counts?.findings ?? findings.length, ShieldAlert],
              ["evidence", "Evidencia", counts?.evidence ?? evidence.length, FileText],
              ["runs", "Runs", runs.length, Play],
            ] as const
          ).map(([id, label, count, Icon]) => (
            <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
              <Icon size={14} />
              <span>{label}</span>
              <em>{count}</em>
            </button>
          ))}
        </div>

        <div className="side-body">
          {tab === "assets" && (
            <div className="stack">
              <div className="side-title">
                <h3>Grafo de activos</h3>
                <Badge tone="muted">{assets.length}</Badge>
              </div>
              {assets.length === 0 ? (
                <Empty icon={<Boxes size={18} />} title="Sin activos todavía">
                  Añade un host, dominio o IP. El hallazgo sin activo sigue siendo una opinión.
                </Empty>
              ) : (
                <ul className="item-list">
                  {assets.map((asset) => (
                    <li
                      key={asset.id}
                      draggable
                      onDragStart={(event) => {
                        event.dataTransfer.setData(
                          "application/x-kenosys",
                          JSON.stringify({
                            title: `${asset.kind}: ${asset.value}`,
                            body: asset.label || "Activo del caso",
                            kind: "asset",
                            asset_id: asset.id,
                          }),
                        );
                      }}
                    >
                      <div className="item-main">
                        <div className="item-line">
                          <Badge tone="accent">{asset.kind}</Badge>
                          <strong>{asset.value}</strong>
                        </div>
                        <span className="item-sub">
                          {asset.label || "sin etiqueta"}
                          {asset.lat != null && asset.lon != null
                            ? ` · ${asset.lat.toFixed(3)}, ${asset.lon.toFixed(3)}`
                            : " · sin coordenadas"}
                        </span>
                      </div>
                      <div className="item-actions">
                        <button className="icon-button" title="Enviar al Blackboard" onClick={() => void sendToBoard(asset, "asset")}>
                          <BookOpen size={14} />
                        </button>
                        {asset.lat != null && asset.lon != null && (
                          <button className="icon-button" title="Ver en el globo" onClick={() => onSurface("globo")}>
                            <Globe2 size={14} />
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <details className="inline-form">
                <summary><Plus size={14} /> Añadir activo</summary>
                <form onSubmit={addAsset} className="stack-sm">
                  <Field label="Tipo">
                    <select name="kind" defaultValue="host">
                      {["host", "domain", "ip", "service", "url", "person", "org", "device", "camera", "other"].map(
                        (kind) => (
                          <option key={kind}>{kind}</option>
                        ),
                      )}
                    </select>
                  </Field>
                  <Field label="Valor">
                    <input name="value" required placeholder="example.org" />
                  </Field>
                  <Field label="Etiqueta">
                    <input name="label" placeholder="Producción / DMZ" />
                  </Field>
                  <button className="primary-button" type="submit"><Plus size={14} /> Añadir</button>
                </form>
              </details>
            </div>
          )}

          {tab === "findings" && (
            <div className="stack">
              <div className="side-title">
                <h3>Hallazgos</h3>
                <Badge tone="muted">{findings.length}</Badge>
              </div>
              {findings.length === 0 ? (
                <Empty icon={<ShieldAlert size={18} />} title="Sin hallazgos">
                  Un hallazgo se ancla a un activo y a evidencia. Sin eso, es una hipótesis.
                </Empty>
              ) : (
                <ul className="item-list">
                  {findings.map((finding) => (
                    <li
                      key={finding.id}
                      draggable
                      onDragStart={(event) => {
                        event.dataTransfer.setData(
                          "application/x-kenosys",
                          JSON.stringify({
                            title: finding.title,
                            body: finding.body || `Hallazgo ${finding.severity || "info"}`,
                            kind: "finding",
                            finding_id: finding.id,
                            severity: finding.severity || "info",
                          }),
                        );
                      }}
                    >
                      <div className="item-main">
                        <div className="item-line">
                          <Badge tone={severityTone(finding.severity)}>{finding.severity || "info"}</Badge>
                          <strong>{finding.title}</strong>
                        </div>
                        <span className="item-sub">
                          {finding.klass || "sin clase"} · confianza {finding.confidence || "—"} · {formatTime(finding.created_at)}
                        </span>
                      </div>
                      <div className="item-actions">
                        <button className="icon-button" title="Enviar al Blackboard" onClick={() => void sendToBoard(finding, "finding")}>
                          <BookOpen size={14} />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <details className="inline-form">
                <summary><Plus size={14} /> Registrar hallazgo</summary>
                <form onSubmit={addFinding} className="stack-sm">
                  <Field label="Título">
                    <input name="title" required placeholder="Cabecera HSTS ausente" />
                  </Field>
                  <Field label="Severidad">
                    <select name="severity" defaultValue="info">
                      {["critical", "high", "medium", "low", "info"].map((item) => (
                        <option key={item}>{item}</option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Cuerpo">
                    <textarea name="body" rows={3} placeholder="Qué se observó, dónde y con qué evidencia." />
                  </Field>
                  <button className="primary-button" type="submit"><Plus size={14} /> Registrar</button>
                </form>
              </details>
            </div>
          )}

          {tab === "evidence" && (
            <div className="stack">
              <div className="side-title">
                <h3>Evidencia</h3>
                <Badge tone="muted">{evidence.length}</Badge>
              </div>
              {evidence.length === 0 ? (
                <Empty icon={<FileText size={18} />} title="Sin evidencia">
                  Cada flujo o comando que conviertas en evidencia conserva su hash SHA-256.
                </Empty>
              ) : (
                <ul className="item-list">
                  {evidence.map((item) => (
                    <li key={item.id}>
                      <div className="item-main">
                        <div className="item-line">
                          <Badge tone="muted">{item.kind}</Badge>
                          <strong>{item.source || shortId(item.id)}</strong>
                        </div>
                        <span className="item-sub mono">
                          {item.sha256 ? `${item.sha256.slice(0, 20)}…` : "sin hash"} · {formatTime(item.captured_at)}
                        </span>
                      </div>
                      <div className="item-actions">
                        <button
                          className="icon-button"
                          title="Descargar"
                          onClick={() =>
                            void download(`/api/evidence/${item.id}/download`, `evidencia-${shortId(item.id)}.txt`).catch(
                              (exc) => onToast(exc.message, "danger"),
                            )
                          }
                        >
                          <Download size={14} />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <button
                className="ghost-button"
                onClick={() => void download(`/api/cases/${caseId}/board.md`, `${caseItem.slug}-blackboard.md`)}
              >
                <Download size={14} /> Exportar Blackboard (Markdown)
              </button>
            </div>
          )}

          {tab === "runs" && (
            <div className="stack">
              <div className="side-title">
                <h3>Ejecuciones</h3>
                <Badge tone="muted">{runs.length}</Badge>
              </div>
              <RunPanel caseItem={caseItem} runs={runs} status={status} onToast={onToast} onRefresh={() => void loadSide()} />
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}

function Message({ message }: { message: ConsoleMessage }) {
  if (message.role === "user") {
    return (
      <article className="message message-user">
        <div className="message-avatar"><User size={15} /></div>
        <div className="message-card">
          <header>
            <strong>Operador</strong>
            <span>{formatTime(message.at)}</span>
          </header>
          <div className="prose">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.text || ""}</ReactMarkdown>
          </div>
        </div>
      </article>
    );
  }
  if (message.role === "assistant") {
    return (
      <article className="message message-assistant">
        <div className="message-avatar"><Bot size={15} /></div>
        <div className="message-card">
          <header>
            <strong>Agente</strong>
            <span>{formatTime(message.at)}</span>
            {message.model ? <Badge tone="muted">{modelName(message.model)}</Badge> : null}
          </header>
          {message.reasoning && (
            <details className="tool-detail">
              <summary>Razonamiento</summary>
              <pre>{message.reasoning}</pre>
            </details>
          )}
          {message.text && (
            <div className="prose">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.text}</ReactMarkdown>
            </div>
          )}
          {message.tools && message.tools.length > 0 && (
            <div className="tool-stack">
              {message.tools.map((tool, index) => (
                <details key={tool.id || index} className="tool-line">
                  <summary>
                    <span className={`tool-status tool-${tool.status || "unknown"}`} />
                    <strong>{tool.name || "herramienta"}</strong>
                    <span>{tool.status || "unknown"}</span>
                  </summary>
                  <pre>{safeJson(tool.input)}</pre>
                  {tool.output != null && <pre className="tool-output">{safeJson(tool.output)}</pre>}
                </details>
              ))}
            </div>
          )}
        </div>
      </article>
    );
  }
  return (
    <article className="message message-system">
      <div className="message-avatar"><Terminal size={14} /></div>
      <div className="message-card">
        <header>
          <strong>{message.kind || "sistema"}</strong>
          <span>{formatTime(message.at)}</span>
        </header>
        <pre>{message.text || ""}</pre>
      </div>
    </article>
  );
}

function RunPanel({
  caseItem,
  runs,
  status,
  onToast,
  onRefresh,
}: {
  caseItem: CaseItem;
  runs: Run[];
  status: StatusInfo | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onRefresh: () => void;
}) {
  const [tool, setTool] = useState("dig");
  const [args, setArgs] = useState("");
  const [intent, setIntent] = useState("");
  const [acknowledge, setAcknowledge] = useState(false);
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const netns = status?.netns;

  const argv = useMemo(() => args.split(/\s+/).filter(Boolean), [args]);

  async function doPreview() {
    setBusy(true);
    try {
      const result = await api<{ decision: Record<string, unknown> }>(`/api/cases/${caseItem.id}/run/preview`, {
        method: "POST",
        body: JSON.stringify({
          tool,
          args: argv,
          intent,
          acknowledge_direct: acknowledge,
        }),
      });
      setPreview(result.decision);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo previsualizar.", "danger");
    } finally {
      setBusy(false);
    }
  }

  async function execute() {
    setBusy(true);
    try {
      await api(`/api/cases/${caseItem.id}/run`, {
        method: "POST",
        body: JSON.stringify({
          tool,
          args: argv,
          intent,
          acknowledge_direct: acknowledge,
        }),
      });
      onToast("Ejecución encolada; el servidor decide y audita.", "ok");
      setTimeout(onRefresh, 800);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo ejecutar.", "danger");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      {!netns?.ready && (
        <div className="notice notice-warn compact">
          El namespace <code>kns</code> no está listo. Con Tor estricto, el Runner denegará herramientas de red;
          el modo lab con confirmación directa sigue disponible.
        </div>
      )}
      <details className="inline-form" open>
        <summary><FlaskConical size={14} /> Nueva ejecución</summary>
        <div className="stack-sm">
          <div className="grid-2">
            <Field label="Herramienta">
              <select value={tool} onChange={(event) => setTool(event.target.value)}>
                {["dig", "whois", "curl", "nmap", "httpx", "openssl"].map((item) => (
                  <option key={item}>{item}</option>
                ))}
              </select>
            </Field>
            <Field label="Argumentos" hint="Separados por espacios.">
              <input value={args} onChange={(event) => setArgs(event.target.value)} placeholder="example.org" />
            </Field>
          </div>
          <Field label="Justificación" hint="Obligatoria para clase medium.">
            <input value={intent} onChange={(event) => setIntent(event.target.value)} placeholder="Enumeración pasiva de DNS" />
          </Field>
          <label className="checkline">
            <input type="checkbox" checked={acknowledge} onChange={(event) => setAcknowledge(event.target.checked)} />
            Confirmo ruta directa / modo lab y asumo la auditoría
          </label>
          <div className="row-actions">
            <button className="ghost-button" onClick={() => void doPreview()} disabled={busy}>
              {busy ? <Spinner /> : <><Radar size={14} /> Previsualizar</>}
            </button>
            <button className="primary-button" onClick={() => void execute()} disabled={busy}>
              <Play size={14} /> Ejecutar
            </button>
          </div>
          {preview && (
            <div className="decision">
              <div className="decision-head">
                <Badge tone={preview.allowed ? "ok" : "danger"}>
                  {String(preview.decision || "deny")}
                </Badge>
                <Badge tone="muted">{String(preview.noise || "unknown")}</Badge>
                <Badge tone="muted">ruta {String(preview.route || "blocked")}</Badge>
              </div>
              <p>{String(preview.reason || "")}</p>
              {Array.isArray(preview.warnings) &&
                (preview.warnings as string[]).map((warning) => (
                  <p key={warning} className="text-warn">· {warning}</p>
                ))}
              {Array.isArray(preview.prepared_argv) && (preview.prepared_argv as string[]).length > 0 && (
                <pre>{`${tool} ${(preview.prepared_argv as string[]).join(" ")}`}</pre>
              )}
            </div>
          )}
        </div>
      </details>

      <ul className="run-list">
        {runs.map((run) => (
          <li key={run.id}>
            <details>
              <summary>
                <Badge tone={run.status === "done" ? "ok" : run.status === "blocked" ? "danger" : "muted"}>
                  {run.status}
                </Badge>
                <strong>{run.tool}</strong>
                <span className="mono">{run.argv.join(" ")}</span>
                <em>{formatTime(run.started_at)}</em>
              </summary>
              <div className="run-detail">
                <div className="run-meta">
                  <span>decisión <b>{run.decision}</b></span>
                  <span>ruido <b>{run.noise}</b></span>
                  <span>salida <b>{run.exit_code ?? "—"}</b></span>
                </div>
                {run.reason && <p>{run.reason}</p>}
                {run.error && <p className="text-danger">{run.error}</p>}
                {run.output && <pre className="run-output">{clip(run.output, 12000)}</pre>}
              </div>
            </details>
          </li>
        ))}
      </ul>
      {runs.length === 0 && <p className="muted">Sin ejecuciones registradas.</p>}
      <button className="ghost-button" onClick={onRefresh}><ArrowUpRight size={14} /> Actualizar</button>
    </div>
  );
}

function severityTone(value?: string | null): "danger" | "warn" | "accent" | "muted" {
  if (value === "critical" || value === "high") return "danger";
  if (value === "medium") return "warn";
  if (value === "low") return "accent";
  return "muted";
}

function modelName(model: unknown): string {
  if (typeof model === "string") return model;
  if (model && typeof model === "object") {
    const data = model as Record<string, unknown>;
    return [data.providerID, data.id].filter(Boolean).join("/");
  }
  return "modelo";
}

function safeJson(value: unknown): string {
  try {
    const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    return clip(text, 8000);
  } catch {
    return String(value);
  }
}

function clip(value: string, max: number): string {
  return value.length > max ? `${value.slice(0, max)}\n… truncado …` : value;
}
