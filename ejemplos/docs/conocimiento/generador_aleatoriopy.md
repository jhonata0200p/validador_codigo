_Fuente: `generador_aleatorio.py` · Actualizado: 2026-08-20T18:38:14Z_

# Documentación de Módulo - generador_aleatorio.py
Fecha: 2026-08-20T18:38:49Z

## Descripción
Este script genera archivos PDF con contenido aleatorio simulando currículums vitae (CVs) utilizando la librería `FPDF`.

## Análisis de Cambios
Se identificó una regresión crítica en la última línea del script. Un cambio incorrecto reemplazó la función built-in `print` por un término no definido `printa`.

### Impacto
- **Fallo en Runtime**: El script lanzará un error de tipo `NameError` al llegar al final de su ejecución.
- **Automatización**: Aunque los archivos PDF se generan correctamente, el código de salida (exit code) del script será distinto de cero, lo que puede romper pipelines de integración o scripts orquestadores.

### Corrección
Se restaura la función estándar `print` para garantizar que el mensaje de éxito se imprima en la consola sin interrupciones.
