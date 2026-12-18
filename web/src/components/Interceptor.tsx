import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  Ban,
  Copy,
  Download,
  FlaskConical,
  Gauge,
  Globe2,
  History,
  Play,
  RefreshCw,
  Repeat2,
  Search,
  ShieldCheck,
  Siren,
  Square,
  Terminal,
  Zap,
} from "lucide-react";
import { api, download, formatBytes, formatTime } from "../api";
import type { CaseItem, Flow, IntruderRun, StatusInfo } from "../types";
import { Badge, Empty, Field, Spinner } from "./ui";

interface Props {
  caseItem: CaseItem;
  revision: number;
  status: StatusInfo | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onCaseChanged: () => void;
}

type Tab = "history" | "repeater" | "intruder" | "proxy";

function headersToText(headers?: Record<string, string> | null): string {
  return Object.entries(headers || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join("\n");
}

function textToHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split(/\r?\n/)) {
    const index = line.indexOf(":");
    if (index <= 0) continue;
    const key = line.slice(0, index).trim();
    const value = line.slice(index + 1).trim();
    if (key) out[key] = value;
  }
  return out;
}

export function Interceptor({ caseItem, revision, status, onToast, onCaseChanged }: Props) {
  const [tab, setTab] = useState<Tab>("history");
  const [flows, setFlows] = useState<Flow[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState("");
  const [method, setMethod] = useState("");
  const [selected, setSelected] = useState<Flow | null>(null);
  const [detail, setDetail] = useState<Flow | null>(null);
  const [loading, setLoading] = useState(true);

  const loadFlows = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ limit: "120" });
      if (query.trim()) params.set("q", query.trim());
      if (method) params.set("method", method);
      const result = await api<{ flows: Flow[]; total: number }>(
        `/api/cases/${caseItem.id}/flows?${params.toString()}`,
      );
      setFlows(result.flows || []);
      setTotal(result.total || 0);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo leer el historial.", "danger");
    } finally {
      setLoading(false);
    }
  }, [caseItem.id, query, method, onToast]);

  useEffect(() => {
    void loadFlows();
  }, [loadFlows, revision]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    let active = true;
    void api<{ flow: Flow }>(`/api/flows/${selected.id}`)
      .then((result) => {
        if (active) setDetail(result.flow);
      })
      .catch((exc) => onToast(exc instanceof Error ? exc.message : "No se pudo abrir el flujo.", "danger"));
    return () => {
      active = false;
    };
  }, [selected, onToast]);

  return (
    <div className="intercept-layout">
      <section className="intercept-main">
        <div className="console-head">
          <div>
            <div className="eyebrow">Interceptor</div>
            <h1>Tráfico, repetición y campañas</h1>
          </div>
          <div className="segmented">
            {(
              [
                ["history", "Historial", History],
                ["repeater", "Repeater", Repeat2],
                ["intruder", "Intruder", Zap],
                ["proxy", "Proxy", Globe2],
              ] as const
            ).map(([id, label, Icon]) => (
              <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
                <Icon size={14} /> {label}
              </button>
            ))}
          </div>
        </div>

        {tab === "history" && (
          <div className="history-pane">
            <div className="filter-row">
              <div className="search-input">
                <Search size={14} />
                <input
                  value={query}
                  placeholder="Filtrar por URL o cuerpo de respuesta"
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => event.key === "Enter" && void loadFlows()}
                />
              </div>
              <select value={method} onChange={(event) => setMethod(event.target.value)}>
                <option value="">Todos los métodos</option>
                {["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((item) => (
                  <option key={item}>{item}</option>
                ))}
              </select>
              <button className="ghost-button" onClick={() => void loadFlows()}>
                <RefreshCw size={14} /> Refrescar
              </button>
              <Badge tone="muted">{total} flujos</Badge>
            </div>

            {flows.length === 0 && !loading && (
              <Empty icon={<Activity size={20} />} title="Sin tráfico capturado">
                Usa el Repeater para emitir una petición o arranca el proxy y configura el navegador con el CA del
                caso. Cada flujo queda guardado con hash.
              </Empty>
            )}

            <div className="flow-table">
              {flows.map((flow) => (
                <button
                  key={flow.id}
                  className={`flow-row${selected?.id === flow.id ? " active" : ""}`}
                  onClick={() => setSelected(flow)}
                >
                  <span className={`method method-${flow.method.toLowerCase()}`}>{flow.method}</span>
                  <span className="flow-status">
                    {flow.status ? <StatusChip status={flow.status} /> : <em>pending</em>}
                  </span>
                  <span className="flow-url">
                    <strong>{flow.upstream_host}</strong>
                    <em>{flow.url.replace(/^https?:\/\/[^/]+/, "") || "/"}</em>
                  </span>
                  <span className="flow-size">{formatBytes(flow.size)}</span>
                  <span className="flow-time">{formatTime(flow.captured_at)}</span>
                </button>
              ))}
            </div>
            {loading && <Spinner label="Leyendo historial" />}
          </div>
        )}

        {tab === "repeater" && (
          <Repeater
            caseItem={caseItem}
            seed={detail || selected}
            onToast={onToast}
            onSent={(flow) => {
              setSelected(flow);
              setDetail(flow);
              void loadFlows();
              onCaseChanged();
            }}
          />
        )}

        {tab === "intruder" && (
          <Intruder
            caseItem={caseItem}
            status={status}
            seed={detail || selected}
            onToast={onToast}
            onCaseChanged={onCaseChanged}
          />
        )}

        {tab === "proxy" && <ProxyPanel caseItem={caseItem} status={status} onToast={onToast} />}
      </section>

      <aside className="intercept-side">
        {detail ? (
          <FlowDetail
            flow={detail}
            onToast={onToast}
            onRepeater={() => setTab("repeater")}
            onIntruder={() => setTab("intruder")}
            onEvidence={async () => {
              try {
                await api(`/api/cases/${caseItem.id}/flows/${detail.id}/evidence`, { method: "POST" });
                onToast("Flujo convertido en evidencia.", "ok");
                onCaseChanged();
              } catch (exc) {
                onToast(exc instanceof Error ? exc.message : "No se pudo convertir en evidencia.", "danger");
              }
            }}
            onBoard={async () => {
              try {
                await api(`/api/cases/${caseItem.id}/board/cards`, {
                  method: "POST",
                  body: JSON.stringify({
                    title: `${detail.method} ${detail.upstream_host}`,
                    body: `${detail.url}\n\nstatus ${detail.status ?? "—"} · ${formatBytes(detail.size)}`,
                    kind: "flow",
                    flow_id: detail.id,
                    source: "interceptor",
                    x: 120,
                    y: 120,
                  }),
                });
                onToast("Flujo añadido al Blackboard.", "ok");
              } catch (exc) {
                onToast(exc instanceof Error ? exc.message : "No se pudo añadir al Blackboard.", "danger");
              }
            }}
          />
        ) : (
          <div className="side-placeholder">
            <Terminal size={22} />
            <h3>Selecciona un flujo</h3>
            <p>Verás petición, respuesta, cabeceras y el hash de integridad. Desde aquí puede ir al Repeater o al Intruder.</p>
          </div>
        )}
      </aside>
    </div>
  );
}

