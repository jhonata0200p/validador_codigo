# Auditor de calidad + sincronizador de docs (Ollama + Gemini)

## Cómo funciona

```text
Ctrl+S / commit / push / cada 5 min
    → script local: métricas + hash
         hash igual     → no se gasta nada
         hash distinto  → se arma DIFF + funciones afectadas (no el archivo entero)
                         → Ollama (local, llama3.2:3b) revisa ese recorte
              Ollama OK (score alto, sin alertas) → frontend: "todo está bien"
              Ollama ve problemas                 → Gemini: JSON, refactor, docs/ (mismo recorte)
              Ollama falla (servicio apagado)     → Gemini analiza el recorte, no el repo
```

| Pieza | Archivo | Rol |
|---|---|---|
| Métricas y hash | `analizador.py` | Forma y “¿cambió?”. No es el revisor. |
| Diff y contexto | `diff_contexto.py` | Solo lo que cambió + funciones tocadas. |
| Review IA local | `qodo_cliente.py` | Primer análisis con Ollama sobre el recorte. |
| JSON + docs | `main.py` + Gemini | Solo si Ollama falla o encuentra falencias. |
| Disco | `conocimiento.py` | `docs/conocimiento/`, changelog, historial. |
| Panel | `frontend/` | Consume `/api/estado`. |

## Instalar

```powershell
cd $env:USERPROFILE\Desktop\validador-codigo
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Ollama tiene que estar instalado y el modelo bajado:

```powershell
ollama serve
ollama pull llama3.2:3b
```

## Claves en `.env`

```env
GEMINI_API_KEY=tu_clave_google
GEMINI_MODEL=gemini-3.5-flash
OLLAMA_HOST=http://127.0.0.1:11434
OLLAMA_MODEL=llama3.2:3b
SCORE_MINIMO=7.0
INTERVALO_PERIODICO_SEG=300
```

Si Ollama no está corriendo, el sistema usa el fallback: Gemini revisa el recorte.

## Arrancar

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn main:app --host 127.0.0.1 --port 8000
```

Abre [http://127.0.0.1:8000](http://127.0.0.1:8000), vigila una carpeta y guarda un `.py`.
El badge debe decir **Ollama listo**.
