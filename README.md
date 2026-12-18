# K3n0sys

**K3n0sys** es una interfaz de trabajo para **trabajo, investigación y ciberseguridad**: un laboratorio digital local que se lanza en el navegador como `localhost` (o en tu red privada) y te equipa con conexión a IA para trabajar junto a ti dentro de un mismo entorno operativo.

No es solo un chat ni solo un panel: es un banco de trabajo donde se mezclan consola con agente, mapa, pizarra de análisis e interceptor de tráfico, con trazabilidad por caso.

## Modos / pestañas de la interfaz

### Consola (Chat / Agente)
![Modo Consola](docs/screenshots/consola.png)
*Consola: chat operativo con la IA (OpenCode) para investigar, ejecutar tareas y dejar evidencia dentro del caso.*

### Globo (Mapa)
![Modo Globo](docs/screenshots/globo.png)
*Globo: vista geográfica para búsqueda y geolocalización de activos/objetivos (OSINT) sobre el contexto del caso.*

### Blackboard (Canvas)
![Modo Blackboard](docs/screenshots/blackboard.png)
*Blackboard: canvas/pizarra para pensar, conectar hallazgos y organizar la investigación visualmente.*

### Interceptor
![Modo Interceptor](docs/screenshots/interceptor.png)
*Interceptor: captura e inspección de tráfico HTTP(S) y campañas controladas desde la propia interfaz.*

## Qué es

K3n0sys reúne en una sola interfaz local:

- **Conexión con IA para trabajar junto a ti.** La consola se conecta a [OpenCode](https://opencode.ai/) como motor de agente: puedes pedir análisis, enumeración, resumen de hallazgos o apoyo operativo mientras el contexto queda asociado al caso.
- **Laboratorio digital en localhost.** Se ejecuta en tu máquina y se abre en el navegador. La API y la UI viven en el mismo servicio local.
- **Trabajo por casos.** Cada investigación se organiza en casos, con sesiones, evidencia y trazabilidad.
- **Mapa y geolocalización (OSINT).** El modo Globo permite resolver y visualizar objetivos/infraestructura en mapa para contexto geográfico. **En el futuro se añadirá SIGINT**, no solo OSINT.
- **Blackboard/Canvas.** Espacio visual para relacionar entidades, notas y hallazgos.
- **Interceptor.** Proxy/interceptor para observar y manipular tráfico durante pruebas autorizadas.
- **Herramientas de seguridad.** Diseñado para trabajar con el arsenal disponible en el sistema (incluyendo herramientas del ecosistema **BlackArch** cuando las tengas instaladas), integrando resultados en el flujo de trabajo.

## Cómo funciona

1. **Arranque local.** Kenosys levanta un servicio local (FastAPI + frontend web) y expone la interfaz en el navegador.
2. **Autenticación por token de sesión.** El acceso a la UI requiere el token de la sesión local.
3. **Casos.** Creas/abres un caso y trabajas dentro de su contexto (consola, mapa, blackboard, interceptor).
4. **Consola IA.** Los mensajes se envían al bridge de OpenCode (`opencode api`), que gestiona sesiones y respuestas del agente.
5. **Evidencia y geo.** Los hallazgos y entidades se pueden consultar y proyectar en el globo para geolocalización/OSINT.
6. **Interceptor/proxy.** El módulo interceptor captura flujos HTTP(S) para análisis dentro del laboratorio.

## Arquitectura (resumen)

- **Backend:** Python + FastAPI + SQLAlchemy.
- **Frontend:** React + Vite + TypeScript (UI tipo consola de operaciones).
- **Agente:** integración con OpenCode por CLI/API local.
- **Datos:** PostgreSQL (configurado por defecto) para casos/entidades/flujo.
- **Red/seguridad:** soporte para Tor, política de hosts, token de sesión, y módulos de proxy/interceptor.

## Requisitos

- Python 3.11+
- Node.js/npm (para compilar el frontend)
- PostgreSQL (configuración por defecto)
- [OpenCode](https://opencode.ai/) instalado y disponible en `PATH` (para la consola IA)
- Herramientas de seguridad según tu flujo (nmap, dig, curl, etc.; compatible con entornos tipo BlackArch)

## Instalación rápida (desarrollo)

```bash
# en la raíz del proyecto
python -m venv .venv
source .venv/bin/activate
pip install -e .

# compilar frontend
cd web
npm install
npm run build
cd ..

# iniciar
kenosys on
```

También puedes ejecutar la API en desarrollo:

```bash
uvicorn kenosys.app:app --host 127.0.0.1 --port 8766
```

> Nota: la configuración vive en `~/.config/kenosys/config.toml` y el runtime en `~/.local/state/kenosys/`. Revisa `src/kenosys/config.py` para ver valores por defecto.

## Uso responsable

K3n0sys está pensado para **laboratorios, investigación y pruebas autorizadas**. Úsalo solo sobre sistemas propios o con permiso explícito. La geolocalización/OSINT y las funciones de interceptación deben emplearse dentro de un marco legal y ético.

## Estado

Proyecto en desarrollo activo (versión inicial). Próximas líneas previstas:
- ampliación de capacidades de inteligencia (de OSINT hacia **SIGINT**);
- más módulos de análisis y correlación;
- mejoras de visualización y flujo operativo.

## Nombre

- **Producto:** Kenosys / K3n0sys
- **Repo:** `K3n0sys`