function StatusChip({ status }: { status: number }) {
  const tone = status >= 500 ? "danger" : status >= 400 ? "warn" : status >= 300 ? "accent" : "ok";
  return <span className={`status-chip status-${tone}`}>{status}</span>;
}

function FlowDetail({
  flow,
  onToast,
  onRepeater,
  onIntruder,
  onEvidence,
  onBoard,
}: {
  flow: Flow;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onRepeater: () => void;
  onIntruder: () => void;
  onEvidence: () => void;
  onBoard: () => void;
}) {
  return (
    <div className="flow-detail">
      <div className="flow-detail-head">
        <div>
          <span className={`method method-${flow.method.toLowerCase()}`}>{flow.method}</span>
          <strong>{flow.upstream_host}</strong>
        </div>
        <Badge tone={flow.status && flow.status < 400 ? "ok" : "warn"}>{flow.status ?? "—"}</Badge>
      </div>
      <p className="flow-detail-url">{flow.url}</p>
      <div className="flow-meta">
        <span><Gauge size={12} /> {flow.duration_ms} ms</span>
        <span><Activity size={12} /> {formatBytes(flow.size)}</span>
        <span>{formatTime(flow.captured_at)}</span>
      </div>
      <div className="flow-actions">
        <button className="ghost-button" onClick={onRepeater}><Repeat2 size={13} /> Repeater</button>
        <button className="ghost-button" onClick={onIntruder}><Zap size={13} /> Intruder</button>
        <button className="ghost-button" onClick={onEvidence}><ShieldCheck size={13} /> Evidencia</button>
        <button className="ghost-button" onClick={onBoard}><FlaskConical size={13} /> Tablero</button>
      </div>

      <details open>
        <summary>Petición</summary>
        <pre className="block-pre">{`${flow.method} ${flow.url}\n\n${headersToText(flow.req_headers)}${flow.req_body ? `\n\n${flow.req_body}` : ""}`}</pre>
        <button
          className="ghost-button tiny"
          onClick={() => void navigator.clipboard.writeText(flow.req_body || "").then(() => onToast("Cuerpo copiado.", "ok"))}
        >
          <Copy size={12} /> Copiar cuerpo
        </button>
        {flow.req_sha256 && <p className="hash">req SHA-256 · {flow.req_sha256}</p>}
      </details>
      <details>
        <summary>Respuesta</summary>
        <pre className="block-pre">{`${flow.status ?? "—"}\n\n${headersToText(flow.res_headers)}${flow.res_body ? `\n\n${flow.res_body}` : ""}`}</pre>
        {flow.res_sha256 && <p className="hash">res SHA-256 · {flow.res_sha256}</p>}
      </details>
      <div className="tag-row">
        {flow.tags.map((tag) => (
          <Badge key={tag} tone="muted">{tag}</Badge>
        ))}
        {flow.intruder_run_id && <Badge tone="warn">intruder {flow.intruder_run_id.slice(0, 8)}</Badge>}
      </div>
    </div>
  );
}

