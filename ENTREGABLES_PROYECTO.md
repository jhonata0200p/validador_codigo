# Entregables del proyecto

**Sistema:** auditor de calidad de código y sincronizador autónomo de documentación  
**Entorno:** aplicación web local (Windows) · FastAPI · Qodo · Gemini `gemini-3.5-flash`  
**Problema operativo:** cada guardado o commit puede dejar código ilegible, bugs de forma y documentación desfasada; un revisor humano no escala a Ctrl+S.

Este documento cubre los cinco entregables de arquitectura, riesgos, DoD, eficiencia y validación, alineados con el código en `main.py`, `analizador.py`, `diff_contexto.py`, `qodo_cliente.py`, `conocimiento.py` y `frontend/`.

---

## 1. Diagrama de arquitectura de solución

Tres capas colaboran. La **App** no analiza: orquesta y muestra. La **Automatización** decide *cuándo* entra un archivo. La **IA** decide *si el cambio está bien* y, solo si hace falta, genera refactor y docs.

```text
┌─────────────────────────────────────────────────────────────────┐
│ CAPA APP                                                        │
│  Panel (HTML/JS)  ←── WebSocket /ws + GET /api/estado           │
│  FastAPI (main.py)  POST /watch /stop /analizar                 │
└──────────────┬──────────────────────────────────────────────────┘
               │ encola ruta + origen
┌──────────────▼──────────────────────────────────────────────────┐
│ CAPA AUTOMATIZACIÓN                                             │
│  Watchdog (Ctrl+S) │ Git HEAD/@{u} │ Timer ~5 min │ Manual      │
│  Debounce 1.2 s → cola de 1 worker → hash SHA-256               │
│  Si hash igual → STOP (0 tokens)                                │
└──────────────┬──────────────────────────────────────────────────┘
               │ archivo cambió
┌──────────────▼──────────────────────────────────────────────────┐
│ CAPA INTELIGENCIA (híbrida: local + nube)                       │
│  1. analizador.py   local, sin tokens (métricas, funciones)     │
│  2. diff_contexto.py recorte: diff + funciones afectadas        │
│  3. Qodo (nube)     primer revisor sobre el recorte             │
│  4. Gemini (nube)   SOLO si Qodo falla, hay alertas o          │
│                     score < SCORE_MINIMO, o el archivo no parsea│
│  5. conocimiento.py docs/conocimiento + changelog + snapshots   │
└─────────────────────────────────────────────────────────────────┘
```

### Flujo de un evento

```mermaid
flowchart TD
  U[Desarrollador] --> P[Panel]
  P -->|POST /api/watch| API[FastAPI]
  W[Watchdog / Git / Timer / Manual] --> Q[Cola 1 worker]
  API --> W
  Q --> A[analizador.py hash + métricas]
  A -->|hash igual| S[Sin IA]
  A -->|hash distinto| D[diff_contexto.py recorte]
  D --> QD[Qodo]
  QD -->|score alto y 0 alertas| OK[estado optimo]
  QD -->|problemas o caída| GM[Gemini]
  GM --> DOC[docs/ + changelog]
  OK --> WS[WebSocket]
  DOC --> WS
  WS --> P
```

### Contratos entre capas

| De | A | Qué viaja |
|---|---|---|
| Automatización → App | ruta absoluta + `origen_evento` | No viaja el código todavía |
| App → analizador | contenido del archivo | Métricas + hash |
| App → Qodo/Gemini | recorte (`MAX_PAYLOAD` 7000 chars) | Diff + funciones tocadas, no el repo |
| IA → App | JSON tipado (`ItemHistorial`) | `optimo` / `requiere_mejora` / `error` |
| App → Panel | `EstadoFrontend` | Métricas, historial, docs, changelog |
| Gemini → Disco | markdown | `docs/conocimiento/*.md` |

La automatización **nunca** llama a Qodo desde el hilo de Watchdog. Solo encola. El worker asyncio hace el trabajo lento.

---

## 2. Matriz de riesgos técnicos y mitigación

