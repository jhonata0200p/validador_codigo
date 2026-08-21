"""
Arma el texto que se manda a Ollama/Gemini: DIFF + funciones afectadas.

Objetivo: no gastar tokens reenviando un archivo de 200 líneas si solo
cambiaron 8. La primera vez (no hay versión anterior) se manda un recorte
del archivo, no un novelón.
"""
from __future__ import annotations

import ast
import difflib
from dataclasses import dataclass

MAX_PAYLOAD = 7000
MAX_ARCHIVO_NUEVO = 4000
UMBRAL_REESCRITURA = 0.55  # si cambia más de la mitad, el diff ya no ahorra


@dataclass
class ContextoIA:
    texto: str
    modo: str  # "diff" | "nuevo" | "reescritura"
    lineas_cambiadas: int


def _hunks_lineas_nuevas(diff: str) -> list[tuple[int, int]]:
    """Rangos (inicio, fin) en el archivo NUEVO tocados por el diff."""
    rangos: list[tuple[int, int]] = []
    for linea in diff.splitlines():
        if not linea.startswith("@@"):
            continue
        try:
            parte_nueva = linea.split("+", 1)[1].split("@@", 1)[0].strip()
            if "," in parte_nueva:
                inicio_s, count_s = parte_nueva.split(",", 1)
                inicio, count = int(inicio_s), int(count_s)
            else:
                inicio, count = int(parte_nueva), 1
            if count <= 0:
                continue
            rangos.append((inicio, inicio + count - 1))
        except (IndexError, ValueError):
            continue
    return rangos


def _se_solapan(a1: int, a2: int, b1: int, b2: int) -> bool:
    return a1 <= b2 and b1 <= a2


def _bloques_python(codigo: str, rangos: list[tuple[int, int]]) -> str:
    try:
        tree = ast.parse(codigo)
    except SyntaxError:
        return ""
    trozos: list[str] = []
    lineas = codigo.splitlines()
    for nodo in ast.walk(tree):
        if not isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        ini = getattr(nodo, "lineno", 0) or 0
        fin = getattr(nodo, "end_lineno", ini) or ini
        if any(_se_solapan(ini, fin, a, b) for a, b in rangos):
            cuerpo = "\n".join(lineas[ini - 1 : fin])
            tipo = "clase" if isinstance(nodo, ast.ClassDef) else "función"
            trozos.append(f"# {tipo} {nodo.name} (líneas {ini}-{fin})\n{cuerpo}")
    return "\n\n".join(trozos)


def _recorte_alrededor(codigo: str, rangos: list[tuple[int, int]], margen: int = 12) -> str:
    lineas = codigo.splitlines()
    if not lineas:
        return ""
    if not rangos:
        return "\n".join(lineas[:80])
    ini = max(1, min(a for a, _ in rangos) - margen)
    fin = min(len(lineas), max(b for _, b in rangos) + margen)
    return "\n".join(lineas[ini - 1 : fin])


def _recortar(texto: str, tope: int) -> str:
    if len(texto) <= tope:
        return texto
    return texto[:tope] + "\n\n…[recortado para ahorrar tokens]"


def armar_contexto_ia(anterior: str | None, actual: str, archivo: str) -> ContextoIA:
    """Devuelve el payload corto para las IAs."""
    if not anterior:
        cuerpo = _recortar(actual, MAX_ARCHIVO_NUEVO)
        texto = (
            f"Archivo NUEVO (no hay versión previa): `{archivo}`\n"
            "Revisa este recorte; no es necesario el repo entero.\n\n"
            f"```\n{cuerpo}\n```"
        )
        return ContextoIA(texto=texto, modo="nuevo", lineas_cambiadas=len(actual.splitlines()))

    viejas = anterior.splitlines()
    nuevas = actual.splitlines()
    diff_lineas = list(
        difflib.unified_diff(
            viejas,
            nuevas,
            fromfile=f"a/{archivo}",
            tofile=f"b/{archivo}",
            lineterm="",
            n=2,
        )
    )
    diff = "\n".join(diff_lineas)
    cambiadas = sum(1 for ln in diff_lineas if ln.startswith("+") and not ln.startswith("+++"))
    total = max(len(nuevas), 1)
    rangos = _hunks_lineas_nuevas(diff)

    if not diff.strip():
        return ContextoIA(texto="", modo="diff", lineas_cambiadas=0)

    if cambiadas / total >= UMBRAL_REESCRITURA and len(actual) > MAX_ARCHIVO_NUEVO:
        bloques = _bloques_python(actual, rangos) or _recorte_alrededor(actual, rangos)
        texto = (
            f"Reescritura amplia en `{archivo}` ({cambiadas} líneas nuevas).\n"
            "Solo se envían las zonas afectadas.\n\n"
            f"```\n{_recortar(bloques, MAX_PAYLOAD)}\n```"
        )
        return ContextoIA(texto=texto, modo="reescritura", lineas_cambiadas=cambiadas)

    bloques = _bloques_python(actual, rangos)
    if not bloques:
        bloques = _recorte_alrededor(actual, rangos)

    texto = (
        f"Analiza SOLO este cambio en `{archivo}`. No revises el resto del archivo ni el repo.\n\n"
        f"## Diff\n```diff\n{_recortar(diff, 3500)}\n```\n\n"
        f"## Código afectado (función/clase o entorno)\n```\n{_recortar(bloques, 3000)}\n```\n"
    )
    return ContextoIA(texto=_recortar(texto, MAX_PAYLOAD), modo="diff", lineas_cambiadas=cambiadas)
