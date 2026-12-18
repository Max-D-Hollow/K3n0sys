# Kenosys — Anexo técnico

> Detalle de implementación para `Tarea.md`. Si algo de aquí contradice el plan, manda el
> plan; este documento se corrige después.

**Versión:** 2026-12-03

---

## 1. Stack

| Capa | Elección | Motivo |
|---|---|---|
| API | Python 3.14 + FastAPI + Uvicorn | Async nativo, tipado, rápido de iterar |
| ORM / migraciones | SQLAlchemy 2 + Alembic | Migraciones versionadas desde el día uno |
| Base de datos | PostgreSQL 17 + PostGIS 3 | Geoespacial real, concurrencia, `jsonb` |
| Motor del agente | **opencode v2.4.4** (servicio local) | Ya existe: sesiones, agentes, permisos, proveedores |
| Cliente opencode | generado desde `/openapi.json` | Contrato vivo, no rutas a mano |
| Proxy MITM | **mitmproxy** (BSD-3) como librería | Addons en Python, archivos de flujo, repetidor propio encima |
| Frontend | React 19 + Vite + TypeScript | Excalidraw exige React |
| Globo 3D | CesiumJS | Lo más cercano a Google Earth que es libre |
| Mapa 2D | MapLibre GL | Vectorial, sin API key |
| Canvas | `@excalidraw/excalidraw` | MIT, JSON como formato |
| Estilo | Tailwind + tokens CSS | El sistema de diseño de Watson, traducido |
| Tiempo real | SSE | Suficiente y más simple que WebSocket |
| Trabajos | `asyncio` + cola en memoria (F2), `arq` si duele | Sin Celery |
| Empaquetado | Docker Compose + CLI `kenosys` | Un comando, fallo ruidoso |

### 1.1 Layout del repositorio

La raíz del proyecto **es** `/home/k3n0s/Prjkt`. No hay subcarpeta `Kenosys/`.

```
/home/k3n0s/Prjkt/            ← raíz del repo
├── pyproject.toml
├── docker-compose.yml
├── Dockerfile
├── .dockerignore
├── .gitignore
├── Tarea.md                  ← el plan
├── Kenosys-Arquitectura.md   ← este anexo
├── copy.md                   ← nota original de visión (histórica)
├── src/kenosys/
│   ├── api/                  ← rutas FastAPI
│   ├── core/                 ← casos, activos, evidencia, auditoría
│   ├── runner/               ← ejecución, argv, guardas, ruido
│   ├── netns/                ← namespace, nftables, Tor, pruebas de fuga
│   ├── intercept/            ← mitmproxy, repetidor, intruder
│   ├── collectors/           ← OSINT
│   ├── geo/                  ← capas, PostGIS
│   └── cli/                  ← `kenosys`
├── web/                      ← React + Vite + TS
├── modes/                    ← un directorio por modo
├── migrations/               ← Alembic
├── tests/
└── Watson/                   ← proyecto ajeno, ignorado por git
```

Dos reglas de convivencia con `Watson/`:

- Tiene su propio `.git` → va en `.gitignore` para no anidar repos.
- Tiene `node_modules` y `.venv` → va en `.dockerignore` para no inflar el contexto de build.

---

## 2. El puente con opencode

### 2.1 Principios

1. **El contrato se lee, no se adivina.** `GET /openapi.json`, cliente generado. Si opencode
   sube de versión, se regenera.
2. **La memoria la guarda opencode.** Kenosys solo referencia el `id` de sesión.
3. **Kenosys no ejecuta las herramientas del agente.** El agente las ejecuta por su propio
   permission gate; Kenosys ejecuta **sus** herramientas por el `Runner`.

### 2.2 Sesiones

| Sesión | Ciclo de vida | Uso |
|---|---|---|
| `Kenosys` (maestra) | Persistente; se recrea al borrar historial | Trabajo general y orquestación |
| `caso-<slug>` | Nace con el caso, muere con él | Contexto aislado por investigación |

Al crear un caso se crea su sesión y se le inyecta el *brief*: alcance, activos conocidos y
modo.

### 2.3 Agente Ker

En `~/.config/opencode/opencode.jsonc`, bajo `agents`. Prompt especializado en BlackArch y
post-explotación, herramientas y permisos propios, modelo heredado o fijado según Ajustes.
Definirlo en opencode permite invocarlo desde el TUI, desde OpenCode y desde Kenosys, con
los mismos permisos y la misma auditoría.

### 2.4 Streaming

`GET /events` del servicio (SSE) → Kenosys filtra por sesión, normaliza a
`{type, session, at, payload}` y reemite. La UI nunca habla con opencode directamente.

