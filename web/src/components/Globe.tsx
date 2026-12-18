import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import {
  Crosshair,
  Globe2,
  Layers3,
  LoaderCircle,
  LocateFixed,
  Map as MapIcon,
  RefreshCw,
  Satellite,
  Search,
} from "lucide-react";
import { api } from "../api";
import type { Asset, CaseItem, GeoFeature, Layer, StatusInfo } from "../types";
import { Badge, Empty, Field, Spinner } from "./ui";

interface Props {
  caseItem: CaseItem;
  revision: number;
  status: StatusInfo | null;
  onToast: (message: string, tone?: "ok" | "warn" | "danger") => void;
  onCaseChanged: () => void;
}

const DEFAULT_LAYERS = ["assets", "infra", "exposure"];

function graticule() {
  const features: unknown[] = [];
  for (let lon = -180; lon <= 180; lon += 30) {
    features.push({
      type: "Feature",
      properties: {},
      geometry: {
        type: "LineString",
        coordinates: Array.from({ length: 37 }, (_, index) => [lon, -90 + index * 5]),
      },
    });
  }
  for (let lat = -60; lat <= 60; lat += 30) {
    features.push({
      type: "Feature",
      properties: {},
      geometry: {
        type: "LineString",
        coordinates: Array.from({ length: 73 }, (_, index) => [-180 + index * 5, lat]),
      },
    });
  }
  return { type: "FeatureCollection", features };
}

function emptyCollection() {
  return { type: "FeatureCollection", features: [] as unknown[] };
}

