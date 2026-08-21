/* Panel: pinta /api/estado. Ollama revisa primero; Gemini solo si hay falencias o Ollama falló. */
const $ = (id) => document.getElementById(id);

const ruta = $("ruta");
const modo = $("modo");
const badgeGemini = $("badge-gemini");
const badgeQodo = $("badge-qodo");
const badgeWatch = $("badge-watch");
const alertaConfig = $("alerta-config");
const historialEl = $("historial");

ruta.value = localStorage.getItem("ruta") || "C:\\Users\\Jhonatan\\Desktop\\validador-codigo\\ejemplos";

let firmaListas = "";

function pintarEstado(data) {
  const m = data.metricas_generales || {};
  $("m-score").textContent = m.score_salud_global ?? "—";
  $("m-archivos").textContent = m.total_archivos_analizados ?? 0;
  $("m-alertas").textContent = m.alertas_qodo_activas ?? 0;
  $("m-funciones").textContent = m.funciones_complejas ?? 0;
  $("m-docs").textContent = m.documentos_activos ?? 0;
  $("m-fecha").textContent = m.ultima_actualizacion || "—";

  if (data.qodo_configurado) {
    badgeQodo.textContent = "Ollama listo";
    badgeQodo.className = "badge ok";
  } else {
    badgeQodo.textContent = "Ollama no disponible";
    badgeQodo.className = "badge warn";
  }

  if (data.gemini_configurado) {
    badgeGemini.textContent = "Gemini listo";
    badgeGemini.className = "badge ok";
  } else {
    badgeGemini.textContent = "Gemini no configurado";
    badgeGemini.className = "badge warn";
  }

  const faltan = [];
  if (!data.qodo_configurado) faltan.push("Ollama (`ollama serve`)");
  if (!data.gemini_configurado) faltan.push("GEMINI_API_KEY");
  if (faltan.length) {
    alertaConfig.classList.remove("hidden");
    alertaConfig.textContent =
      "Falta: " + faltan.join(" y ") + ". Sin Ollama, Gemini revisa el recorte. Reinicia el servidor si cambiaste el .env.";
  } else {
    alertaConfig.classList.add("hidden");
  }

  if (data.vigilando) {
    badgeWatch.textContent = `Vigilando · ${data.modo || "local"}`;
    badgeWatch.className = "badge ok";
    if (!ruta.value) ruta.value = data.vigilando;
  } else {
    badgeWatch.textContent = "Sin vigilar";
    badgeWatch.className = "badge";
  }

  const firma = JSON.stringify({
    h: (data.historial_analisis || []).map((i) => i.id_analisis),
    d: (data.documentos || []).map((x) => x.ruta),
    f: (data.funciones_complejas || []).length,
    c: (data.changelog_arquitectura || "").length,
  });
  if (firma === firmaListas) return;
  firmaListas = firma;
  pintarListas(data);
}

function pintarListas(data) {
  const abiertos = new Set(
    [...document.querySelectorAll("details.fold[open]")].map((el) => el.getAttribute("data-fold"))
  );

  pintarFunciones(data.funciones_complejas || []);
  pintarDocs(data.documentos || [], abiertos);
  const log = data.changelog_arquitectura || "Sin changelog todavía.";
  $("changelog").textContent = recortar(log, 900);

  const items = data.historial_analisis || [];
  const visibles = items.slice(0, 8);
  $("count-hist").textContent =
    items.length > 8 ? `${items.length} eventos (mostrando 8)` : `${items.length} evento${items.length === 1 ? "" : "s"}`;
  if (!items.length) {
    historialEl.innerHTML =
      '<p class="empty">Aún no hay análisis. Elige una carpeta y guarda un archivo.</p>';
    return;
  }
  historialEl.innerHTML = visibles.map(tarjeta).join("");
  historialEl.querySelectorAll("details.fold").forEach((el) => {
    if (abiertos.has(el.getAttribute("data-fold"))) el.open = true;
  });
  historialEl.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const id = btn.getAttribute("data-copy");
      const item = visibles.find((x) => x.id_analisis === id);
      const md = item?.sincronizacion_documentacion?.texto_markdown_copiable || "";
      await navigator.clipboard.writeText(md);
      btn.textContent = "Copiado";
      setTimeout(() => {
        btn.textContent = "Copiar";
      }, 1200);
    });
  });
}

function recortar(texto, max) {
  const t = String(texto || "");
  if (t.length <= max) return t;
  return t.slice(0, max) + "…";
}

function bloquePlegable(id, etiqueta, contenido) {
  if (!contenido) return "";
  return `<details class="fold" data-fold="${escapeHtml(id)}"><summary>${escapeHtml(
    etiqueta
  )}</summary>${contenido}</details>`;
}

function pintarFunciones(lista) {
  $("count-fn").textContent = `${lista.filter((f) => f.compleja).length} complejas`;
  const caja = $("funciones");
  if (!lista.length) {
    caja.innerHTML = '<p class="empty">Aún no hay funciones medidas.</p>';
    return;
  }
  caja.innerHTML = lista
    .slice(0, 10)
    .map(
      (f) => `<div class="fn-row">
        <div>
          <strong class="${f.compleja ? "hot" : ""}">${escapeHtml(f.nombre)}</strong>
          <p class="meta">${escapeHtml(f.archivo)}:${f.linea}</p>
        </div>
        <span>CC ${f.complejidad} · ${f.lineas} líneas</span>
      </div>`
    )
    .join("");
}