---

## 3. Esquema de datos

```sql
create table cases (
  id               uuid primary key default gen_random_uuid(),
  name             text not null,
  slug             text unique not null,
  status           text not null default 'open',
  mode             text not null default 'recon',
  scope            jsonb not null default '{}',
  opencode_session text,
  created_at       timestamptz not null default now()
);

create table assets (
  id         uuid primary key default gen_random_uuid(),
  case_id    uuid not null references cases(id) on delete cascade,
  kind       text not null,      -- host|domain|ip|service|url|person|org|device
  value      text not null,
  geom       geography(Point,4326),
  attrs      jsonb not null default '{}',
  first_seen timestamptz not null default now(),
  unique (case_id, kind, value)
);
create index assets_geom_idx on assets using gist (geom);
create index assets_case_idx on assets (case_id, kind);

create table explorations (
  id          bigserial primary key,
  case_id     uuid not null references cases(id) on delete cascade,
  session_id  text,
  intent      text,
  tool        text,
  argv        jsonb,
  decision    text,              -- allow | deny | ask
  status      text not null,     -- queued|running|done|failed|blocked
  exit_code   int,
  started_at  timestamptz,
  finished_at timestamptz
);

create table findings (
  id         uuid primary key default gen_random_uuid(),
  case_id    uuid not null references cases(id) on delete cascade,
  title      text not null,
  severity   text,
  class      text,
  confidence text,
  status     text not null default 'draft',
  body       text,
  created_at timestamptz not null default now()
);

create table evidence (
  id          uuid primary key default gen_random_uuid(),
  finding_id  uuid not null references findings(id) on delete cascade,
  kind        text not null,     -- command|http|file|screenshot|source
  source      text,
  sha256      text,
  path        text,
  attrs       jsonb not null default '{}',
  captured_at timestamptz not null default now()
);

create table finding_assets (
  finding_id uuid references findings(id) on delete cascade,
  asset_id   uuid references assets(id)  on delete cascade,
  primary key (finding_id, asset_id)
);

-- Tráfico HTTP capturado
create table flows (
  id             bigserial primary key,
  case_id        uuid not null references cases(id) on delete cascade,
  upstream_host  text not null,
  scheme         text not null,
  method         text not null,
  url            text not null,
  req_headers    jsonb not null default '{}',
  req_body_path  text,
  req_sha256     text,
  status         int,
  res_headers    jsonb not null default '{}',
  res_body_path  text,
  res_sha256     text,
  size           int,
  duration_ms    int,
  tags           text[] not null default '{}',
  captured_at    timestamptz not null default now()
);
create index flows_case_idx on flows (case_id, captured_at desc);
create index flows_url_idx  on flows using gin (to_tsvector('simple', url));

-- Campañas del intruder
create table intruder_runs (
  id           uuid primary key default gen_random_uuid(),
  case_id      uuid not null references cases(id) on delete cascade,
  flow_id      bigint references flows(id) on delete set null,
  plan         jsonb not null,      -- plan validado, con su hash
  approved_by  text,
  status       text not null default 'queued',
  requests     int not null default 0,
  stopped      text,                -- motivo de parada
  started_at   timestamptz,
  finished_at  timestamptz
);

create table geo_features (
  id         bigserial primary key,
  layer      text not null,
  ext_id     text,
  geom       geography(Geometry,4326),
  props      jsonb not null default '{}',
  fetched_at timestamptz not null default now(),
  unique (layer, ext_id)
);
create index geo_features_geom_idx on geo_features using gist (geom);

create table audit (
  id       bigserial primary key,
  at       timestamptz not null default now(),
  actor    text,
  action   text not null,
  resource text,
  detail   jsonb not null default '{}'
);
```

**Regla de oro:** `geo_features` es caché con caducidad; `assets` es lo que el caso afirma.
Una IP geolocalizada no es un activo hasta que alguien la fija.

---

## 4. Tor endurecido

### 4.1 Topología

```
host ─────────────────────────────────────────────────────────
  tor  (TransPort 9040, DNSPort 5353, SocksPort 9050, aislado)
    │
  veth-kns-host 10.200.0.1/30
    │
  ┌─ netns "kns" ──────────────────────────────────────────┐
  │  veth-kns 10.200.0.2/30, ruta por defecto .1            │
  │  nftables:                                              │
  │    tcp        → dnat 10.200.0.1:9040                    │
  │    udp/53     → dnat 10.200.0.1:5353                    │
  │    icmp       → drop                                    │
  │    resto      → drop (UDP no-DNS incluido)              │
  └─────────────────────────────────────────────────────────┘
```

