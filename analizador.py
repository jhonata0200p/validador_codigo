"""
Análisis estático local (sin IA y sin tokens).

Para qué sirve
--------------
- Números del panel: líneas, anidamiento, complejidad ciclomática, funciones complejas.
- HASH del contenido: si no cambió el archivo, main.py no llama a Ollama ni a Gemini.
- Alertas de FORMA (except desnudo, nombres `val`/`tmp`, archivo largo).
  No detecta si un método existe (`outpute`) ni si borraste medio sistema:
  eso lo hace Ollama y, si hace falta, Gemini.

No es el revisor principal. El revisor principal es Ollama.
"""
from __future__ import annotations

import ast
import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

try:
    from radon.complexity import cc_visit
except ImportError:  # pragma: no cover
    cc_visit = None

NOMBRES_AMBIGUOS = {
    "data",
    "val",
    "temp",
    "tmp",
    "x",
    "y",
    "foo",
    "bar",
    "obj",
    "res",
    "temp_data",
}
UMBRAL_CC = 7
UMBRAL_ANIDAMIENTO = 4
UMBRAL_LINEAS = 200
UMBRAL_LINEAS_FUNCION = 60
UMBRAL_FUNCION_COMPLEJA = 7
EXTENSIONES_OK = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".cs", ".go"}


@dataclass
class FuncionInfo:
    nombre: str
    archivo: str
    complejidad: int
    lineas: int
    linea: int
    compleja: bool


@dataclass
class AnalisisEstatico:
    score_legibilidad: float
    nivel_complejidad: str
    lineas_totales: int
    anidamientos_maximos: int
    alertas_detectadas: list[str]
    parse_ok: bool = True
    error_analizador: str | None = None
    funciones: list[FuncionInfo] = field(default_factory=list)
    hash_contenido: str = ""

    def to_qodo_dict(self) -> dict:
        return {
            "score_legibilidad": self.score_legibilidad,
            "nivel_complejidad": self.nivel_complejidad,
            "lineas_totales": self.lineas_totales,
            "anidamientos_maximos": self.anidamientos_maximos,
            "alertas_detectadas": self.alertas_detectadas,
        }


def hash_codigo(codigo: str) -> str:
    return hashlib.sha256(codigo.encode("utf-8", errors="replace")).hexdigest()


def _anidamiento_maximo_ast(tree: ast.AST) -> int:
    max_d = 0

    def walk(nodo: ast.AST, profundidad: int = 0) -> None:
        nonlocal max_d
        max_d = max(max_d, profundidad)
        extra = 1 if isinstance(
            nodo,
            (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try),
        ) else 0
        for hijo in ast.iter_child_nodes(nodo):
            walk(hijo, profundidad + extra)

    walk(tree)
    return max_d


def _anidamiento_por_indentacion(codigo: str) -> int:
    max_n = 0
    for linea in codigo.splitlines():
        if not linea.strip():
            continue
        espacios = len(linea) - len(linea.lstrip(" \t"))
        indent = linea[:espacios]
        niveles = indent.count("\t") + (indent.count(" ") // 4)
        max_n = max(max_n, niveles)
    return max_n


def _complejidad_maxima(codigo: str) -> int:
    if not cc_visit:
        return 0
    try:
        bloques = cc_visit(codigo)
        return max((b.complexity for b in bloques), default=0)
    except Exception:
        return 0


def extraer_funciones(codigo: str, archivo: str) -> list[FuncionInfo]:
    resultado: list[FuncionInfo] = []
    if not cc_visit:
        return resultado
    try:
        for bloque in cc_visit(codigo):
            clase = getattr(bloque, "classname", None)
            nombre = f"{clase}.{bloque.name}" if clase else bloque.name
            inicio = getattr(bloque, "lineno", 0) or 0
            fin = getattr(bloque, "endline", inicio) or inicio
            lineas = max(1, fin - inicio + 1)
            cc = int(bloque.complexity)
            resultado.append(
                FuncionInfo(
                    nombre=nombre,
                    archivo=archivo,
                    complejidad=cc,
                    lineas=lineas,
                    linea=inicio,
                    compleja=cc >= UMBRAL_FUNCION_COMPLEJA,
                )
            )
    except Exception:
        return resultado
    resultado.sort(key=lambda f: f.complejidad, reverse=True)
    return resultado


class _Inspector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.alertas: list[str] = []
        self.nombres_malos: set[str] = set()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        lineas = (node.end_lineno or node.lineno) - node.lineno + 1
        if lineas > UMBRAL_LINEAS_FUNCION:
            self.alertas.append(
                f"La función `{node.name}` es muy larga ({lineas} líneas)."
            )
        for arg in node.args.args:
            if arg.arg in NOMBRES_AMBIGUOS:
                self.nombres_malos.add(arg.arg)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store) and node.id in NOMBRES_AMBIGUOS:
            self.nombres_malos.add(node.id)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self.alertas.append("Hay un `except:` desnudo (traga cualquier error).")
        if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            self.alertas.append("Hay un `except` que solo hace `pass`.")
        self.generic_visit(node)


