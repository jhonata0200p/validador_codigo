"""
Persistencia de la base de conocimiento del equipo.

Gemini (solo cuando Ollama encontró problemas o falló) escribe:
- docs/conocimiento/*.md  → guía por módulo
- docs/changelog-arquitectura.md
- docs/auditor-estado.json → historial y hashes para no repetir análisis

Estas rutas se ignoran en Watchdog para no entrar en un bucle
(guardar docs no debe disparar otro análisis).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DOCS_DIR = "docs"
CONOCIMIENTO_DIR = "conocimiento"
ESTADO_FILE = "auditor-estado.json"
CHANGELOG_FILE = "changelog-arquitectura.md"
INDICE_FILE = "indice.md"
SNAPSHOTS_DIR = "auditor-snapshots"


def carpeta_docs(proyecto: Path) -> Path:
    return proyecto / DOCS_DIR


def carpeta_conocimiento(proyecto: Path) -> Path:
    return carpeta_docs(proyecto) / CONOCIMIENTO_DIR


def ruta_estado(proyecto: Path) -> Path:
    return carpeta_docs(proyecto) / ESTADO_FILE


def ruta_changelog(proyecto: Path) -> Path:
    return carpeta_docs(proyecto) / CHANGELOG_FILE


def es_salida_auditor(path: Path) -> bool:
    partes = {p.lower() for p in path.parts}
    if DOCS_DIR in partes and CONOCIMIENTO_DIR in partes:
        return True
    if SNAPSHOTS_DIR in partes:
        return True
    if path.name in {ESTADO_FILE, CHANGELOG_FILE, INDICE_FILE}:
        return True
    return False


def _ruta_snapshot(proyecto: Path, archivo_rel: str) -> Path:
    return carpeta_docs(proyecto) / SNAPSHOTS_DIR / (slug(archivo_rel) + ".txt")


def leer_snapshot(proyecto: Path, archivo_rel: str) -> str | None:
    ruta = _ruta_snapshot(proyecto, archivo_rel)
    if not ruta.exists():
        return None
    return ruta.read_text(encoding="utf-8", errors="replace")


def guardar_snapshot(proyecto: Path, archivo_rel: str, codigo: str) -> None:
    ruta = _ruta_snapshot(proyecto, archivo_rel)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(codigo, encoding="utf-8")


def slug(texto: str) -> str:
    limpio = re.sub(r"[^\w\s-]", "", texto, flags=re.UNICODE).strip().lower()
    limpio = re.sub(r"[-\s]+", "-", limpio)
    return limpio[:80] or "modulo"


def cargar_estado(proyecto: Path) -> dict:
    ruta = ruta_estado(proyecto)
    if not ruta.exists():
        return {"hashes": {}, "historial": [], "funciones": {}}
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:
        return {"hashes": {}, "historial": [], "funciones": {}}


def guardar_estado(proyecto: Path, hashes: dict, historial: list, funciones: dict) -> None:
    carpeta_docs(proyecto).mkdir(parents=True, exist_ok=True)
    payload = {
        "hashes": hashes,
        "historial": historial[:80],
        "funciones": funciones,
    }
    ruta_estado(proyecto).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def escribir_modulo(proyecto: Path, modulo: str, markdown: str, archivo: str, fecha: str) -> str:
    dest = carpeta_conocimiento(proyecto)
    dest.mkdir(parents=True, exist_ok=True)
    nombre = slug(modulo or Path(archivo).stem) + ".md"
    ruta = dest / nombre
    encabezado = f"_Fuente: `{archivo}` · Actualizado: {fecha}_\n\n"
    cuerpo = markdown.strip()
    if not cuerpo.startswith("#"):
        cuerpo = f"# {modulo or archivo}\n\n{cuerpo}"
    ruta.write_text(encabezado + cuerpo + "\n", encoding="utf-8")
    _escribir_indice(proyecto)
    return str(ruta.relative_to(proyecto)).replace("\\", "/")


def prepend_changelog(proyecto: Path, fecha: str, archivo: str, resumen: str, impacto: str) -> None:
    carpeta_docs(proyecto).mkdir(parents=True, exist_ok=True)
    ruta = ruta_changelog(proyecto)
    bloque = (
        f"## {fecha} · `{archivo}`\n\n"
        f"{resumen.strip() or 'Cambio registrado.'}\n\n"
        f"**Impacto:** {impacto.strip() or 'Sin impacto descrito.'}\n\n"
        f"---\n\n"
    )
    titulo = "# Changelog de arquitectura\n\n"
    if ruta.exists():
        previo = ruta.read_text(encoding="utf-8")
        if previo.startswith("#"):
            resto = previo.split("\n", 1)[1].lstrip("\n")
            ruta.write_text(titulo + bloque + resto, encoding="utf-8")
        else:
            ruta.write_text(titulo + bloque + previo, encoding="utf-8")
    else:
        ruta.write_text(titulo + bloque, encoding="utf-8")


def leer_documentos(proyecto: Path) -> list[dict]:
    dest = carpeta_conocimiento(proyecto)
    if not dest.exists():
        return []
    docs = []
    for md in sorted(dest.glob("*.md")):
        if md.name == INDICE_FILE:
            continue
        texto = md.read_text(encoding="utf-8", errors="replace")
        docs.append(
            {
                "nombre": md.stem,
                "ruta": str(md.relative_to(proyecto)).replace("\\", "/"),
                "contenido": texto,
            }
        )
    return docs


def leer_changelog(proyecto: Path) -> str:
    ruta = ruta_changelog(proyecto)
    if not ruta.exists():
        return ""
    return ruta.read_text(encoding="utf-8", errors="replace")


def _escribir_indice(proyecto: Path) -> None:
    dest = carpeta_conocimiento(proyecto)
    lineas = ["# Índice de conocimiento\n", "Documentación generada de forma autónoma por el auditor.\n"]
    for md in sorted(dest.glob("*.md")):
        if md.name == INDICE_FILE:
            continue
        rel = md.relative_to(carpeta_docs(proyecto)).as_posix()
        lineas.append(f"- [{md.stem}]({rel})")
    (dest / INDICE_FILE).write_text("\n".join(lineas) + "\n", encoding="utf-8")
