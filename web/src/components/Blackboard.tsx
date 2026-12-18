import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Grid2x2,
  Link2,
  Maximize2,
  Move,
  Plus,
  RotateCcw,
  StickyNote,
  Trash2,
} from "lucide-react";
import { api, formatTime } from "../api";
import type { BoardCard, BoardData, CaseItem } from "../types";
import { Badge, Empty, Field, Modal, Spinner } from "./ui";

interface Props {
  caseItem: CaseItem;
  revision: number;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onCaseChanged: () => void;
}

const KINDS = ["note", "asset", "finding", "evidence", "flow", "question", "hypothesis"] as const;
const CARD_W = 280;

const KIND_TONE: Record<string, string> = {
  note: "muted",
  asset: "accent",
  finding: "danger",
  evidence: "ok",
  flow: "warn",
  question: "warn",
  hypothesis: "accent",
};

function emptyBoard(): BoardData {
  return { cards: [], links: [], viewport: { x: 0, y: 0, zoom: 1 } };
}

export function Blackboard({ caseItem, revision, onToast, onCaseChanged }: Props) {
  const [board, setBoard] = useState<BoardData>(emptyBoard());
  const [loading, setLoading] = useState(true);
  const [dragging, setDragging] = useState<string | null>(null);
  const [editing, setEditing] = useState<BoardCard | null>(null);
  const [creating, setCreating] = useState(false);
  const [linkFrom, setLinkFrom] = useState<string | null>(null);
  const [viewport, setViewport] = useState({ x: 0, y: 0, zoom: 1 });
  const [panning, setPanning] = useState<{ x: number; y: number } | null>(null);
  const [saving, setSaving] = useState(false);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const saveTimer = useRef<number | null>(null);

  const load = useCallback(async () => {
    try {
      const result = await api<{ data: BoardData }>(`/api/cases/${caseItem.id}/board`);
      const data = result.data || emptyBoard();
      setBoard({ ...emptyBoard(), ...data, cards: data.cards || [], links: data.links || [] });
      if (data.viewport) setViewport(data.viewport);
      setLoading(false);
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo cargar el Blackboard.", "danger");
      setLoading(false);
    }
  }, [caseItem.id, onToast]);

  useEffect(() => {
    void load();
  }, [load, revision]);

  const persist = useCallback(
    async (next: BoardData) => {
      setSaving(true);
      try {
        await api(`/api/cases/${caseItem.id}/board`, {
          method: "PUT",
          body: JSON.stringify({ data: next }),
        });
        onCaseChanged();
      } catch (exc) {
        onToast(exc instanceof Error ? exc.message : "No se pudo guardar el tablero.", "danger");
      } finally {
        setSaving(false);
      }
    },
    [caseItem.id, onToast, onCaseChanged],
  );

  const queueSave = useCallback(
    (next: BoardData) => {
      if (saveTimer.current) window.clearTimeout(saveTimer.current);
      saveTimer.current = window.setTimeout(() => void persist(next), 450);
    },
    [persist],
  );

  function moveCard(id: string, x: number, y: number, commit = false) {
    setBoard((current) => {
      const next = {
        ...current,
        cards: current.cards.map((card) => (card.id === id ? { ...card, x, y } : card)),
      };
      if (commit) queueSave(next);
      return next;
    });
  }

  function onDrop(event: React.DragEvent) {
    event.preventDefault();
    const raw = event.dataTransfer.getData("application/x-kenosys");
    if (!raw || !canvasRef.current) return;
    let payload: Record<string, unknown> = {};
    try {
      payload = JSON.parse(raw);
    } catch {
      return;
    }
    const rect = canvasRef.current.getBoundingClientRect();
    const x = (event.clientX - rect.left - viewport.x) / viewport.zoom - CARD_W / 2;
    const y = (event.clientY - rect.top - viewport.y) / viewport.zoom - 30;
    const card: BoardCard = {
      id: `card-${crypto.randomUUID().slice(0, 10)}`,
      title: String(payload.title || "Tarjeta"),
      body: String(payload.body || ""),
      kind: String(payload.kind || "note"),
      x: Math.round(x),
      y: Math.round(y),
      w: CARD_W,
      h: 170,
      asset_id: payload.asset_id as string | undefined,
      finding_id: payload.finding_id as string | undefined,
      flow_id: payload.flow_id as number | undefined,
      severity: payload.severity as string | undefined,
      source: "blackboard",
    };
    const next = { ...board, cards: [...board.cards, card] };
    setBoard(next);
    queueSave(next);
  }

  function removeCard(id: string) {
    const next = {
      ...board,
      cards: board.cards.filter((card) => card.id !== id),
      links: board.links.filter((link) => link.from !== id && link.to !== id),
    };
    setBoard(next);
    queueSave(next);
  }

  function saveCard(card: BoardCard) {
    const exists = board.cards.some((item) => item.id === card.id);
    const next = {
      ...board,
      cards: exists ? board.cards.map((item) => (item.id === card.id ? card : item)) : [...board.cards, card],
    };
    setBoard(next);
    setEditing(null);
    setCreating(false);
    queueSave(next);
  }

  function connect(to: string) {
    if (!linkFrom || linkFrom === to) {
      setLinkFrom(null);
      return;
    }
    const exists = board.links.some(
      (link) => (link.from === linkFrom && link.to === to) || (link.from === to && link.to === linkFrom),
    );
    const next = {
      ...board,
      links: exists
        ? board.links
        : [...board.links, { id: `link-${crypto.randomUUID().slice(0, 8)}`, from: linkFrom, to }],
    };
    setBoard(next);
    setLinkFrom(null);
    queueSave(next);
  }

  function resetView() {
    const next = { ...board, viewport: { x: 0, y: 0, zoom: 1 } };
    setViewport(next.viewport);
    setBoard(next);
    queueSave(next);
  }

  function zoomBy(delta: number) {
    const zoom = Math.min(1.8, Math.max(0.45, viewport.zoom + delta));
    const next = { ...board, viewport: { ...viewport, zoom } };
    setViewport(next.viewport);
    setBoard(next);
    queueSave(next);
  }

  const position = (card: BoardCard) => ({
    left: card.x * viewport.zoom + viewport.x,
    top: card.y * viewport.zoom + viewport.y,
    width: card.w || CARD_W,
    transform: `scale(${viewport.zoom})`,
    transformOrigin: "top left",
  });

  return (
    <div className="board-layout">
      <section className="board-stage">
        <div className="board-toolbar">
          <div>
            <div className="eyebrow">Blackboard</div>
            <h1>Espacio de trabajo del caso</h1>
          </div>
          <div className="board-tools">
            <Badge tone={saving ? "warn" : "muted"}>{saving ? "guardando" : "sincronizado"}</Badge>
            <button className="ghost-button" onClick={() => setCreating(true)}>
              <Plus size={14} /> Tarjeta
            </button>
            <button className="icon-button" title="Alejar" onClick={() => zoomBy(-0.15)}>−</button>
            <span className="zoom-readout">{Math.round(viewport.zoom * 100)}%</span>
            <button className="icon-button" title="Acercar" onClick={() => zoomBy(0.15)}>+</button>
            <button className="icon-button" title="Centrar" onClick={resetView}>
              <RotateCcw size={15} />
            </button>
          </div>
        </div>

        <div
          className={`board-canvas${panning ? " panning" : ""}`}
          ref={canvasRef}
          onDragOver={(event) => event.preventDefault()}
          onDrop={onDrop}
          onMouseDown={(event) => {
            if (event.target !== event.currentTarget && !(event.target as HTMLElement).classList.contains("board-grid")) return;
            setPanning({ x: event.clientX - viewport.x, y: event.clientY - viewport.y });
          }}
          onMouseMove={(event) => {
            if (!panning) return;
            setViewport((current) => ({ ...current, x: event.clientX - panning.x, y: event.clientY - panning.y }));
          }}
          onMouseUp={() => setPanning(null)}
          onMouseLeave={() => setPanning(null)}
          onDoubleClick={(event) => {
            if (event.target !== event.currentTarget) return;
            setCreating(true);
          }}
        >
          <div className="board-grid" />

          <svg className="board-links" aria-hidden="true">
            {board.links.map((link) => {
              const from = board.cards.find((card) => card.id === link.from);
              const to = board.cards.find((card) => card.id === link.to);
              if (!from || !to) return null;
              const x1 = (from.x + (from.w || CARD_W) / 2) * viewport.zoom + viewport.x;
              const y1 = (from.y + 80) * viewport.zoom + viewport.y;
              const x2 = (to.x + (to.w || CARD_W) / 2) * viewport.zoom + viewport.x;
              const y2 = (to.y + 80) * viewport.zoom + viewport.y;
              const mx = (x1 + x2) / 2;
              return (
                <path
                  key={link.id || `${link.from}-${link.to}`}
                  d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                  className="board-link"
                />
              );
            })}
          </svg>

          {board.cards.map((card) => (
            <article
              key={card.id}
              className={`board-card board-card-${card.kind}${linkFrom === card.id ? " link-source" : ""}`}
              style={position(card)}
              draggable={false}
              onMouseDown={(event) => {
                if ((event.target as HTMLElement).closest("button, textarea, input")) return;
                const startX = event.clientX;
                const startY = event.clientY;
                const origin = { x: card.x, y: card.y };
                setDragging(card.id);
                const onMove = (move: MouseEvent) => {
                  moveCard(
                    card.id,
                    Math.round(origin.x + (move.clientX - startX) / viewport.zoom),
                    Math.round(origin.y + (move.clientY - startY) / viewport.zoom),
                  );
                };
                const onUp = (up: MouseEvent) => {
                  window.removeEventListener("mousemove", onMove);
                  window.removeEventListener("mouseup", onUp);
                  setDragging(null);
                  moveCard(
                    card.id,
                    Math.round(origin.x + (up.clientX - startX) / viewport.zoom),
                    Math.round(origin.y + (up.clientY - startY) / viewport.zoom),
                    true,
                  );
                };
                window.addEventListener("mousemove", onMove);
                window.addEventListener("mouseup", onUp);
              }}
            >
              <header>
                <span className={`card-grip ${dragging === card.id ? "active" : ""}`}>
                  <Move size={12} />
                </span>
                <Badge tone={(KIND_TONE[card.kind] as "accent" | "danger" | "ok" | "warn" | "muted") || "muted"}>
                  {card.kind}
                </Badge>
                {card.severity && <span className="card-severity">{card.severity}</span>}
                <div className="card-actions">
                  <button
                    className="icon-button"
                    title="Conectar con otra tarjeta"
                    onClick={() => (linkFrom ? connect(card.id) : setLinkFrom(card.id))}
                  >
                    <Link2 size={12} />
                  </button>
                  <button className="icon-button" title="Editar" onClick={() => setEditing(card)}>
                    <StickyNote size={12} />
                  </button>
                  <button className="icon-button" title="Eliminar" onClick={() => removeCard(card.id)}>
                    <Trash2 size={12} />
                  </button>
                </div>
              </header>
              <h3>{card.title}</h3>
              <div className="card-body">{card.body || <span className="muted">Sin cuerpo.</span>}</div>
              {card.source && <footer>{card.source}</footer>}
            </article>
          ))}

          {board.cards.length === 0 && !loading && (
            <div className="board-empty">
              <Empty icon={<BookOpen size={22} />} title="El tablero espera una idea">
                Arrastra un activo o un hallazgo desde la Consola, o crea una tarjeta con doble clic. Aquí se piensa
                antes de disparar.
              </Empty>
            </div>
          )}
          {loading && <div className="board-loading"><Spinner label="Cargando tablero" /></div>}
        </div>

        <div className="board-foot">
          <span><Grid2x2 size={13} /> {board.cards.length} tarjetas · {board.links.length} enlaces</span>
          <span><Maximize2 size={13} /> arrastra el fondo para moverte · doble clic para crear</span>
        </div>
      </section>

      <aside className="board-side">
        <div className="globe-side-block">
          <div className="side-title">
            <h3>Tarjetas</h3>
            <Badge tone="muted">{board.cards.length}</Badge>
          </div>
          {board.cards.length === 0 ? (
            <p className="muted">Vacío. Doble clic en el lienzo o pulsa «Tarjeta».</p>
          ) : (
            <ul className="item-list compact-list">
              {board.cards.map((card) => (
                <li key={card.id}>
                  <button className="board-jump" onClick={() => setEditing(card)}>
                    <span className={`dot dot-${KIND_TONE[card.kind] || "muted"}`} />
                    <span>{card.title}</span>
                    <em>{card.kind}</em>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="globe-side-block">
          <div className="side-title"><h3>Enlaces</h3><Badge tone="muted">{board.links.length}</Badge></div>
          {board.links.length === 0 ? (
            <p className="muted">Selecciona el icono de cadena en una tarjeta y luego en otra para unirlas.</p>
          ) : (
            <ul className="link-list">
              {board.links.map((link) => {
                const from = board.cards.find((card) => card.id === link.from);
                const to = board.cards.find((card) => card.id === link.to);
                return (
                  <li key={link.id}>
                    <span>{from?.title || link.from}</span>
                    <em>→</em>
                    <span>{to?.title || link.to}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="globe-side-block">
          <div className="side-title"><h3>Sesión</h3></div>
          <p className="muted">
            El tablero se guarda en PostgreSQL por caso. Se puede exportar a Markdown desde la Consola, pestaña
            Evidencia.
          </p>
          <p className="muted">Última carga: {formatTime(new Date().toISOString())}</p>
        </div>
      </aside>

      {(creating || editing) && (
        <CardEditor
          card={
            editing || {
              id: `card-${crypto.randomUUID().slice(0, 10)}`,
              title: "",
              body: "",
              kind: "note",
              x: 80,
              y: 80,
              w: CARD_W,
              h: 170,
            }
          }
          onClose={() => {
            setCreating(false);
            setEditing(null);
          }}
          onSave={saveCard}
        />
      )}
    </div>
  );
}

function CardEditor({
  card,
  onClose,
  onSave,
}: {
  card: BoardCard;
  onClose: () => void;
  onSave: (card: BoardCard) => void;
}) {
  const [title, setTitle] = useState(card.title);
  const [body, setBody] = useState(card.body);
  const [kind, setKind] = useState(card.kind);

  return (
    <Modal title={card.title ? "Editar tarjeta" : "Nueva tarjeta"} onClose={onClose}>
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (!title.trim()) return;
          onSave({ ...card, title: title.trim(), body, kind });
        }}
      >
        <Field label="Título">
          <input autoFocus value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} />
        </Field>
        <Field label="Tipo">
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            {KINDS.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </Field>
        <Field label="Cuerpo" hint="Markdown ligero: se muestra como texto, sin ejecutar nada.">
          <textarea rows={7} value={body} onChange={(event) => setBody(event.target.value)} />
        </Field>
        <footer className="modal-actions">
          <button type="button" className="ghost-button" onClick={onClose}>Cancelar</button>
          <button type="submit" className="primary-button">Guardar tarjeta</button>
        </footer>
      </form>
    </Modal>
  );
}