| ID | Riesgo | Capa | Prob. | Impacto | Contención implementada | Residual |
|---|---|---|---|---|---|---|
| R1 | Latencia acumulada Qodo + Gemini en serie | IA | Alta | Medio | Cola de 1 worker; hash evita repetición; Gemini no corre si Qodo aprueba; panel no se bloquea (WS asíncrono) | El análisis puede tardar varios segundos; un segundo Ctrl+S en <1.2 s se pierde por debounce |
| R2 | Costo de tokens (archivo entero / repo) | IA | Alta | Alto | Diff + funciones afectadas; archivo nuevo recortado a 4000 chars; reescritura >55% solo manda zonas; hash = 0 llamadas | Primera vez de un archivo grande aún consume recorte; si Qodo falla, Gemini igual gasta |
| R3 | Alucinaciones (refactor inventado, docs falsas) | IA | Media | Alto | Qodo primero; Gemini recibe alertas de Qodo como contexto; `codigo_original` / `codigo_sugerido` son fragmentos, no se aplican solos al disco; el humano copia/decide | Gemini puede documentar mal un cambio; no hay verificación automática del refactor contra tests |
| R4 | Caída de Qodo (key, red, créditos) | IA | Alta | Medio | `revision.ok == False` → Gemini analiza el **mismo recorte**; el panel muestra el error en `mensaje` | Sin ambas keys el sistema no completa `requiere_mejora`; queda `error` |
| R5 | Caída de Gemini | IA | Media | Alto | Ítem con `estado=error` y mensaje; se persiste el intento; Qodo ya dejó score/alertas en el historial | No hay cola de reintentos ni segundo modelo |
| R6 | Bucle Watchdog al escribir `docs/` | Auto | Alta | Alto | `es_salida_auditor()` ignora `docs/conocimiento`, snapshots, changelog y `auditor-estado.json` | Un `.md` fuera de esas rutas sí dispararía análisis |
| R7 | Spam de eventos Windows (varios `modified` por un Ctrl+S) | Auto | Alta | Medio | Debounce 1.2 s por `ruta+origen`; filtro de directorios y extensiones | El segundo save rápido no se analiza |
| R8 | Worker ocupado: eventos se acumulan | Auto | Media | Medio | Cola asyncio; un worker evita saturar la API | Latencia en ráfaga de archivos |
| R9 | `uvicorn --reload` reescribe y re-dispara el watcher | App | Media | Medio | README: arrancar **sin** `--reload` si se vigila la misma carpeta | Error de operación, no de código |
| R10 | Claves en `.env` / fugas | App | Media | Alto | Keys solo en `.env` (no en el front); CORS abierto porque es localhost | No hay auth; no es un servicio expuesto a Internet |
| R11 | Archivo no parsea y Qodo “aprueba” | IA | Baja | Alto | `parse_roto` fuerza Gemini aunque Qodo no se queje | Depende de que Gemini sí responda |
| R12 | Docs desactualizadas si Qodo dice que está bien | Ops | Media | Medio | Decisión de producto: no gastar Gemini ni reescribir docs si el cambio está limpio | Un cambio semántico “limpio” no genera guía nueva |

**Prioridad de contención:** R2 y R4 (costo + fallback) son el diseño central. R3 se mitiga con revisión humana del diff sugerido, no con auto-apply.

---

## 3. Definición de hecho (DoD) y criterios de aceptación

Ámbito de “producción” de este proyecto: **herramienta local operativa para el equipo de desarrollo**, no un SaaS multi-tenant. El DoD valida demo estable + contrato de API, no despliegue en la nube.

### 3.1 DoD técnico

- [x] Servidor FastAPI en `127.0.0.1:8000` sirve el panel y `/api/*`.
- [x] `GET /api/salud` reporta si Qodo y Gemini tienen key.
- [x] `POST /api/watch` acepta `local` (Watchdog) y `git` (commit/push).
- [x] `POST /api/stop` detiene watchers y persiste estado.
- [x] `POST /api/analizar` fuerza análisis ignorando hash.
- [x] Hash SHA-256: archivo sin cambios no llama a Qodo ni Gemini.
- [x] El payload a las IAs es recorte (diff + funciones), no el repositorio.
- [x] Qodo es el primer revisor; Gemini es condicional.
- [x] Si Qodo aprueba: `estado=optimo` y `optimizacion_ia` / `sincronizacion_documentacion` son `null`.
- [x] Si Gemini corre: escribe `docs/conocimiento/` y prepend al changelog.
- [x] Watchdog no reanaliza su propia salida en `docs/`.
- [x] WebSocket `/ws` emite el mismo JSON que `GET /api/estado`.
- [x] Historial persistido en `docs/auditor-estado.json` (máx. 80 ítems).
- [x] Frontend pinta métricas, funciones complejas, docs, changelog e historial.
- [ ] Suite automática de tests (pytest) — **no está**; la validación es por casos manuales (sección 5).
- [ ] Autenticación / exposición pública — **fuera de alcance**.

### 3.2 Criterios de aceptación funcionales

