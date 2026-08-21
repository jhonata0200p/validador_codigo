"""
Cliente de Ollama: primer revisor con IA local.

Cómo encaja en la app
---------------------
1. El script local (analizador.py) solo mide forma: líneas, anidamiento, complejidad, hash.
2. Si el archivo CAMBIÓ, se llama a Ollama para un review de verdad
   (bugs, métodos inventados, sintaxis rota, malas prácticas).
3. Si Ollama da score alto y cero alertas → el panel dice "todo está bien" y NO se llama a Gemini.
4. Si Ollama encuentra falencias o su score es bajo → Gemini genera el JSON, el refactor y las docs.
5. Si Ollama falla (servicio apagado, modelo faltante) → Gemini analiza el mismo recorte (diff).

A Ollama y Gemini se les manda el DIFF + las funciones afectadas, no el archivo entero.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _host() -> str:
    return os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").strip().rstrip("/")


def _modelo() -> str:
    return os.getenv("OLLAMA_MODEL", "llama3.2:3b").strip() or "llama3.2:3b"

_listo_cache: tuple[float, bool] = (0.0, False)


@dataclass
class ResultadoQodo:
    """Resultado normalizado para que main.py no dependa del formato crudo de Ollama."""

    ok: bool
    score: float | None = None
    alertas: list[str] = field(default_factory=list)
    error: str | None = None
    texto: str = ""


def _get_json(url: str, timeout: float) -> dict:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def ollama_listo() -> bool:
    """True si el daemon de Ollama responde. El JSON del front sigue usando qodo_configurado."""
    global _listo_cache
    ahora = time.time()
    ts, valor = _listo_cache
    if ahora - ts < 5:
        return valor
    try:
        _get_json(f"{_host()}/api/tags", timeout=1.5)
        _listo_cache = (ahora, True)
        return True
    except Exception:
        _listo_cache = (ahora, False)
        return False


qodo_listo = ollama_listo


def _extraer_json(texto: str) -> dict | None:
    if not texto:
        return None
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", texto, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _alertas_desde(data: dict) -> list[str]:
    crudas = data.get("alertas_detectadas") or data.get("issues") or data.get("alertas") or []
    if isinstance(crudas, str):
        return [crudas] if crudas.strip() else []
    if not isinstance(crudas, list):
        return []
    return [str(a).strip() for a in crudas if str(a).strip()]


def _llamar_ollama(prompt: str) -> str:
    payload = {
        "model": _modelo(),
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
    }
    data = _post_json(f"{_host()}/api/chat", payload, timeout=180)
    mensaje = data.get("message") or {}
    return str(mensaje.get("content") or "")


async def revisar_con_qodo(contexto: str, archivo: str, carpeta_archivo: Path) -> ResultadoQodo:
    """Pide a Ollama un JSON. `contexto` ya trae solo el diff y lo afectado."""
    if not ollama_listo():
        return ResultadoQodo(
            ok=False,
            error=f"Ollama no responde en {_host()}. Arranca `ollama serve`.",
        )

    prompt = f"""Eres un revisor de código. Te mando SOLO el cambio (diff) y las
funciones afectadas, no el archivo entero. No leas otros archivos del disco.

Busca errores reales, sintaxis inválida, métodos que no existen y malas prácticas
en ESE cambio.

Devuelve SOLO un JSON:
- score_legibilidad: 0 a 10
- alertas_detectadas: lista de strings (vacía si el cambio está bien)

Archivo: {archivo}

{contexto}
"""
    try:
        texto = await asyncio.to_thread(_llamar_ollama, prompt)
        data = _extraer_json(texto)
        if not data:
            alerta = texto.strip()[:500] or "Ollama no devolvió JSON estructurado."
            return ResultadoQodo(ok=True, score=5.0, alertas=[alerta], texto=texto)
        score = data.get("score_legibilidad", data.get("score"))
        try:
            score_n = float(score) if score is not None else None
        except (TypeError, ValueError):
            score_n = None
        return ResultadoQodo(
            ok=True,
            score=score_n,
            alertas=_alertas_desde(data),
            texto=texto,
        )
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")[:300]
        return ResultadoQodo(ok=False, error=f"Ollama HTTP {exc.code}: {detalle or exc.reason}")
    except Exception as exc:
        return ResultadoQodo(ok=False, error=str(exc))