function pintarDocs(docs, abiertos) {
  $("count-docs").textContent = `${docs.length} docs`;
  const caja = $("documentos");
  if (!docs.length) {
    caja.innerHTML = '<p class="empty">Las guías aparecerán en docs/conocimiento/.</p>';
    return;
  }
  caja.innerHTML = docs
    .slice(0, 6)
    .map(
      (d) => `<article class="item">
        <strong>${escapeHtml(d.nombre)}</strong>
        <p class="meta">${escapeHtml(d.ruta)}</p>
        ${bloquePlegable("Ver guía " + d.nombre, "Ver guía", `<pre>${escapeHtml(recortar(d.contenido, 800))}</pre>`)}
      </article>`
    )
    .join("");
  caja.querySelectorAll("details.fold").forEach((el) => {
    if (abiertos && abiertos.has(el.getAttribute("data-fold"))) el.open = true;
  });
}

function tarjeta(item) {
  const q = item.analisis_qodo || {};
  const opt = item.optimizacion_ia;
  const doc = item.sincronizacion_documentacion;
  const alertasList = q.alertas_detectadas || [];
  const alertas = alertasList
    .slice(0, 4)
    .map((a) => `<li>${escapeHtml(recortar(a, 180))}</li>`)
    .join("");
  const codes = opt
    ? bloquePlegable(
        "codigo-" + item.id_analisis,
        "Ver código original / sugerido",
        `<p class="meta clamp">${escapeHtml(recortar(opt.resumen_refactor || "", 220))}</p>
        <div class="codes">
          <div><p class="meta">Original</p><pre>${escapeHtml(recortar(opt.codigo_original || "", 600))}</pre></div>
          <div><p class="meta">Sugerido</p><pre>${escapeHtml(recortar(opt.codigo_sugerido || "", 600))}</pre></div>
        </div>`
      )
    : "";
  const docHtml = doc
    ? `<div class="doc">
        <header>
          <strong>${escapeHtml(recortar(doc.modulo || "Documentación", 60))}</strong>
          <button class="copy" data-copy="${escapeHtml(item.id_analisis)}" type="button">Copiar</button>
        </header>
        <p class="meta">${escapeHtml(recortar(doc.ruta_guardada || "", 80))}</p>
        ${bloquePlegable(
          "md-" + item.id_analisis,
          "Ver markdown",
          `<pre>${escapeHtml(recortar(doc.texto_markdown_copiable || "", 700))}</pre>`
        )}
      </div>`
    : "";
  const arq = item.resumen_arquitectonico
    ? `<p class="meta clamp">${escapeHtml(recortar(item.resumen_arquitectonico, 220))}</p>`
    : "";
  const mensaje = item.mensaje
    ? `<p class="${item.estado === "optimo" ? "mensaje-ok" : "meta"} clamp">${escapeHtml(
        recortar(item.mensaje, 240)
      )}</p>`
    : "";
  return `<article class="item">
    <div class="item-top">
      <div>
        <strong>${escapeHtml(item.archivo)}</strong>
        <p class="meta">${escapeHtml(item.origen_evento)} · ${escapeHtml(item.fecha)} · ${escapeHtml(item.autor)}</p>
      </div>
      <span class="estado ${item.estado || ""}">${etiqueta(item.estado)}</span>
    </div>
    <p class="meta">Score ${q.score_legibilidad} · Complejidad ${escapeHtml(
      q.nivel_complejidad || ""
    )} · ${q.lineas_totales} líneas · anidamiento ${q.anidamientos_maximos}</p>
    ${alertas ? `<ul class="alertas">${alertas}</ul>` : ""}
    ${arq}
    ${mensaje}
    ${codes}
    ${docHtml}
  </article>`;
}

function etiqueta(estado) {
  if (estado === "optimo") return "Todo bien";
  if (estado === "requiere_mejora") return "Requiere mejora";
  if (estado === "error") return "Error";
  return estado || "";
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function detalleError(data) {
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  return "No se pudo completar la acción.";
}

async function fetchEstado() {
  const res = await fetch("/api/estado");
  pintarEstado(await res.json());
}

$("btn-elegir").addEventListener("click", async () => {
  const res = await fetch("/api/elegir-carpeta", { method: "POST" });
  const data = await res.json();
  if (!res.ok) {
    alertaConfig.classList.remove("hidden");
    alertaConfig.textContent = detalleError(data);
    return;
  }
  if (data.ruta) {
    ruta.value = data.ruta;
    localStorage.setItem("ruta", data.ruta);
  }
});

$("btn-watch").addEventListener("click", async () => {
  localStorage.setItem("ruta", ruta.value.trim());
  const res = await fetch("/api/watch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ruta: ruta.value.trim(), modo: modo.value }),
  });
  const data = await res.json();
  if (!res.ok) {
    alertaConfig.classList.remove("hidden");
    alertaConfig.textContent = detalleError(data);
    return;
  }
  await fetchEstado();
});

$("btn-stop").addEventListener("click", async () => {
  await fetch("/api/stop", { method: "POST" });
  await fetchEstado();
});

function conectarWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (ev) => pintarEstado(JSON.parse(ev.data));
  ws.onclose = () => setTimeout(conectarWs, 2000);
}

fetchEstado();
conectarWs();
