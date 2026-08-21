"""
Auditor de calidad de código y sincronizador de documentación.

Flujo completo (de principio a fin)
-----------------------------------
1. El frontend pide vigilar una carpeta (Ctrl+S) o un repo git (commit/push).
2. Watchdog / git / un timer periódico encolan el archivo que cambió.
3. analizador.py mide forma (líneas, complejidad, funciones) y calcula un HASH.
   - Si el hash es igual al anterior → no se gasta Ollama ni Gemini.
4. qodo_cliente.py llama a Ollama (local) sobre el DIFF y las funciones afectadas.
   - Score alto y sin alertas → el panel dice "todo está bien" y NO se llama a Gemini.
   - Score bajo o alertas → se pasa ese mismo recorte a Gemini.
   - Si Ollama falla (servicio apagado) → Gemini analiza el recorte, no el repo.
5. Gemini (solo en 4.b o 4.c) arma el JSON del frontend, el refactor y escribe docs/.

El campo JSON `analisis_qodo` mezcla métricas locales + score/alertas de Ollama
para no romper el contrato del frontend.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from analizador import (
    AnalisisEstatico,
    EXTENSIONES_OK,
    FuncionInfo,
    analizar_codigo,
)
from conocimiento import (
    cargar_estado,
    es_salida_auditor,
    guardar_estado,
    guardar_snapshot,
    leer_changelog,
    leer_documentos,
    leer_snapshot,
    prepend_changelog,
    escribir_modulo,
)
from diff_contexto import armar_contexto_ia
from qodo_cliente import qodo_listo, revisar_con_qodo

load_dotenv()

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
IGNORAR = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".idea",
    ".vscode",
    ".cursor",
}

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
SCORE_MINIMO = float(os.getenv("SCORE_MINIMO", "7.0"))  # umbral de Ollama para disparar Gemini
AUTOR_DEFAULT = os.getenv("AUTOR_DEFAULT", "Jhonatan Miranda")
INTERVALO_PERIODICO = int(os.getenv("INTERVALO_PERIODICO_SEG", "300"))


def ahora_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class WatchRequest(BaseModel):
    ruta: str
    modo: Literal["local", "git"] = "local"


class AnalizarRequest(BaseModel):
    ruta_archivo: str
    origen_evento: str = "Manual"


class AnalisisQodo(BaseModel):
    score_legibilidad: float
    nivel_complejidad: str
    lineas_totales: int
    anidamientos_maximos: int
    alertas_detectadas: list[str]


class OptimizacionIA(BaseModel):
    resumen_refactor: str
    codigo_original: str
    codigo_sugerido: str


class SincronizacionDoc(BaseModel):
    modulo: str
    texto_markdown_copiable: str
    ruta_guardada: str | None = None


class FuncionVista(BaseModel):
    nombre: str
    archivo: str
    complejidad: int
    lineas: int
    linea: int
    compleja: bool


class DocumentoVista(BaseModel):
    nombre: str
    ruta: str
    contenido: str


class ItemHistorial(BaseModel):
    id_analisis: str
    origen_evento: str
    fecha: str
    archivo: str
    autor: str
    analisis_qodo: AnalisisQodo
    optimizacion_ia: OptimizacionIA | None = None
    sincronizacion_documentacion: SincronizacionDoc | None = None
    mensaje: str | None = None
    estado: Literal["optimo", "requiere_mejora", "error"] = "optimo"
    resumen_arquitectonico: str | None = None


class MetricasGenerales(BaseModel):
    score_salud_global: float
    total_archivos_analizados: int
    alertas_qodo_activas: int
    funciones_complejas: int
    documentos_activos: int
    ultima_actualizacion: str


class EstadoFrontend(BaseModel):
    metricas_generales: MetricasGenerales
    historial_analisis: list[ItemHistorial]
    funciones_complejas: list[FuncionVista]
    documentos: list[DocumentoVista]
    changelog_arquitectura: str
    vigilando: str | None = None
    modo: str | None = None
    gemini_configurado: bool = False
    qodo_configurado: bool = False


class GeminiOut(BaseModel):
    resumen_refactor: str = Field(default="", description="Refactor o 'sin cambios de forma'")
    codigo_original: str = Field(default="", description="Fragmento original si hay corrección")
    codigo_sugerido: str = Field(default="", description="Corrección sugerida")
    modulo: str = Field(description="Nombre del módulo")
    texto_markdown_copiable: str = Field(description="Documentación markdown del módulo")
    resumen_arquitectonico: str = Field(description="Qué cambió a nivel de diseño/API")
    impacto: str = Field(description="Impacto para consumidores del código")
    problemas_detectados: list[str] = Field(
        default_factory=list,
        description="Bugs, métodos inexistentes, errores semánticos",
    )


class AppRuntime:
    def __init__(self) -> None:
        self.historial: list[ItemHistorial] = []
        self.archivos_vistos: set[str] = set()
        self.hashes: dict[str, str] = {}
        self.funciones: dict[str, list[dict]] = {}
        self.lock = threading.Lock()
        self.observer: Observer | None = None
        self.proyecto: Path | None = None
        self.modo = "local"
        self.git_stop = threading.Event()
        self.cola: asyncio.Queue | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.sockets: set[WebSocket] = set()
        self.debounce: dict[str, float] = {}
        self.ultimo_head = ""
        self.ultimo_upstream = ""
        self.periodico_task: asyncio.Task | None = None


rt = AppRuntime()
app = FastAPI(title="Auditor de calidad de código")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


def gemini_listo() -> bool:
    return bool(GEMINI_API_KEY) and GEMINI_API_KEY not in {"pega_aqui_tu_clave", "tu_clave"}


def cliente_gemini():
    from google import genai

    return genai.Client(api_key=GEMINI_API_KEY)


def debe_ignorar(path: Path) -> bool:
    if es_salida_auditor(path):
        return True
    return any(parte in IGNORAR for parte in path.parts)


def rel_path(path: Path) -> str:
    if rt.proyecto and (path == rt.proyecto or rt.proyecto in path.parents):
        return str(path.relative_to(rt.proyecto)).replace("\\", "/")
    return str(path).replace("\\", "/")


def git_cmd(repo: Path, *args: str) -> str:
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def autor_actual() -> str:
    if rt.proyecto and (rt.proyecto / ".git").exists():
        nombre = git_cmd(rt.proyecto, "config", "user.name")
        if nombre:
            return nombre
        ultimo = git_cmd(rt.proyecto, "log", "-1", "--format=%an")
        if ultimo:
            return ultimo
    return AUTOR_DEFAULT


def persistir() -> None:
    if not rt.proyecto:
        return
    with rt.lock:
        guardar_estado(
            rt.proyecto,
            dict(rt.hashes),
            [i.model_dump() for i in rt.historial],
            dict(rt.funciones),
        )


def cargar_desde_disco(proyecto: Path) -> None:
    data = cargar_estado(proyecto)
    rt.hashes = dict(data.get("hashes") or {})
    rt.funciones = dict(data.get("funciones") or {})
    items = []
    for raw in data.get("historial") or []:
        try:
            items.append(ItemHistorial.model_validate(raw))
        except Exception:
            continue
    rt.historial = items
    rt.archivos_vistos = {i.archivo for i in items}


def funciones_planas() -> list[FuncionVista]:
    with rt.lock:
        filas = []
        for lista in rt.funciones.values():
            for f in lista:
                filas.append(FuncionVista.model_validate(f))
    filas.sort(key=lambda x: x.complejidad, reverse=True)
    return filas


def armar_estado() -> EstadoFrontend:
    with rt.lock:
        items = list(rt.historial)
        vistos = set(rt.archivos_vistos)
        vigilando = str(rt.proyecto) if rt.proyecto else None
        modo = rt.modo if rt.proyecto else None
        proyecto = rt.proyecto
    funcs = funciones_planas()
    docs = [DocumentoVista.model_validate(d) for d in (leer_documentos(proyecto) if proyecto else [])]
    changelog = leer_changelog(proyecto) if proyecto else ""
    scores = [i.analisis_qodo.score_legibilidad for i in items]
    alertas = sum(len(i.analisis_qodo.alertas_detectadas) for i in items[:20])
    complejas = sum(1 for f in funcs if f.compleja)
    return EstadoFrontend(
        metricas_generales=MetricasGenerales(
            score_salud_global=round(sum(scores) / len(scores), 1) if scores else 10.0,
            total_archivos_analizados=len(vistos) or len({i.archivo for i in items}),
            alertas_qodo_activas=alertas,
            funciones_complejas=complejas,
            documentos_activos=len(docs),
            ultima_actualizacion=items[0].fecha if items else ahora_iso(),
        ),
        historial_analisis=items,
        funciones_complejas=funcs,
        documentos=docs,
        changelog_arquitectura=changelog,
        vigilando=vigilando,
        modo=modo,
        gemini_configurado=gemini_listo(),
        qodo_configurado=qodo_listo(),
    )


async def avisar_front() -> None:
    payload = armar_estado().model_dump()
    muertos: list[WebSocket] = []
    for ws in list(rt.sockets):
        try:
            await ws.send_json(payload)
        except Exception:
            muertos.append(ws)
    for ws in muertos:
        rt.sockets.discard(ws)


def llamar_gemini(
    contexto: str,
    archivo: str,
    analisis: AnalisisQodo,
    qodo_fallo: bool,
    alertas_qodo: list[str],
) -> GeminiOut:
    """Gemini solo entra si Ollama vio problemas o si Ollama no pudo responder.
    Recibe el mismo recorte (diff + funciones), no el archivo completo."""
    from google.genai import types

    if not gemini_listo():
        raise RuntimeError("Falta GEMINI_API_KEY en el archivo .env")

    if qodo_fallo:
        contexto_ia = (
            "Ollama falló o no está disponible. Revisa el DIFF y el código afectado "
            "(no el archivo entero ni el repositorio)."
        )
    else:
        contexto_ia = (
            f"Ollama ya revisó este cambio. Score={analisis.score_legibilidad}. "
            f"Alertas de Ollama: {alertas_qodo or analisis.alertas_detectadas}. "
            "Profundiza solo sobre el cambio y documenta el impacto."
        )
    fecha = ahora_iso()
    prompt = f"""Eres auditor de código y sincronizador de documentación técnica.
{contexto_ia}
Archivo: {archivo}