Toda herramienta se lanza con `ip netns exec kns <argv>`. Lo que no sea TCP o DNS muere.

### 4.2 torrc

```ini
SocksPort   9050 IsolateDestAddr IsolateDestPort IsolateSOCKSAuth
TransPort   9040 IsolateDestAddr IsolateDestPort
DNSPort     5353
ControlPort 9051

MaxCircuitDirtiness 60
NewCircuitPeriod    30

ClientUseIPv6 0
ClientRejectInternalAddresses 1
AutomapHostsOnResolve 1
SafeLogging 1

# Puentes si la red bloquea Tor (opcional, activable desde Ajustes)
# UseBridges 1
# ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy
# Bridge obfs4 <IP>:<puerto> <fingerprint> cert=<...> iat-mode=0
```

`IsolateDestAddr` y `IsolateDestPort` hacen que cada destino use un circuito distinto: un
escaneo a 200 hosts no comparte circuito, y no se puede correlacionar por circuito.

### 4.3 Reglas de arranque

1. Levantar `tor`, esperar `bootstrap 100 %`.
2. Montar `veth` y `nftables`.
3. **Prueba de fuga**, obligatoria, en tres pasos:
   - IP: la vista desde el namespace debe ser una salida Tor.
   - DNS: la resolución debe pasar por `DNSPort` (comprobar que el resolver del sistema no
     aparece en la respuesta).
   - Fail-closed: con `tor` parado, **toda** conexión debe fallar.
4. Si algo falla: el modo `kenosys` no ejecuta nada y la UI muestra el fallo con su detalle.

### 4.4 Dos carriles

| Carril | Quién | Cómo sale |
|---|---|---|
| **A — herramientas** | CLI (`nmap`, `ffuf`, `curl`…) | `netns` + DNAT → TransPort |
| **B — proxy web** | mitmproxy | `--mode upstream:socks5://127.0.0.1:9050` |

El carril B existe porque mitmproxy necesita resolver y conectar por su cuenta; encadenarlo
a SOCKS5 con resolución remota evita fugas de DNS. Cada carril tiene su prueba de fuga.

### 4.5 `nmap` sobre Tor

| Técnica | Funciona | Nota |
|---|---|---|
| `-sT` | Sí | Único modo válido |
| `-sV` | Sí, lento | Banner grabbing TCP |
| NSE sobre TCP | Parcial | Los que no usan raw sockets |
| `-sS` | No | El kernel completa el handshake; todo parece abierto |
| `-sU` | No | Tor no transporta UDP |
| `-O` | No | Requiere ICMP y paquetes crudos |
| `-PE`/`-PP` | No | ICMP bloqueado; obligatorio `-Pn` |

Perfil forzado en modo Tor:

```bash
nmap -sT -Pn -sV --max-rate 50 --max-retries 1 --host-timeout 90s <objetivo>
```

Sin `--max-rate`, un escaneo de clase C por Tor tarda horas y satura el circuito.

### 4.6 Límites honestos

- Tor no anonimiza acciones autenticadas ni correlación temporal.
- Los nodos de salida ven el tráfico no cifrado.
- ICMP, UDP arbitrario y escaneos half-open no existen aquí.
- En algunas redes y países Tor está bloqueado o restringido; para eso están los puentes.

### 4.7 Clasificación de ruido

El `Runner` no pregunta: consulta la clase y actúa. Se declara por herramienta y, en las
complejas, por flags.

```python
NOISE = {
    "dig":     "passive",
    "whois":   "passive",
    "curl":    "low",
    "nmap":    "by_flags",   # ver abajo
    "ffuf":    "medium",
    "gobuster":"medium",
    "hydra":   "loud",
    "sqlmap":  "loud",
}

def nmap_noise(argv):
    if any(f in argv for f in ("-T4", "-T5", "--min-rate", "-sS", "-sU", "-O")):
        return "loud"
    if "-sV" in argv:
        return "medium"
    return "low"
```

Política por perfil:

| Perfil | Permite | Exige |
|---|---|---|
| `silent` (por defecto) | `passive`, `low` | — |
| `standard` | + `medium` | justificación en el caso |
| `lab` | todo | nada, pero todo se audita |

### 4.8 Lo que es teatro sobre Tor

| Técnica | Por qué no sirve |
|---|---|
| `-f` / `--mtu` (fragmentar) | El exit node reconstruye el flujo TCP |
| `-D` (señuelos) | Los señuelos salen por el mismo circuito o no salen |
| `--spoof-mac` | No hay MAC en juego |
| `--source-port` | El puerto lo elige el kernel local |
| `--data-length` | Solo cambia el payload de tu propio stream |

