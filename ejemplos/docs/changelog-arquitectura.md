# Changelog de arquitectura

## 2026-08-20T18:38:14Z · `generador_aleatorio.py`

Se revierte un cambio de sintaxis erróneo en la salida estándar de consola. No existen cambios estructurales en la API del generador.

**Impacto:** Provoca una interrupción de ejecución (NameError) al finalizar el proceso de generación de PDFs, afectando la integración continua y el flujo del usuario.

---

## 2026-08-20T18:35:35Z · `generador_aleatorio.py`

Se removió la acoplación directa de la función generadora a la variable global de entorno `carpeta`. Ahora, la ruta se construye utilizando el parámetro parametrizado `directorio_destino` que por defecto mantiene el comportamiento original. Adicionalmente, se cambió la concatenación manual de rutas por `os.path.join` garantizando compatibilidad multiplataforma (Windows/Unix).

**Impacto:** Mínimo. Para los consumidores del script que ejecutan el bucle por defecto, no hay cambios drásticos. Sin embargo, ahora es posible reutilizar la función importándola desde otros módulos sin requerir variables globales definidas en el espacio de nombres principal.

---

## 2026-08-20T17:14:07Z · `procesamiento_pagos.py`

Ajuste de diseño a nivel operacional eliminando llamadas a métodos inexistentes en la API de FPDF y tipos primitivos de cadenas. Adicionalmente, se introduce un enfoque defensivo en el consumo del módulo random.

**Impacto:** La ejecución del script pasa de fallar instantáneamente por errores de tipo AttributeError / NameError a completarse exitosamente generando los 5 archivos PDF configurados sin alterar la API de cara al usuario.

---

