import { useState } from "react";
import type { CaseItem } from "../types";
import { api, splitList } from "../api";
import { Field, Modal, Spinner } from "./ui";

const MODES = ["recon", "web", "host", "osint", "geo", "ops", "lab", "report"];

export function CaseDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (item: CaseItem) => void;
}) {
  const [name, setName] = useState("");
  const [mode, setMode] = useState("recon");
  const [domains, setDomains] = useState("");
  const [ips, setIps] = useState("");
  const [urls, setUrls] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setError("El caso necesita un nombre.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const payload = {
        name: name.trim(),
        mode,
        scope: {
          domains: splitList(domains),
          ips: splitList(ips),
          urls: splitList(urls),
          notes: "",
        },
        notes: notes.trim() || null,
      };
      const result = await api<{ case: CaseItem }>("/api/cases", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      onCreated(result.case);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "No se pudo crear el caso.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Nuevo caso"
      subtitle="El alcance declarado es la frontera que el servidor aplica. Lo que no esté aquí, no se ejecuta."
      onClose={onClose}
      wide
    >
      <form className="stack" onSubmit={submit}>
        <div className="grid-2">
          <Field label="Nombre del caso" wide>
            <input
              autoFocus
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Auditoría interna · lab"
              maxLength={160}
            />
          </Field>
          <Field label="Modo" hint="lab permite ejecución directa auditada; recon exige Tor y alcance.">
            <select value={mode} onChange={(event) => setMode(event.target.value)}>
              {MODES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <div className="grid-3">
          <Field label="Dominios" hint="Uno por línea o separados por coma.">
            <textarea
              rows={3}
              value={domains}
              onChange={(event) => setDomains(event.target.value)}
              placeholder="example.org&#10;*.example.org"
            />
          </Field>
          <Field label="IPs / redes" hint="Acepta IPs y rangos CIDR.">
            <textarea
              rows={3}
              value={ips}
              onChange={(event) => setIps(event.target.value)}
              placeholder="192.168.1.10&#10;10.0.0.0/24"
            />
          </Field>
          <Field label="URLs" hint="Se extrae el host para el alcance.">
            <textarea
              rows={3}
              value={urls}
              onChange={(event) => setUrls(event.target.value)}
              placeholder="https://example.org/login"
            />
          </Field>
        </div>

        <Field label="Notas de encuadre" hint="Qué se investiga, qué queda fuera y por qué.">
          <textarea
            rows={3}
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            placeholder="Objetivo propio. Pasivo primero. Sin acciones destructivas."
          />
        </Field>

        {mode === "lab" && (
          <div className="notice notice-warn">
            Modo <strong>lab</strong>: sin Tor obligatorio y con ruta directa posible. Cada ejecución queda
            auditada. Úsalo solo sobre sistemas propios.
          </div>
        )}
        {error && <div className="notice notice-danger">{error}</div>}

        <footer className="modal-actions">
          <button type="button" className="ghost-button" onClick={onClose}>
            Cancelar
          </button>
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? <Spinner label="Creando" /> : "Crear caso y abrir consola"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