Lo que sí funciona: **menos peticiones, más espaciadas, sin sesión autenticada y con
circuitos aislados**. El resto es cosmética.

### 4.9 Entorno del Runner

```bash
export HISTFILE=/dev/null
export HISTSIZE=0
export TMPDIR=/run/kenosys/tmp      # tmpfs
export NO_AT_BRIDGE=1
export DO_NOT_TRACK=1
```

Sin `~/.bash_history`, sin caché de herramientas en disco, sin telemetría. Lo que se guarda
es solo lo que se convierte en evidencia del caso, con su hash.

---

## 5. Interceptor

### 5.1 Motor

`mitmproxy` como librería (`mitmproxy.addons`, `mitmproxy.http`). Tres modos:

| Modo | Uso |
|---|---|
| `regular` | Proxy explícito en `127.0.0.1:8080`; el navegador o el dispositivo apunta ahí |
| `transparent` | Redirección desde `nftables`; útil para apps que ignoran el proxy |
| `upstream` | Encadenado a Tor por SOCKS5 (carril B) |

El CA se genera al primer arranque y se sirve en `GET /ca` con su huella.

### 5.2 Vistas

- **Historial** — `flows`: filtros por host, método, estado, MIME, tamaño y texto; cuerpos en
  disco; etiquetas; «enviar al caso».
- **Repeater** — carga un flujo, permite editar método, URL, cabeceras y cuerpo, reenvía, y
  compara con el original por bytes o por estructura.
- **Intruder** — ver §5.3.
- **Comparador** — dos flujos o dos respuestas, diff por líneas o por árbol.

### 5.3 Intruder con guardas

**Plan** (JSON, validado por esquema antes de ejecutar):

```json
{
  "flow_id": 1234,
  "positions": [{"in": "body", "name": "password"}],
  "payloads": {"kind": "file", "path": "/usr/share/wordlists/rockyou.txt"},
  "attack": "sniper",
  "concurrency": 4,
  "delay_ms": 300,
  "jitter_ms": 150,
  "max_requests": 500,
  "stop_on": ["lockout", "status_429_burst", "identical_3"],
  "scope_ok": true,
  "plan_sha256": "…"
}
```

**Guardas, todas en servidor, ninguna en la UI:**

| Guarda | Regla |
|---|---|
| Scope | El host de destino debe pertenecer al alcance declarado del caso |
| Aprobación | Requiere clic humano; **nunca** automática para el intruder |
| Rate limit | Por defecto 4 req/s y 500 peticiones por campaña |
| Bloqueo | 3 fallos idénticos, `429`, o página de captcha → parada inmediata |
| Presupuesto | `max_requests` y tiempo máximo; al agotarse, parada limpia |
| Auditoría | Plan, hash, aprobador y motivo de parada en `intruder_runs` |

**Clasificación de resultados:** por estado, longitud, hash del cuerpo y similitud. Los
outliers se destacan; el resto se agrupa. Sin eso, 500 respuestas son ruido.

### 5.4 Planificador IA

El patrón es **la IA propone, la máquina ejecuta**:

1. Ker recibe el flujo y el objetivo, y emite un `plan` JSON.
2. El servidor valida: esquema, scope, posiciones permitidas, límites.
3. Se muestra al humano con el resumen y el coste estimado.
4. Aprobado → `Runner` ejecuta y transmite resultados por SSE.
5. Ker recibe un **resumen** (estados, longitudes, outliers), nunca las credenciales en claro.

Si el plan no valida, se rechaza y se explica por qué. La IA no tiene socket.

### 5.5 Credenciales encontradas

Se guardan **enmascaradas** en evidencia, con hash y referencia al flujo que las produjo.
Los logs las redactan. Verlas en claro es una acción explícita del operador, y queda auditada.

---

## 6. API de Kenosys (borrador)