export function Globe({ caseItem, revision, status, onToast, onCaseChanged }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);
  const [layers, setLayers] = useState<Layer[]>([]);
  const [active, setActive] = useState<string[]>(DEFAULT_LAYERS);
  const [features, setFeatures] = useState<GeoFeature[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [value, setValue] = useState("");
  const [kind, setKind] = useState("auto");
  const [resolving, setResolving] = useState(false);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [projection, setProjection] = useState<"globe" | "mercator">("globe");

  const loadMeta = useCallback(async () => {
    const [layerResult, featureResult, assetResult] = await Promise.allSettled([
      api<{ layers: Layer[] }>(`/api/geo/layers?case_id=${caseItem.id}`),
      api<{ features: GeoFeature[] }>(
        `/api/geo/features?case_id=${caseItem.id}&layers=${encodeURIComponent(active.join(","))}`,
      ),
      api<{ assets: Asset[] }>(`/api/cases/${caseItem.id}/assets`),
    ]);
    if (layerResult.status === "fulfilled") setLayers(layerResult.value.layers || []);
    if (featureResult.status === "fulfilled") setFeatures(featureResult.value.features || []);
    if (assetResult.status === "fulfilled") setAssets(assetResult.value.assets || []);
  }, [caseItem.id, active]);

  useEffect(() => {
    void loadMeta();
  }, [loadMeta, revision]);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: {
        version: 8,
        projection: { type: "globe" },
        sources: {
          graticule: { type: "geojson", data: graticule() as never },
          points: { type: "geojson", data: emptyCollection() as never },
        },
        layers: [
          { id: "background", type: "background", paint: { "background-color": "#05080a" } },
          {
            id: "graticule",
            type: "line",
            source: "graticule",
            paint: { "line-color": "#1d2a2c", "line-width": 0.7, "line-opacity": 0.8 },
          },
          {
            id: "points-halo",
            type: "circle",
            source: "points",
            paint: {
              "circle-radius": 15,
              "circle-color": "#a3b23f",
              "circle-opacity": 0.08,
            },
          },
          {
            id: "points",
            type: "circle",
            source: "points",
            paint: {
              "circle-radius": 5,
              "circle-color": [
                "match",
                ["get", "layer"],
                "assets",
                "#a3b23f",
                "exposure",
                "#d9a441",
                "infra",
                "#65b7b0",
                "#8b9691",
              ],
              "circle-stroke-color": "#05080a",
              "circle-stroke-width": 1.5,
            },
          },
        ],
      },
      center: [0, 18],
      zoom: 1.45,
      attributionControl: false,
      maxZoom: 8,
      minZoom: 0.8,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    map.on("load", () => {
      mapRef.current = map;
      setReady(true);
    });
    map.on("click", "points", (event) => {
      const feature = event.features?.[0];
      if (!feature) return;
      const props = feature.properties || {};
      new maplibregl.Popup({ closeButton: true, offset: 12, className: "kns-popup" })
        .setLngLat(event.lngLat)
        .setHTML(
          `<strong>${escapeHtml(String(props.label || "punto"))}</strong><br/><span>${escapeHtml(
            String(props.layer || ""),
          )} · ${escapeHtml(String(props.kind || ""))}</span>`,
        )
        .addTo(map);
    });
    map.on("mousemove", "points", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "points", () => {
      map.getCanvas().style.cursor = "";
    });
    return () => {
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const source = map.getSource("points") as maplibregl.GeoJSONSource | undefined;
    if (!source) return;
    source.setData({
      type: "FeatureCollection",
      features: features.map((feature) => ({
        type: "Feature",
        properties: {
          id: feature.id,
          layer: feature.layer,
          kind: feature.kind,
          label: feature.label,
          value: feature.value,
        },
        geometry: { type: "Point", coordinates: [feature.lon, feature.lat] },
      })),
    } as never);
  }, [features, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const anyMap = map as unknown as { setProjection?: (value: unknown) => void };
    try {
      anyMap.setProjection?.({ type: projection });
    } catch {
      /* older MapLibre builds only expose mercator */
    }
  }, [projection]);

  async function resolve(event: React.FormEvent) {
    event.preventDefault();
    if (!value.trim()) return;
    setResolving(true);
    setResult(null);
    try {
      const response = await api<Record<string, unknown>>(`/api/cases/${caseItem.id}/geo/resolve`, {
        method: "POST",
        body: JSON.stringify({ value: value.trim(), kind, add_asset: true }),
      });
      setResult(response);
      onToast("Resolución completada y activo fijado al caso.", "ok");
      await loadMeta();
      onCaseChanged();
      const first = (response.results as Array<Record<string, unknown>> | undefined)?.[0];
      const geo = first?.geo as Record<string, unknown> | undefined;
      if (geo && typeof geo.latitude === "number" && typeof geo.longitude === "number") {
        mapRef.current?.flyTo({ center: [geo.longitude as number, geo.latitude as number], zoom: 4.2, duration: 1200 });
      }
    } catch (exc) {
      onToast(exc instanceof Error ? exc.message : "No se pudo resolver el objetivo.", "danger");
    } finally {
      setResolving(false);
    }
  }

  function focus(feature: GeoFeature) {
    mapRef.current?.flyTo({ center: [feature.lon, feature.lat], zoom: 5, duration: 900 });
  }

  function fitAll() {
    if (!features.length) {
      mapRef.current?.flyTo({ center: [0, 18], zoom: 1.4, duration: 800 });
      return;
    }
    const first = features[0];
    mapRef.current?.flyTo({ center: [first.lon, first.lat], zoom: 3.4, duration: 900 });
  }

  const activeSet = useMemo(() => new Set(active), [active]);
  const withCoords = assets.filter((asset) => asset.lat != null && asset.lon != null);
  const torReady = status?.tor?.bootstrapped && status?.tor?.socks;

  return (
    <div className="globe-layout">
      <section className="globe-stage">
        <div className="globe-toolbar">
          <div>
            <div className="eyebrow">Globo</div>
            <h1>Capa geográfica del caso</h1>
          </div>
          <div className="globe-tools">
            <div className="segmented">
              <button className={projection === "globe" ? "active" : ""} onClick={() => setProjection("globe")}>
                <Globe2 size={13} /> 3D
              </button>
              <button className={projection === "mercator" ? "active" : ""} onClick={() => setProjection("mercator")}>
                <MapIcon size={13} /> 2D
              </button>
            </div>
            <button className="icon-button" onClick={fitAll} title="Centrar">
              <LocateFixed size={16} />
            </button>
            <button className="icon-button" onClick={() => void loadMeta()} title="Refrescar">
              <RefreshCw size={16} />
            </button>
          </div>
        </div>
        <div className="map-wrap">
          <div ref={containerRef} className="map-canvas" />
          <div className="map-badge">
            <Satellite size={13} /> Globo vectorial · sin tiles externos
          </div>
          {features.length === 0 && (
            <div className="map-overlay">
              <Globe2 size={26} />
              <h3>Sin puntos todavía</h3>
              <p>Resuelve una IP o dominio, o añade coordenadas a un activo, para fijarlo al globo.</p>
            </div>
          )}
          <div className="map-legend">
            <span><i className="legend-dot assets" /> Activos</span>
            <span><i className="legend-dot infra" /> Infraestructura</span>
            <span><i className="legend-dot exposure" /> Exposición</span>
          </div>
        </div>
      </section>

      <aside className="globe-side">
        <div className="globe-side-block">
          <div className="side-title">
            <h3><Crosshair size={15} /> Resolver objetivo</h3>
            <Badge tone={torReady ? "ok" : "warn"}>{torReady ? "Tor listo" : "Tor bootstrap"}</Badge>
          </div>
          <form className="stack-sm" onSubmit={resolve}>
            <Field label="IP o dominio">
              <input value={value} onChange={(event) => setValue(event.target.value)} placeholder="example.org" />
            </Field>
            <div className="grid-2">
              <Field label="Tipo">
                <select value={kind} onChange={(event) => setKind(event.target.value)}>
                  <option value="auto">auto</option>
                  <option value="ip">ip</option>
                  <option value="domain">domain</option>
                </select>
              </Field>
              <button className="primary-button align-end" type="submit" disabled={resolving || !value.trim()}>
                {resolving ? <Spinner label="Resolviendo" /> : <><Search size={14} /> Resolver</>}
              </button>
            </div>
          </form>
          <p className="hint">
            La resolución usa DNS-over-HTTPS e ipwho.is/Shodan InternetDB a través de Tor cuando la política es
            estricta. Si Tor no está listo, se niega: no hay caída silenciosa a red directa.
          </p>
          {result && <ResolveResult result={result} />}
        </div>

        <div className="globe-side-block">
          <div className="side-title">
            <h3><Layers3 size={15} /> Capas</h3>
            <Badge tone="muted">{active.length}</Badge>
          </div>
          <ul className="layer-list">
            {layers.map((layer) => {
              const enabled = activeSet.has(layer.id);
              return (
                <li key={layer.id} className={!layer.ready ? "layer-idle" : ""}>
                  <label className="layer-toggle">
                    <input
                      type="checkbox"
                      checked={enabled}
                      onChange={() => {
                        setActive((current) =>
                          current.includes(layer.id)
                            ? current.filter((item) => item !== layer.id)
                            : [...current, layer.id],
                        );
                      }}
                    />
                    <span className="layer-name">{layer.label}</span>
                    <span className="layer-count">{layer.count}</span>
                  </label>
                  <span className="layer-detail">{layer.detail}</span>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="globe-side-block">
          <div className="side-title">
            <h3><LocateFixed size={15} /> Puntos del caso</h3>
            <Badge tone="muted">{withCoords.length}</Badge>
          </div>
          {withCoords.length === 0 ? (
            <Empty icon={<MapIcon size={18} />} title="Sin coordenadas">
              Añade latitud y longitud a un activo o resuelve una IP.
            </Empty>
          ) : (
            <ul className="item-list compact-list">
              {withCoords.map((asset) => (
                <li key={asset.id}>
                  <div className="item-main">
                    <div className="item-line">
                      <Badge tone="accent">{asset.kind}</Badge>
                      <strong>{asset.value}</strong>
                    </div>
                    <span className="item-sub">
                      {asset.label || "sin etiqueta"} · {asset.lat?.toFixed(3)}, {asset.lon?.toFixed(3)}
                    </span>
                  </div>
                  <button
                    className="icon-button"
                    title="Centrar"
                    onClick={() =>
                      mapRef.current?.flyTo({ center: [asset.lon as number, asset.lat as number], zoom: 5, duration: 900 })
                    }
                  >
                    <LocateFixed size={14} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {features.length > 0 && (
          <div className="globe-side-block">
            <div className="side-title">
              <h3><LoaderCircle size={15} /> Features visibles</h3>
              <Badge tone="muted">{features.length}</Badge>
            </div>
            <ul className="feature-list">
              {features.slice(0, 30).map((feature) => (
                <li key={feature.id}>
                  <button onClick={() => focus(feature)}>
                    <span className={`legend-dot ${feature.layer}`} />
                    <span>{feature.label}</span>
                    <em>{feature.layer}</em>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>
    </div>
  );
}

function ResolveResult({ result }: { result: Record<string, unknown> }) {
  const results = (result.results as Array<Record<string, unknown>>) || [];
  const first = results[0] || {};
  const geo = (first.geo as Record<string, unknown>) || {};
  const exposure = (first.exposure as Record<string, unknown>) || {};
  const ports = (exposure.ports as number[]) || [];
  const vulns = (exposure.vulns as string[]) || [];
  const connection = (geo.connection as Record<string, unknown> | undefined) || {};
  return (
    <div className="resolve-result">
      <div className="resolve-head">
        <Badge tone="ok">resuelto</Badge>
        <strong>{String(result.value || "")}</strong>
        <span>{Array.isArray(result.ips) ? (result.ips as string[]).join(", ") : ""}</span>
      </div>
      <dl>
        <div><dt>Ciudad</dt><dd>{String(geo.city || "—")}</dd></div>
        <div><dt>País</dt><dd>{String(geo.country || "—")}</dd></div>
        <div><dt>ASN</dt><dd>{String(connection.asn || geo.asn || "—")}</dd></div>
        <div><dt>Puertos</dt><dd>{ports.length ? ports.join(", ") : "sin datos"}</dd></div>
        <div><dt>CVEs</dt><dd>{vulns.length ? vulns.slice(0, 6).join(", ") : "sin datos"}</dd></div>
      </dl>
    </div>
  );
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => {
    const map: Record<string, string> = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    };
    return map[char];
  });
}