function Repeater({
  caseItem,
  seed,
  onToast,
  onSent,
}: {
  caseItem: CaseItem;
  seed: Flow | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onSent: (flow: Flow) => void;
}) {
  const [method, setMethod] = useState("GET");
  const [url, setUrl] = useState("");
  const [headers, setHeaders] = useState("");
  const [body, setBody] = useState("");
  const [route, setRoute] = useState<"auto" | "tor" | "direct">("auto");
  const [acknowledge, setAcknowledge] = useState(false);
  const [follow, setFollow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [response, setResponse] = useState<Flow | null>(null);

  const seedId = seed?.id;
  useEffect(() => {
    if (!seed) return;
    setMethod(seed.method || "GET");
    setUrl(seed.url || "");
    setHeaders(headersToText(seed.req_headers));
    setBody(seed.req_body || "");
  }, [seedId]);

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    try {
      const result = await api<{ flow: Flow }>(`/api/cases/${caseItem.id}/repeater`, {
        method: "POST",
        body: JSON.stringify({
          method,
          url: url.trim(),
          headers: textToHeaders(headers),
          body: body || null,
          route,
          acknowledge_direct: acknowledge,
          follow_redirects: follow,
        }),
      });
      setResponse(result.flow);
      onSent(result.flow);
      onToast(`Respuesta ${result.flow.status ?? "—"} en ${result.flow.duration_ms} ms.`, "ok");
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "La petición falló.", "danger");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="repeater-pane">
      <form className="stack" onSubmit={send}>
        <div className="request-line">
          <select value={method} onChange={(event) => setMethod(event.target.value)}>
            {["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
          <input
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            placeholder="https://example.org/api/login"
            spellCheck={false}
          />
          <button className="primary-button" type="submit" disabled={busy || !url.trim()}>
            {busy ? <Spinner label="Enviando" /> : <><Play size={14} /> Enviar</>}
          </button>
        </div>

        <div className="grid-2">
          <Field label="Cabeceras" hint="Una por línea: Nombre: valor">
            <textarea rows={6} value={headers} onChange={(event) => setHeaders(event.target.value)} spellCheck={false} />
          </Field>
          <Field label="Cuerpo">
            <textarea rows={6} value={body} onChange={(event) => setBody(event.target.value)} spellCheck={false} />
          </Field>
        </div>

        <div className="route-row">
          <div className="segmented small">
            {(["auto", "tor", "direct"] as const).map((item) => (
              <button
                key={item}
                type="button"
                className={route === item ? "active" : ""}
                onClick={() => setRoute(item)}
              >
                {item}
              </button>
            ))}
          </div>
          <label className="checkline">
            <input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} />
            Seguir redirecciones
          </label>
          {(route === "direct" || caseItem.mode === "lab") && (
            <label className="checkline">
              <input type="checkbox" checked={acknowledge} onChange={(event) => setAcknowledge(event.target.checked)} />
              Confirmo ruta directa
            </label>
          )}
        </div>
      </form>

      {response ? (
        <div className="repeater-response">
          <div className="response-head">
            <StatusChip status={response.status || 0} />
            <Badge tone="muted">{response.duration_ms} ms</Badge>
            <Badge tone="muted">{formatBytes(response.size)}</Badge>
            <span className="mono">{response.res_sha256?.slice(0, 16)}…</span>
          </div>
          <details open>
            <summary>Respuesta</summary>
            <pre className="block-pre">{`${headersToText(response.res_headers)}\n\n${response.res_body || ""}`}</pre>
          </details>
          <details>
            <summary>Petición enviada</summary>
            <pre className="block-pre">{`${response.method} ${response.url}\n\n${headersToText(response.req_headers)}\n\n${response.req_body || ""}`}</pre>
          </details>
        </div>
      ) : (
        <Empty icon={<Repeat2 size={20} />} title="Repeater listo">
          {seed ? "El flujo seleccionado se ha cargado aquí. Ajusta y reenvía." : "Escribe una URL o selecciona un flujo del historial."}
        </Empty>
      )}
    </div>
  );
}

function Intruder({
  caseItem,
  status,
  seed,
  onToast,
  onCaseChanged,
}: {
  caseItem: CaseItem;
  status: StatusInfo | null;
  seed: Flow | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onCaseChanged: () => void;
}) {
  const [url, setUrl] = useState("");
  const [method, setMethod] = useState("POST");
  const [headers, setHeaders] = useState("");
  const [body, setBody] = useState("");
  const [where, setWhere] = useState<"body_json" | "body_form" | "body_raw" | "header" | "url">("body_json");
  const [name, setName] = useState("password");
  const [payloadText, setPayloadText] = useState("admin\npassword\nletmein\n123456");
  const [maxRequests, setMaxRequests] = useState(20);
  const [delay, setDelay] = useState(400);
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [planHash, setPlanHash] = useState("");
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [runs, setRuns] = useState<IntruderRun[]>([]);
  const [openRun, setOpenRun] = useState<IntruderRun | null>(null);

  const seedId = seed?.id;
  useEffect(() => {
    if (!seed) return;
    setMethod(seed.method === "GET" ? "POST" : seed.method);
    setUrl(seed.url || "");
    setHeaders(headersToText(seed.req_headers));
    setBody(seed.req_body || "");
  }, [seedId]);

  const loadRuns = useCallback(async () => {
    try {
      const result = await api<{ runs: IntruderRun[] }>(`/api/cases/${caseItem.id}/intruders`);
      setRuns(result.runs || []);
    } catch {
      /* silent */
    }
  }, [caseItem.id]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  useEffect(() => {
    if (!runs.some((run) => run.status === "running" || run.status === "queued")) return;
    const timer = window.setInterval(() => void loadRuns(), 4000);
    return () => window.clearInterval(timer);
  }, [runs, loadRuns]);

  const payloads = useMemo(
    () =>
      payloadText
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
    [payloadText],
  );

  async function preview() {
    setBusy(true);
    setPlan(null);
    try {
      const result = await api<{ plan: Record<string, unknown>; plan_sha256: string; summary: Record<string, unknown> }>(
        `/api/cases/${caseItem.id}/intruder/plan`,
        {
          method: "POST",
          body: JSON.stringify({
            flow_id: seed?.id ?? null,
            base: {
              method,
              url: url.trim(),
              headers: textToHeaders(headers),
              body: body || null,
              route: "auto",
              acknowledge_direct: false,
            },
            positions: [{ in: where, name }],
            payloads: { kind: "list", values: payloads },
            attack: "sniper",
            concurrency: 2,
            delay_ms: delay,
            jitter_ms: 150,
            max_requests: maxRequests,
          }),
        },
      );
      setPlan(result.plan);
      setPlanHash(result.plan_sha256);
      setApproved(false);
      onToast(`Plan validado: ${String(result.summary.requests)} peticiones.`, "ok");
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "El plan no es válido.", "danger");
    } finally {
      setBusy(false);
    }
  }

  async function launch() {
    if (!plan || !approved) return;
    setBusy(true);
    try {
      await api(`/api/cases/${caseItem.id}/intruder/run`, {
        method: "POST",
        body: JSON.stringify({ plan, plan_sha256: planHash, approved: true, approved_by: "operador" }),
      });
      onToast("Campaña aprobada y en marcha.", "ok");
      setPlan(null);
      setApproved(false);
      await loadRuns();
      onCaseChanged();
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo lanzar la campaña.", "danger");
    } finally {
      setBusy(false);
    }
  }

  async function stop(id: string) {
    try {
      await api(`/api/intruder/${id}/stop`, { method: "POST" });
      onToast("Detención solicitada.", "warn");
      await loadRuns();
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo detener.", "danger");
    }
  }

  async function inspect(run: IntruderRun) {
    try {
      const result = await api<{ run: IntruderRun; flows: Flow[] }>(`/api/intruder/${run.id}`);
      setOpenRun(result.run);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo abrir la campaña.", "danger");
    }
  }

  return (
    <div className="intruder-pane">
      <div className="notice notice-warn">
        El Intruder exige doble paso: el servidor valida el plan, tú lo apruebas y solo entonces se ejecuta. Sin
        aprobación explícita no hay campaña.
      </div>

      <div className="stack">
        <div className="grid-2">
          <Field label="Método">
            <select value={method} onChange={(event) => setMethod(event.target.value)}>
              {["POST", "GET", "PUT", "PATCH", "DELETE"].map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
          </Field>
          <Field label="URL">
            <input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://example.org/login" />
          </Field>
        </div>
        <Field label="Cabeceras">
          <textarea rows={3} value={headers} onChange={(event) => setHeaders(event.target.value)} />
        </Field>
        <Field label="Cuerpo base">
          <textarea rows={4} value={body} onChange={(event) => setBody(event.target.value)} />
        </Field>

        <div className="grid-3">
          <Field label="Posición">
            <select value={where} onChange={(event) => setWhere(event.target.value as typeof where)}>
              <option value="body_json">body_json</option>
              <option value="body_form">body_form</option>
              <option value="body_raw">body_raw</option>
              <option value="header">header</option>
              <option value="url">url</option>
            </select>
          </Field>
          <Field label="Nombre / marcador">
            <input value={name} onChange={(event) => setName(event.target.value)} placeholder="password" />
          </Field>
          <Field label="Máximo de peticiones">
            <input
              type="number"
              min={1}
              max={500}
              value={maxRequests}
              onChange={(event) => setMaxRequests(Number(event.target.value) || 1)}
            />
          </Field>
        </div>

        <div className="grid-2">
          <Field label="Payloads" hint="Uno por línea.">
            <textarea rows={6} value={payloadText} onChange={(event) => setPayloadText(event.target.value)} />
          </Field>
          <Field label="Retardo entre peticiones (ms)">
            <input
              type="number"
              min={0}
              max={10000}
              value={delay}
              onChange={(event) => setDelay(Number(event.target.value) || 0)}
            />
          </Field>
        </div>

        <div className="row-actions">
          <button className="ghost-button" onClick={() => void preview()} disabled={busy || !url.trim()}>
            {busy ? <Spinner /> : <><FlaskConical size={14} /> Validar plan</>}
          </button>
        </div>

        {plan && (
          <div className="plan-box">
            <div className="plan-head">
              <Badge tone="ok">plan validado</Badge>
              <span className="mono">{planHash.slice(0, 20)}…</span>
            </div>
            <dl className="plan-grid">
              <div><dt>Peticiones</dt><dd>{String(plan.total_requests ?? "—")}</dd></div>
              <div><dt>Posiciones</dt><dd>{Array.isArray(plan.positions) ? plan.positions.length : 0}</dd></div>
              <div><dt>Ruta</dt><dd>{String(plan.route ?? "—")}</dd></div>
              <div><dt>Estimado</dt><dd>{String(plan.estimated_seconds ?? "—")} s</dd></div>
            </dl>
            {Array.isArray(plan.warnings) && (plan.warnings as string[]).length > 0 && (
              <ul className="warning-list">
                {(plan.warnings as string[]).map((warning) => <li key={warning}>{warning}</li>)}
              </ul>
            )}
            <label className="checkline">
              <input type="checkbox" checked={approved} onChange={(event) => setApproved(event.target.checked)} />
              Apruebo este plan concreto y asumo la auditoría
            </label>
            <button className="danger-button" disabled={!approved || busy} onClick={() => void launch()}>
              <Siren size={14} /> Lanzar campaña
            </button>
          </div>
        )}

        <div className="campaign-list">
          <div className="side-title">
            <h3> <Zap size={14} /> Campañas</h3>
            <Badge tone="muted">{runs.length}</Badge>
          </div>
          {runs.length === 0 ? (
            <p className="muted">Sin campañas en este caso.</p>
          ) : (
            <ul className="run-list">
              {runs.map((run) => (
                <li key={run.id}>
                  <div className="campaign-row">
                    <Badge tone={run.status === "done" ? "ok" : run.status === "running" ? "warn" : "muted"}>
                      {run.status}
                    </Badge>
                    <button className="link-button" onClick={() => void inspect(run)}>
                      {run.id.slice(0, 8)} · {run.requests} peticiones
                    </button>
                    <span>{formatTime(run.created_at)}</span>
                    {(run.status === "running" || run.status === "queued") && (
                      <button className="icon-button" title="Detener" onClick={() => void stop(run.id)}>
                        <Square size={13} />
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        {openRun && (
          <div className="plan-box">
            <div className="plan-head">
              <Badge tone="muted">{openRun.status}</Badge>
              <span className="mono">{openRun.id}</span>
              <button className="ghost-button tiny" onClick={() => setOpenRun(null)}>Cerrar</button>
            </div>
            <p className="muted">
              {openRun.requests} peticiones · filtros {JSON.stringify(openRun.result_summary || {})}
            </p>
          </div>
        )}
      </div>
      <p className="hint">
        Estado del entorno: Tor {status?.tor?.bootstrapped ? "listo" : "no listo"} · netns{" "}
        {status?.netns?.ready ? "listo" : "no listo"}. Con la política estricta, una ruta sin Tor se rechaza antes de
        salir.
      </p>
    </div>
  );
}

function ProxyPanel({
  caseItem,
  status,
  onToast,
}: {
  caseItem: CaseItem;
  status: StatusInfo | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
}) {
  const [busy, setBusy] = useState(false);
  const [proxy, setProxy] = useState(status?.proxy || null);

  useEffect(() => {
    setProxy(status?.proxy || null);
  }, [status]);

  async function start() {
    setBusy(true);
    try {
      const result = await api<{ proxy: typeof proxy }>("/api/proxy/start", {
        method: "POST",
        body: JSON.stringify({ case_id: caseItem.id, mode: "regular", case_scope: true }),
      });
      setProxy(result.proxy);
      onToast("Proxy de captura arrancado.", "ok");
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo arrancar el proxy.", "danger");
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setBusy(true);
    try {
      await api("/api/proxy/stop", { method: "POST" });
      onToast("Proxy detenido.", "warn");
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo detener.", "danger");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="proxy-pane">
      <div className="proxy-card">
        <div className="proxy-status">
          <span className={`proxy-orb${proxy?.running ? " on" : ""}`} />
          <div>
            <h2>{proxy?.running ? "Capturando tráfico" : "Proxy detenido"}</h2>
            <p>{proxy?.detail || "mitmproxy no disponible en este entorno."}</p>
          </div>
          <Badge tone={proxy?.running ? "ok" : proxy?.available ? "muted" : "warn"}>
            {proxy?.running ? "activo" : proxy?.available ? "listo" : "no instalado"}
          </Badge>
        </div>

        <dl className="proxy-grid">
          <div><dt>Escucha</dt><dd>{proxy ? `${proxy.host}:${proxy.port}` : "—"}</dd></div>
          <div><dt>Modo</dt><dd>{proxy?.mode || "regular"}</dd></div>
          <div><dt>Casos</dt><dd>solo {caseItem.slug}</dd></div>
          <div><dt>CA</dt><dd>{proxy?.ca ? "generado" : "pendiente"}</dd></div>
        </dl>

        <div className="row-actions">
          {proxy?.running ? (
            <button className="danger-button" onClick={() => void stop()} disabled={busy}>
              <Ban size={14} /> Detener proxy
            </button>
          ) : (
            <button className="primary-button" onClick={() => void start()} disabled={busy || !proxy?.available}>
              <Play size={14} /> Arrancar proxy
            </button>
          )}
          <button
            className="ghost-button"
            onClick={() => void download("/ca", "kenosys-ca.pem").catch((exc) => onToast(exc.message, "danger"))}
          >
            <Download size={14} /> Descargar CA
          </button>
        </div>
      </div>

      <div className="proxy-guide">
        <h3>Cómo capturar</h3>
        <ol>
          <li>Arranca el proxy y descarga el CA.</li>
          <li>Instala el CA en el navegador o dispositivo de prueba.</li>
          <li>
            Configura el proxy HTTP/HTTPS en{" "}
            <code>{proxy ? `${proxy.host}:${proxy.port}` : "host:puerto"}</code>.
          </li>
          <li>Navega solo contra el alcance del caso. Los flujos aparecen en el Historial.</li>
        </ol>
        {!proxy?.available && (
          <div className="notice notice-warn">
            mitmproxy no está instalado. Repeater e Intruder funcionan sin él; la captura pasiva del navegador no.
          </div>
        )}
      </div>
    </div>
  );
}