Documenta el impacto de ESTE cambio (qué APIs/funciones toca).
Si hay corrección, llena codigo_original y codigo_sugerido con el fragmento afectado.

Devuelve JSON con: resumen_refactor, codigo_original, codigo_sugerido, modulo,
texto_markdown_copiable (markdown en español, fecha {fecha}), resumen_arquitectonico,
impacto, problemas_detectados (lista).

{contexto}
"""
    client = cliente_gemini()
    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=GeminiOut,
        ),
    )
    if resp.parsed and isinstance(resp.parsed, GeminiOut):
        return resp.parsed
    if resp.text:
        return GeminiOut.model_validate_json(resp.text)
    raise RuntimeError("Gemini no devolvió JSON")


def guardar_funciones(rel: str, funciones: list[FuncionInfo]) -> None:
    rt.funciones[rel] = [
        {
            "nombre": f.nombre,
            "archivo": rel,
            "complejidad": f.complejidad,
            "lineas": f.lineas,
            "linea": f.linea,
            "compleja": f.compleja,
        }
        for f in funciones
    ]


async def procesar(path: Path, origen: str, forzar: bool = False) -> ItemHistorial | None:
    """Orquesta script local → Ollama → (opcional) Gemini y persiste el historial."""
    if not path.is_file() or path.suffix.lower() not in EXTENSIONES_OK or debe_ignorar(path):
        return None
    try:
        codigo = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    # 1) Métricas locales (gratis). El hash evita repetir Ollama/Gemini si no cambió nada.
    try:
        estatico = analizar_codigo(codigo, path.name)
    except Exception as exc:
        estatico = AnalisisEstatico(
            score_legibilidad=3.0,
            nivel_complejidad="Alta",
            lineas_totales=len(codigo.splitlines()),
            anidamientos_maximos=0,
            alertas_detectadas=[f"El analizador local falló: {exc}"],
            parse_ok=False,
            error_analizador=str(exc),
        )
    rel = rel_path(path)
    if not forzar and origen != "Manual" and rt.hashes.get(rel) == estatico.hash_contenido:
        return None

    destino_docs = rt.proyecto or path.parent
    anterior = leer_snapshot(destino_docs, rel)
    recorte = armar_contexto_ia(anterior, codigo, rel)
    if not recorte.texto.strip():
        if forzar or origen == "Manual":
            recorte = armar_contexto_ia(None, codigo, rel)
        else:
            rt.hashes[rel] = estatico.hash_contenido
            guardar_snapshot(destino_docs, rel, codigo)
            return None

    qodo_block = AnalisisQodo(**estatico.to_qodo_dict())
    item = ItemHistorial(
        id_analisis=f"loc_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        origen_evento=origen,
        fecha=ahora_iso(),
        archivo=rel,
        autor=autor_actual(),
        analisis_qodo=qodo_block,
        estado="optimo",
    )
    guardar_funciones(rel, estatico.funciones)

    # 2) Ollama ve solo el diff + funciones afectadas.
    revision = await revisar_con_qodo(recorte.texto, rel, path.parent)
    if revision.ok:
        if revision.score is not None:
            qodo_block.score_legibilidad = revision.score
        if revision.alertas:
            qodo_block.alertas_detectadas = list(
                dict.fromkeys(qodo_block.alertas_detectadas + revision.alertas)
            )
        item.analisis_qodo = qodo_block

    parse_roto = not estatico.parse_ok or bool(estatico.error_analizador)
    qodo_dice_mal = bool(revision.alertas) or (
        revision.score is not None and revision.score < SCORE_MINIMO
    )
    # Un archivo que ni parsea no se da por bueno aunque Ollama no se queje.
    necesita_gemini = (not revision.ok) or qodo_dice_mal or parse_roto

    if not necesita_gemini:
        item.estado = "optimo"
        item.mensaje = "Todo está bien. Ollama no encontró falencias; no se envió nada a Gemini."
    else:
        try:
            gem = await asyncio.to_thread(
                llamar_gemini,
                recorte.texto,
                rel,
                qodo_block,
                not revision.ok,
                revision.alertas,
            )
            problemas = gem.problemas_detectados or []
            if gem.codigo_sugerido.strip():
                item.optimizacion_ia = OptimizacionIA(
                    resumen_refactor=gem.resumen_refactor,
                    codigo_original=gem.codigo_original,
                    codigo_sugerido=gem.codigo_sugerido,
                )
            destino = rt.proyecto or path.parent
            ruta_md = escribir_modulo(
                destino, gem.modulo, gem.texto_markdown_copiable, rel, item.fecha
            )
            prepend_changelog(
                destino, item.fecha, rel, gem.resumen_arquitectonico, gem.impacto
            )
            item.sincronizacion_documentacion = SincronizacionDoc(
                modulo=gem.modulo,
                texto_markdown_copiable=gem.texto_markdown_copiable,
                ruta_guardada=ruta_md,
            )
            item.resumen_arquitectonico = gem.resumen_arquitectonico
            item.estado = "requiere_mejora"
            partes = []
            if not revision.ok:
                partes.append(
                    f"Ollama no respondió ({revision.error}). Gemini analizó el recorte."
                )
            if revision.alertas:
                partes.extend(revision.alertas)
            if problemas:
                partes.extend(problemas)
            item.mensaje = "; ".join(partes) if partes else None
        except Exception as exc:
            item.estado = "error"
            extra = f" Ollama: {revision.error}." if not revision.ok and revision.error else ""
            item.mensaje = f"Gemini no pudo completar el análisis: {exc}.{extra}"

    rt.hashes[rel] = estatico.hash_contenido
    guardar_snapshot(destino_docs, rel, codigo)
    with rt.lock:
        rt.archivos_vistos.add(rel)
        rt.historial.insert(0, item)
        del rt.historial[80:]
    persistir()
    await avisar_front()
    return item


async def trabajador() -> None:
    assert rt.cola is not None
    while True:
        path, origen, forzar = await rt.cola.get()
        try:
            await procesar(Path(path), origen, forzar=forzar)
        except Exception:
            pass
        finally:
            rt.cola.task_done()


def encolar(path: Path, origen: str, forzar: bool = False) -> None:
    if not rt.loop or not rt.cola:
        return
    now = time.time()
    clave = f"{path}|{origen}"
    if now - rt.debounce.get(clave, 0) < 1.2:
        return
    rt.debounce[clave] = now
    rt.loop.call_soon_threadsafe(rt.cola.put_nowait, (str(path), origen, forzar))


def iter_fuentes(raiz: Path):
    for path in raiz.rglob("*"):
        if path.is_file() and path.suffix.lower() in EXTENSIONES_OK and not debe_ignorar(path):
            yield path


async def bucle_periodico() -> None:
    while True:
        await asyncio.sleep(max(30, INTERVALO_PERIODICO))
        if not rt.proyecto:
            continue
        for path in iter_fuentes(rt.proyecto):
            encolar(path, "Análisis periódico")


class Handler(FileSystemEventHandler):
    """Ctrl+S en disco = on_modified. No mira la tecla, mira que el archivo se escribió."""
    def on_modified(self, event):  # noqa: N802
        if event.is_directory:
            return
        path = Path(getattr(event, "src_path", ""))
        if rt.modo != "local" or ".git" in path.parts or es_salida_auditor(path):
            return
        encolar(path, "Guardado Local (Watchdog - Ctrl+S)")

    def on_created(self, event):  # noqa: N802
        self.on_modified(event)


def archivos_commit(repo: Path) -> list[Path]:
    salida = git_cmd(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD")
    return [repo / linea for linea in salida.splitlines() if linea.strip()]


def archivos_push(repo: Path, sha_antes: str, sha_despues: str) -> list[Path]:
    if not sha_antes or not sha_despues:
        return archivos_commit(repo)
    salida = git_cmd(repo, "diff", "--name-only", sha_antes, sha_despues)
    return [repo / linea for linea in salida.splitlines() if linea.strip()]


def git_loop(repo: Path) -> None:
    rt.ultimo_head = git_cmd(repo, "rev-parse", "HEAD")
    rt.ultimo_upstream = git_cmd(repo, "rev-parse", "@{u}")
    while not rt.git_stop.is_set():
        head = git_cmd(repo, "rev-parse", "HEAD")
        upstream = git_cmd(repo, "rev-parse", "@{u}")
        if head and head != rt.ultimo_head:
            rt.ultimo_head = head
            for path in archivos_commit(repo):
                encolar(path, "Commit Git", forzar=True)
        if upstream and upstream != rt.ultimo_upstream:
            anterior = rt.ultimo_upstream
            rt.ultimo_upstream = upstream
            if upstream == head:
                for path in archivos_push(repo, anterior, upstream):
                    encolar(path, "Push Git", forzar=True)
        rt.git_stop.wait(1.8)


def detener_watchers() -> None:
    rt.git_stop.set()
    if rt.observer:
        rt.observer.stop()
        rt.observer.join(timeout=3)
        rt.observer = None
    rt.git_stop.clear()


@app.on_event("startup")
async def al_iniciar() -> None:
    rt.loop = asyncio.get_running_loop()
    rt.cola = asyncio.Queue()
    asyncio.create_task(trabajador())
    rt.periodico_task = asyncio.create_task(bucle_periodico())


@app.on_event("shutdown")
def al_cerrar() -> None:
    detener_watchers()
    if rt.periodico_task:
        rt.periodico_task.cancel()


@app.get("/")
async def inicio():
    return FileResponse(FRONTEND / "index.html")


@app.get("/api/salud")
async def salud():
    return {
        "ok": True,
        "gemini_configurado": gemini_listo(),
        "qodo_configurado": qodo_listo(),
        "modelo": GEMINI_MODEL,
        "score_minimo": SCORE_MINIMO,
        "intervalo_periodico_seg": INTERVALO_PERIODICO,
    }


@app.get("/api/estado", response_model=EstadoFrontend)
async def estado():
    return armar_estado()


def _dialogo_carpeta() -> str:
    import tkinter as tk
    from tkinter import filedialog

    inicial = rt.proyecto or (Path.home() / "Desktop")
    if not Path(inicial).is_dir():
        inicial = Path.home()
    root = tk.Tk()
    root.withdraw()
    root.wm_attributes("-topmost", True)
    elegido = filedialog.askdirectory(
        parent=root,
        title="Carpeta a vigilar",
        initialdir=str(inicial),
    )
    root.destroy()
    return str(Path(elegido).resolve()) if elegido else ""


@app.post("/api/elegir-carpeta")
async def elegir_carpeta():
    try:
        elegido = await asyncio.to_thread(_dialogo_carpeta)
    except Exception as exc:
        raise HTTPException(500, f"No se pudo abrir el explorador: {exc}") from exc
    return {"ok": True, "ruta": elegido or None}


@app.post("/api/watch")
async def watch(req: WatchRequest):
    ruta = Path(req.ruta).expanduser().resolve()
    if not ruta.is_dir():
        raise HTTPException(400, "La ruta no es una carpeta existente.")
    if req.modo == "git" and not (ruta / ".git").exists():
        raise HTTPException(400, "Esa carpeta no es un repositorio git.")
    detener_watchers()
    rt.proyecto = ruta
    rt.modo = req.modo
    cargar_desde_disco(ruta)
    if req.modo == "local":
        rt.observer = Observer()
        rt.observer.schedule(Handler(), str(ruta), recursive=True)
        rt.observer.start()
    else:
        threading.Thread(target=git_loop, args=(ruta,), daemon=True).start()
    await avisar_front()
    return {"ok": True, "vigilando": str(ruta), "modo": req.modo}


@app.post("/api/stop")
async def stop():
    detener_watchers()
    persistir()
    rt.proyecto = None
    await avisar_front()
    return {"ok": True}


@app.post("/api/analizar", response_model=ItemHistorial)
async def analizar_manual(req: AnalizarRequest):
    path = Path(req.ruta_archivo).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(400, "El archivo no existe.")
    item = await procesar(path, req.origen_evento, forzar=True)
    if not item:
        raise HTTPException(400, "El archivo no es analizable (extensión o carpeta ignorada).")
    return item


@app.websocket("/ws")
async def websocket_estado(ws: WebSocket):
    await ws.accept()
    rt.sockets.add(ws)
    try:
        await ws.send_json(armar_estado().model_dump())
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        rt.sockets.discard(ws)