| ID | Criterio | Cómo se prueba | Resultado esperado |
|---|---|---|---|
| CA-01 | Vigilar carpeta local | Panel → ruta `ejemplos` → modo local → Vigilar | Badge “Vigilando · local” |
| CA-02 | Evento Ctrl+S | Guardar un `.py` de la carpeta | Aparece ítem con origen `Guardado Local (Watchdog - Ctrl+S)` |
| CA-03 | No gastar IA si no cambió | Guardar el mismo archivo sin editar (o hash igual) | No hay ítem nuevo |
| CA-04 | Código limpio | Archivo corto, nombres claros, CC baja, Qodo score ≥ 7 y 0 alertas | `estado=optimo`; sin bloques de refactor/docs |
| CA-05 | Código con falencias | `ejemplos/procesamiento_pagos.py` (método `outputooa`, función larga) | `requiere_mejora` o alertas; Gemini puede sugerir código y markdown |
| CA-06 | Fallback Qodo | Quitar o invalidar `QODO_API_KEY` y analizar | Gemini corre sobre el recorte; mensaje indica que Qodo no respondió |
| CA-07 | Sin Gemini | Quitar `GEMINI_API_KEY` con Qodo en alerta | `estado=error` y mensaje visible; la app no se cae |
| CA-08 | Git | Modo git en un repo con `.git`; commit de un `.py` | Origen `Commit Git` |
| CA-09 | Docs autónomas | Tras un `requiere_mejora` | Existe `docs/conocimiento/*.md` y entrada en changelog |
| CA-10 | Contrato front | `GET /api/estado` | Cumple campos de `CONTRATO_FRONTEND.md` |
| CA-11 | Extensión ignorada | Guardar un `.txt` | No entra al historial |
| CA-12 | Panel en vivo | Dejar `/ws` abierto y guardar | El historial se actualiza sin recargar |

### 3.3 Listo para entrega cuando

1. Los CA-01 a CA-06 y CA-09 a CA-12 pasan en una demo en vivo.
2. `.env` tiene las keys (o se demuestra el fallback).
3. El compañero del frontend puede consumir `/api/estado` sin adivinar campos.

---

## 4. Análisis de eficiencia y elección tecnológica

### 4.1 ¿IA local o en la nube?

Se eligió un **híbrido**, no “todo nube” ni “todo local”.

| Pieza | Dónde | Por qué |
|---|---|---|
| Métricas, hash, funciones, AST | **Local** (`analizador.py` + radon) | Cero tokens, milisegundos, funciona offline, no alucina números |
| Review semántico (métodos inventados, prácticas) | **Nube: Qodo** | El enunciado pide un revisor de verdad; un script no detecta `pdf.outputooa` |
| Refactor + markdown de módulo | **Nube: Gemini 3.5 Flash** | JSON schema nativo, barato vs Pro, español, solo se paga si Qodo no aprueba |
| LLM local (Ollama/Llama) | **No** | Requiere GPU/RAM, latencia alta en laptop, peor JSON estructurado, el curso pide Gemini |

**Justificación:** mandar cada Ctrl+S a Gemini sería caro e inútil (la mayoría de saves son typo o formato). El analizador local filtra “¿cambió?”. Qodo filtra “¿está bien?”. Gemini solo escribe artefactos caros cuando hay valor.

Flash vs Pro: el payload ya está recortado; se prioriza latencia y costo. El umbral `SCORE_MINIMO=7.0` es la palanca de gasto.

### 4.2 Gestión de datos y contexto

No se indexa el repo ni se hace RAG. El contexto es **el cambio**.

```text
snapshot anterior (docs/auditor-snapshots/)
        vs
contenido actual
        → unified diff (n=2)
        → funciones/clases cuyo rango de líneas solapa el hunk
        → tope 7000 caracteres
```

| Dato | Dónde | Para qué |
|---|---|---|
| Hash por archivo | RAM + `auditor-estado.json` | Idempotencia |
| Snapshot del código | `docs/auditor-snapshots/` | Diff de la siguiente vez |
| Historial | mismo JSON, 80 ítems | Panel y métricas |
| Guías | `docs/conocimiento/*.md` | Base de conocimiento del equipo |
| Changelog | `docs/changelog-arquitectura.md` | Impacto de diseño |

**Qué no se envía a la nube:** el repositorio completo, `.venv`, `.git`, secretos del `.env`, ni las docs recién escritas (se ignoran en Watchdog).

**Privacidad:** las IAs sí ven el recorte del código fuente vigilado. Es una herramienta de escritorio para el propio proyecto, no un proxy de código ajeno.

### 4.3 Eficiencia operativa (números de diseño)

| Palanca | Valor en código | Efecto |
|---|---|---|
| Skip por hash | SHA-256 | 0 llamadas IA |
| Recorte archivo nuevo | 4000 chars | Evita pegar novelas |
| Payload máx. | 7000 chars | Tope duro a Qodo/Gemini |
| Umbral reescritura | 55% líneas | Diff inútil → solo zonas |
| Score mínimo | 7.0 | Gemini no entra en “suficientemente bien” |
| Debounce | 1.2 s | Menos dobles cobros por un save |
| Worker | 1 | No dispara N requests en paralelo |
| Barrido periódico | 300 s | Cubre archivos tocados fuera del watcher |

