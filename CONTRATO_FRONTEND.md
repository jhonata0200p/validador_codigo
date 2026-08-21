# Contrato API para el frontend

Base: `http://127.0.0.1:8000`

El panel consume **GET `/api/estado`**. El mismo JSON llega por **WebSocket `/ws`** cada vez que termina un análisis.

`qodo_configurado` significa que **Ollama** está respondiendo en `127.0.0.1:11434` (reemplazó a Qodo). Los nombres de campo no cambian para no romper el front.

---

## GET `/api/salud`

```json
{
  "ok": true,
  "gemini_configurado": true,
  "qodo_configurado": true,
  "modelo": "gemini-3.5-flash",
  "score_minimo": 7.0,
  "intervalo_periodico_seg": 300
}
```

---

## POST `/api/watch`

Body:

```json
{
  "ruta": "C:\\Users\\Jhonatan\\Desktop\\validador-codigo\\ejemplos",
  "modo": "local"
}
```

`modo`: `"local"` (Ctrl+S) o `"git"` (commit/push).

Respuesta: `{ "ok": true, "vigilando": "...", "modo": "local" }`

## POST `/api/stop`

Sin body. Deja de vigilar.

## POST `/api/analizar`

Fuerza el análisis de un archivo (ignora el hash).

```json
{
  "ruta_archivo": "C:\\Users\\Jhonatan\\Desktop\\validador-codigo\\ejemplos\\procesamiento_pagos.py",
  "origen_evento": "Manual"
}
```

Devuelve **un** `ItemHistorial` (mismo objeto que cada elemento de `historial_analisis`).

---

## GET `/api/estado` (JSON principal)

Esto es lo que hay que pintar.

### Si Ollama dice que está bien

`optimizacion_ia` y `sincronizacion_documentacion` van en `null`. `estado` = `"optimo"`.

### Si hay que mejorar (Gemini sí corrió)

Vienen refactor + markdown. `estado` = `"requiere_mejora"`.

### Si falló Gemini/Ollama de forma dura

`estado` = `"error"` y el detalle va en `mensaje`.

```json
{
  "metricas_generales": {
    "score_salud_global": 7.8,
    "total_archivos_analizados": 12,
    "alertas_qodo_activas": 3,
    "funciones_complejas": 2,
    "documentos_activos": 4,
    "ultima_actualizacion": "2026-08-20T14:40:00Z"
  },
  "historial_analisis": [
    {
      "id_analisis": "loc_1692353700_ab12cd",
      "origen_evento": "Guardado Local (Watchdog - Ctrl+S)",
      "fecha": "2026-08-20T14:40:00Z",
      "archivo": "procesamiento_pagos.py",
      "autor": "Jhonatan Miranda",
      "analisis_qodo": {
        "score_legibilidad": 5.5,
        "nivel_complejidad": "Alta",
        "lineas_totales": 145,
        "anidamientos_maximos": 4,
        "alertas_detectadas": [
          "Complejidad ciclomática superior al umbral permitido (>7).",
          "Nombres de variables ambiguos detectados (`val`)."
        ]
      },
      "optimizacion_ia": {
        "resumen_refactor": "Se simplificó el anidamiento con cláusulas de guarda.",
        "codigo_original": "def procesar_transaccion(data):\n    if data:\n        return True\n    return False",
        "codigo_sugerido": "def procesar_transaccion(datos_pago):\n    if not datos_pago:\n        return False\n    return True"
      },
      "sincronizacion_documentacion": {
        "modulo": "Módulo de Pagos y Transacciones",
        "texto_markdown_copiable": "### Módulo: Pagos\n**Última actualización:** 2026-08-20T14:40:00Z\n\n#### Resumen\n...",
        "ruta_guardada": "docs/conocimiento/modulo-de-pagos-y-transacciones.md"
      },
      "mensaje": "Qodo encontró falencias; Gemini generó sugerencias.",
      "estado": "requiere_mejora",
      "resumen_arquitectonico": "Cambia la validación previa al cobro."
    },
    {
      "id_analisis": "loc_1692353800_zz99",
      "origen_evento": "Guardado Local (Watchdog - Ctrl+S)",
      "fecha": "2026-08-20T14:41:00Z",
      "archivo": "codigo_limpio.py",
      "autor": "Jhonatan Miranda",
      "analisis_qodo": {
        "score_legibilidad": 9.2,
        "nivel_complejidad": "Baja",
        "lineas_totales": 12,
        "anidamientos_maximos": 1,
        "alertas_detectadas": []
      },
      "optimizacion_ia": null,
      "sincronizacion_documentacion": null,
      "mensaje": "Todo está bien. Qodo no encontró falencias; no se envió nada a Gemini.",
      "estado": "optimo",
      "resumen_arquitectonico": null
    }
  ],
  "funciones_complejas": [
    {
      "nombre": "generar_contenido_aleatorio",
      "archivo": "procesamiento_pagos.py",
      "complejidad": 8,
      "lineas": 40,
      "linea": 22,
      "compleja": true
    }
  ],
  "documentos": [
    {
      "nombre": "modulo-de-pagos-y-transacciones",
      "ruta": "docs/conocimiento/modulo-de-pagos-y-transacciones.md",
      "contenido": "# Módulo de Pagos\n\nTexto markdown completo de la guía..."
    }
  ],
  "changelog_arquitectura": "# Changelog de arquitectura\n\n## 2026-08-20T14:40:00Z · `procesamiento_pagos.py`\n\n...",
  "vigilando": "C:\\Users\\Jhonatan\\Desktop\\validador-codigo\\ejemplos",
  "modo": "local",
  "gemini_configurado": true,
  "qodo_configurado": true
}
```

### Campos que el frontend debería mostrar

| Bloque | Campos |
|---|---|
| Cabecera / salud | `vigilando`, `modo`, `qodo_configurado`, `gemini_configurado` |
| Métricas | `metricas_generales.*` |
| Funciones complejas | `funciones_complejas[]` (`nombre`, `archivo`, `complejidad`, `linea`, `compleja`) |
| Base de conocimiento | `documentos[]` (`nombre`, `ruta`, `contenido`) |
| Arquitectura | `changelog_arquitectura` (markdown string) |
| Historial | `historial_analisis[]` |

Por cada ítem del historial:

| Qué ver | Campo |
|---|---|
| Archivo, fecha, autor, origen | `archivo`, `fecha`, `autor`, `origen_evento` |
| Badge | `estado`: `optimo` \| `requiere_mejora` \| `error` |
| Score y forma | `analisis_qodo` |
| Texto corto | `mensaje` |
| Impacto del cambio | `resumen_arquitectonico` (puede ser `null`) |
| Diff visual de código | `optimizacion_ia` (puede ser `null`) |
| Guía copiable | `sincronizacion_documentacion` (puede ser `null`) |

`origen_evento` típicos: `Guardado Local (Watchdog - Ctrl+S)`, `Commit Git`, `Push Git`, `Análisis periódico`, `Manual`.

---

## WebSocket `/ws`

Al conectar, el servidor manda un JSON igual a `/api/estado`. Cada análisis nuevo manda otro. No hace falta polling si usas el socket.