| Método | Ruta | Uso |
|---|---|---|
| GET | `/healthz` | Estado del proceso |
| GET | `/api/version` | Versión, Postgres, Tor |
| GET/POST | `/api/cases` | Listar / crear |
| GET/PATCH/DELETE | `/api/cases/{id}` | Detalle / editar / borrar |
| GET/POST | `/api/cases/{id}/assets` | Grafo de activos |
| GET/POST | `/api/cases/{id}/findings` | Hallazgos |
| POST | `/api/cases/{id}/run` | Ejecutar `argv` bajo guardas |
| GET/PUT | `/api/cases/{id}/board` | Blackboard |
| GET | `/api/cases/{id}/flows` | Historial HTTP |
| POST | `/api/flows/{id}/replay` | Repeater |
| POST | `/api/cases/{id}/intruder/plan` | Validar plan |
| POST | `/api/cases/{id}/intruder/run` | Ejecutar (requiere aprobación) |
| GET | `/api/intruder/{run}` | Estado y resultados |
| GET | `/api/geo/{layer}` | Features por bbox y zoom |
| GET | `/api/opencode/sessions` | Sesiones |
| POST | `/api/opencode/sessions` | Crear sesión |
| POST | `/api/opencode/sessions/{id}/messages` | Enviar mensaje |
| GET | `/api/events` | SSE normalizado |
| GET/PUT | `/api/settings` | TOML validado |
| GET | `/ca` | Certificado del proxy |

Todas exigen token, salvo `/healthz` y `/ca`. `Origin` y `Host` contra lista cerrada.

---

## 7. Fuentes de datos del globo

| Capa | Fuente | Acceso | Límite |
|---|---|---|---|
| `infra` | MaxMind GeoLite2 | Cuenta gratuita | Actualización periódica |
| `infra` | Shodan InternetDB | Gratis, sin clave | Puertos, CVEs, hostnames |
| `exposure` | Shodan API | Pago | Términos estrictos |
| `exposure` | Censys | Free tier | Límite de consultas |
| `air` | OpenSky | Registro gratuito | Tasa limitada |
| `air` | airplanes.live | Gratis | Cobertura variable |
| `sea` | AISStream.io | Gratis | WebSocket, por región |
| `space` | Celestrak (TLE) | Gratis | Propagación en cliente |
| `cables` | TeleGeography | Libre, no comercial | Atribución |
| `events` | GDELT | Gratis | Volumen alto |
| `events` | ACLED | Registro, no comercial | Uso académico |
| `events` | UCDP | Gratis | Mensual |
| `cameras` | Windy Webcams | Free tier | Solo públicas listadas |

**No implementado:** matrículas, seguimiento de vehículos, localización de personas.

---

## 8. Configuración (TOML)

```toml
[app]
name = "Kenosys"
port = 8766
open_browser = true

[opencode]
url = "http://127.0.0.1:49374"
master_session = "Kenosys"
session_per_case = true

[security]
bind = "127.0.0.1"
token_in_url = true
allowed_origins = ["http://127.0.0.1:8766"]

[network]
tor = "strict"              # strict | off
leak_check_on_start = true
isolate_circuits = true
bridges = []                # ["obfs4 ..."] si la red bloquea

[interceptor]
port = 8080
mode = "upstream"           # regular | transparent | upstream
upstream = "socks5://127.0.0.1:9050"

[interceptor.intruder]
max_rate = 4
max_requests = 500
delay_ms = 300
require_approval = true
stop_on = ["lockout", "status_429_burst", "identical_3"]

[history]
retention_days = 7
delete_on_exit = false
purge = ["session", "cache", "flows"]

[ui]
theme = "noir"
accent = "#9aa63a"
tabs = ["consola", "globo", "blackboard", "interceptor"]

[ui.globe]
engine = "cesium"
style = "satellite"

[modes.recon]
enabled = true
tools = ["nmap", "httpx"]

[modes.lab]
enabled = false
```

Un TOML inválido **no** se aplica: se muestra el error y se conserva el anterior.

---

## 9. Licencias

| Componente | Licencia | Obligación |
|---|---|---|
| ARTEX (referencia) | AGPL-3.0 | No copiar código, o asumir AGPL y publicar |
| Watson (referencia) | Proyecto propio | Sin restricción externa |
| mitmproxy | BSD-3 | Aviso |
| Excalidraw | MIT | Aviso |
| CesiumJS | Apache-2.0 | Aviso y cambios indicados |
| MapLibre GL | BSD-3 | Aviso |
| PostGIS / PostgreSQL | GPL-2 / PostgreSQL | Uso como servicio, sin contagio |
| TeleGeography | No comercial | Atribución |
| ACLED | No comercial | Registro y atribución |

---

## 10. Decisiones pendientes de implementación

1. `npm` o `pnpm` para el frontend (node 26 disponible).
2. Generador del cliente opencode: `openapi-typescript` (TS) + `datamodel-codegen` (Python).
3. ¿`arq` desde F2 o cola en memoria hasta que duela?
4. Caché de tiles en disco: `~/.kenosys/cache/tiles`.
5. Informe: Markdown primero, PDF con WeasyPrint o Playwright.
6. Persistencia de flujos: `mitmproxy.io` (formato propio) o JSON por flujo. Decidir por
   tamaño en disco antes de F4.