def _calcular_score(cc: int, anidamiento: int, lineas: int, n_alertas: int, parse_ok: bool) -> float:
    score = 10.0
    score -= min(4.0, max(0, cc - 5) * 0.6)
    score -= min(3.0, max(0, anidamiento - 2) * 0.8)
    score -= min(2.0, max(0, lineas - 120) / 80.0)
    score -= min(2.0, n_alertas * 0.4)
    if not parse_ok:
        score = min(score, 3.0)
    return round(max(1.0, min(10.0, score)), 1)


def _nivel(cc: int, anidamiento: int) -> str:
    if cc <= 5 and anidamiento <= 2:
        return "Baja"
    if cc <= 10:
        return "Media"
    return "Alta"


def analizar_codigo(codigo: str, nombre: str = "archivo.py") -> AnalisisEstatico:
    lineas_totales = len(codigo.splitlines())
    es_python = nombre.endswith(".py")
    alertas: list[str] = []
    parse_ok = True
    error = None
    tree = None
    funciones: list[FuncionInfo] = []

    if es_python:
        try:
            tree = ast.parse(codigo)
        except SyntaxError as exc:
            parse_ok = False
            error = f"{exc.msg} (línea {exc.lineno})"
            alertas.append(f"No se pudo parsear el archivo: {error}.")
        except Exception as exc:  # pragma: no cover
            parse_ok = False
            error = str(exc)
            alertas.append(f"El analizador falló: {error}.")
        if parse_ok:
            funciones = extraer_funciones(codigo, nombre)

    anidamiento = _anidamiento_maximo_ast(tree) if tree else _anidamiento_por_indentacion(codigo)
    cc = _complejidad_maxima(codigo) if es_python and parse_ok else 0

    if tree:
        inspector = _Inspector()
        inspector.visit(tree)
        alertas.extend(inspector.alertas)
        if inspector.nombres_malos:
            nombres = ", ".join(f"`{n}`" for n in sorted(inspector.nombres_malos))
            alertas.append(f"Nombres de variables ambiguos detectados ({nombres}).")

    if cc > UMBRAL_CC:
        alertas.append(
            f"Complejidad ciclomática superior al umbral permitido (>{UMBRAL_CC})."
        )
    if anidamiento >= UMBRAL_ANIDAMIENTO:
        alertas.append(
            f"Anidamiento máximo elevado ({anidamiento} niveles). "
            "Conviene usar cláusulas de guarda."
        )
    if lineas_totales > UMBRAL_LINEAS:
        alertas.append("El archivo es demasiado largo; conviene dividirlo en módulos.")
    if not codigo.strip():
        alertas.append("Archivo vacío o sin código útil.")
        parse_ok = False

    score = _calcular_score(cc, anidamiento, lineas_totales, len(alertas), parse_ok)
    return AnalisisEstatico(
        score_legibilidad=score,
        nivel_complejidad=_nivel(cc, anidamiento),
        lineas_totales=lineas_totales,
        anidamientos_maximos=anidamiento,
        alertas_detectadas=list(dict.fromkeys(alertas)),
        parse_ok=parse_ok,
        error_analizador=error,
        funciones=funciones,
        hash_contenido=hash_codigo(codigo),
    )


def analizar_archivo(ruta: str | Path) -> AnalisisEstatico:
    path = Path(ruta)
    try:
        codigo = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return AnalisisEstatico(
            score_legibilidad=1.0,
            nivel_complejidad="Alta",
            lineas_totales=0,
            anidamientos_maximos=0,
            alertas_detectadas=[f"No se pudo leer el archivo: {exc}"],
            parse_ok=False,
            error_analizador=str(exc),
            hash_contenido="",
        )
    return analizar_codigo(codigo, path.name)


def hay_problemas_calidad(analisis: AnalisisEstatico, umbral: float = 7.0) -> bool:
    if not analisis.parse_ok or analisis.error_analizador:
        return True
    if analisis.score_legibilidad < umbral:
        return True
    if analisis.alertas_detectadas:
        return True
    return False


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Uso: python analizador.py <archivo>")
        raise SystemExit(1)
    resultado = analizar_archivo(sys.argv[1])
    print(json.dumps(asdict(resultado), indent=2, ensure_ascii=False))
    print("Problemas de calidad:", hay_problemas_calidad(resultado))