---

## 5. Informe de validación y métricas de impacto

### 5.1 Problema operativo planteado

Sin el sistema, el equipo:

- guarda código con complejidad alta y nombres ambiguos sin enterarse;
- deja métodos rotos (`outputooa` en el ejemplo) hasta que alguien ejecuta;
- actualiza docs a mano o no las actualiza.

El sistema debe **detectar el cambio, clasificarlo y, si hay falencias, dejar rastro útil** (alerta + refactor sugerido + guía markdown) sin reescribir el archivo por su cuenta.

### 5.2 Casos de prueba reales

Caso ancla: `ejemplos/procesamiento_pagos.py` (código de generación de CVs con FPDF). Defectos observables sin IA:

- llamada `pdf.outputooa(...)` — método inexistente;
- `generar_contenido_aleatorio` con ramificaciones (CC alta, candidata a “función compleja”);
- script de tope de archivo, no modular.

| Caso | Entrada | Automatización | Capa local | Capa IA | Impacto observable |
|---|---|---|---|---|---|
| P1 Código sucio | Guardar `procesamiento_pagos.py` | Watchdog encola | Hash nuevo, CC, alertas de forma | Qodo debería alertar o bajar score; Gemini documenta módulo y puede sugerir `output` | Historial `requiere_mejora`; aparece doc en `docs/conocimiento/` |
| P2 Idempotencia | Segundo Ctrl+S sin editar | Debounce + hash | Hash igual | 0 llamadas | No hay ítem duplicado; no hay costo |
| P3 Diff corto | Cambiar una línea (p. ej. el `print`) | Watchdog | Hash distinto | Payload es diff, no las 70 líneas enteras | En logs/recorte se ve `modo=diff` |
| P4 Óptimo | Archivo corto y limpio (crear `hola.py` con una función simple y score Qodo alto) | Manual o save | Métricas bajas | Gemini **no** corre | `estado=optimo`, campos de refactor `null` |
| P5 Fallback | `QODO_API_KEY` vacía + P1 | Igual | Igual | `revision.ok=false` → Gemini | Mensaje: Qodo no respondió; igual hay análisis |
| P6 Extensión | Guardar `notas.txt` | Evento llega | Filtro `EXTENSIONES_OK` | Nada | Historial intacto |
| P7 Docs loop | Gemini escribe un `.md` | Watchdog vería el write | `es_salida_auditor` | No reentra | No hay tormenta de análisis |
| P8 Panel | WS abierto durante P1 | — | — | — | UI se actualiza sola |

### 5.3 Métricas de impacto (cómo medir en la demo)

No hay Prometheus; las métricas salen de `metricas_generales` y del historial.

| Métrica | Fuente | Cómo demuestra impacto |
|---|---|---|
| `score_salud_global` | Promedio de scores del historial | Tendencia de calidad de lo analizado |
| `alertas_qodo_activas` | Suma de alertas (últimos 20 ítems) | Volumen de falencias detectadas |
| `funciones_complejas` | radon CC ≥ 7 | Deuda de complejidad visible |
| `documentos_activos` | `docs/conocimiento/*.md` | Docs que antes no existían |
| Ratio Gemini/Qodo | Contar ítems `optimo` vs `requiere_mejora` | Eficiencia: cuántas veces se evitó Gemini |
| Tiempo percibido | Reloj entre Ctrl+S y el ítem en el panel | Aceptable si < ~30 s con red |

**Éxito de la demo (mínimo):** P1 produce un ítem con alertas o refactor; P2 no cobra de nuevo; P4 o un archivo limpio muestra “todo bien” sin markdown inventado; el panel refleja P1 por WebSocket.

### 5.4 Limitaciones honestas de la validación

- Qodo y Gemini son servicios externos: el resultado exacto del texto varía.
- No hay tests unitarios automatizados en el repo.
- El debounce puede ocultar un segundo save legítimo.
- El sistema **sugiere** código; no lo aplica. El impacto es de visibilidad y documentación, no de corrección automática.

### 5.5 Conclusión

La arquitectura (App + Automatización + IA híbrida) resuelve el problema operativo **en el momento del cambio**: el desarrollador no tiene que acordarse de revisar ni de documentar. El costo se contiene porque la nube solo ve un recorte y Gemini solo entra cuando Qodo (o el parseo) dice que hay problema. Eso es el impacto medible: menos tokens, más señales en el historial, y una base `docs/` que antes era cero.
