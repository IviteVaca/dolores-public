/* Consola CRM: tablero, tablas, tableros kanban, fichas, base de conocimiento y detalle de propiedades.
   Todo se construye con nodos y textContent (nunca innerHTML con datos). */
(() => {
  "use strict";
  let meta = null, seccion = "tablero", listo = false;
  const estado = {}; // por tabla: q, filtros, pagina, orden, dir, vista
  const cacheOpciones = {};
  const KANBAN = { clientes: "etapa", contactos: "tipo", tareas: "estado", aprobaciones: "estado", propiedades: "estado", reuniones: "estado" };
  const SIN_ARRASTRE = new Set(["aprobaciones"]); // aprobar exige quien y cuando: se hace en la ficha
  const MENU = [
    ["", ["tablero"]],
    ["Comercial", ["contactos", "clientes", "interacciones", "reuniones", "tareas", "aprobaciones"]],
    ["Inventario", ["propiedades", "propiedad_internos", "evaluaciones_subasta", "documentos"]],
    ["Dinero", ["contratos", "pagos", "comisiones"]],
    ["Equipo y reglas", ["usuarios", "agentes_comerciales", "aliados", "licencias", "productos", "cliente_servicios", "marcas", "reglas", "etiquetas"]],
    ["Conocimiento", ["_conocimiento", "_catalogo"]],
    ["Auditoría", ["bitacora"]],
  ];
  const FIJOS = { tablero: "Tablero", _conocimiento: "Base de conocimiento", _catalogo: "Campos de propiedades" };
  const BIEN = /^(disponible|aprobada|completada|realizada|cliente|activo|vigente|cliente)$/;
  const OJO = /^(pendiente|en_curso|en_espera|apartado|listo_reunion|agendada|media|alta|contactado|nuevo)$/;
  const MAL = /^(rechazada|bloqueada|retirado|cancelada|no_asistio|urgente|inactivo|obsoleto)$/;

  /* ---------- utilidades ---------- */
  const $ = (id) => document.getElementById(id);
  function h(tag, props, ...hijos) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (k in e && k !== "list") e[k] = v;
      else e.setAttribute(k, v);
    }
    hijos.flat(Infinity).forEach((c) => { if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(String(c))); });
    return e;
  }
  const pedir = (cuerpo) => window.Agencia.llamar("/crm", cuerpo);
  function toast(texto, mal) {
    const t = h("div", { class: "toast" + (mal ? " mal" : ""), role: "status" }, texto);
    document.body.append(t);
    setTimeout(() => t.remove(), mal ? 6500 : 2600);
  }
  const nombreDe = (t) => FIJOS[t] || (meta[t] && meta[t].nombre) || t;
  const bonito = (c) => c.replace(/_id$/, "").replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase());
  const colDe = (t, n) => meta[t].columnas.find((c) => c.nombre === n);

  function formato(c, v, etiquetas) {
    if (v == null || v === "") return "—";
    if (c.fk) return (etiquetas && etiquetas[c.nombre] && etiquetas[c.nombre][String(v)]) || `#${v}`;
    if (c.ui === "bool") return v ? "Sí" : "No";
    if (c.ui === "ts") return new Date(v).toLocaleString("es", { dateStyle: "medium", timeStyle: "short" });
    if (c.ui === "array") return (v || []).join(", ") || "—";
    if (c.ui === "json") return JSON.stringify(v);
    if (c.ui === "num" && /precio|monto|usd|entrada|costo|comision/.test(c.nombre)) return "$" + Number(v).toLocaleString("es", { maximumFractionDigits: 2 });
    return String(v);
  }
  function celda(c, v, etiquetas) {
    const txt = formato(c, v, etiquetas);
    if (c.opciones && v != null) return h("span", { class: "pill-e" + (BIEN.test(v) ? " bien" : MAL.test(v) ? " mal" : OJO.test(v) ? " ojo" : "") }, String(v).replace(/_/g, " "));
    return txt;
  }
  function columnasVisibles(t) {
    const cols = meta[t].columnas;
    const orden = ["referencia", "nombre", "titulo", "tipo", "email", "telefono", "empresa", "estado", "etapa", "prioridad"];
    const largas = /descripcion|notas|resumen|payload|detalle|contenido|valor|url|meet|calendar|transcripcion/;
    const peso = (c) => { const i = orden.indexOf(c.nombre); return i >= 0 ? i : c.nombre === "id" ? 90 : 50; };
    return cols.filter((c) => c.nombre !== "id" && !largas.test(c.nombre)).sort((a, b) => peso(a) - peso(b)).slice(0, 8);
  }
  const tituloFila = (t, f) => f.nombre || f.titulo || f.referencia || f.descripcion || f.clave || f.accion || `${nombreDe(t)} #${f.id ?? ""}`;

  /* ---------- armazon ---------- */
  function pintarMenu() {
    const m = $("crmMenu");
    m.textContent = "";
    m.append(h("h1", {}, "CRM"));
    const usadas = new Set(MENU.flatMap((g) => g[1]));
    const otras = Object.keys(meta).filter((t) => !usadas.has(t));
    [...MENU, ...(otras.length ? [["Otras", otras]] : [])].forEach(([grupo, items]) => {
      if (grupo) m.append(h("h3", {}, grupo));
      items.filter((t) => FIJOS[t] || meta[t]).forEach((t) =>
        m.append(h("button", { type: "button", class: t === seccion ? "on" : "", onclick: () => ir(t) }, nombreDe(t))));
    });
  }
  function armazon(titulo, ...controles) {
    const main = $("crmMain");
    main.textContent = "";
    const cuerpo = h("div", { class: "crm-body" }, h("div", { class: "nada" }, "Cargando…"));
    main.append(h("div", { class: "crm-top" }, h("h2", {}, titulo), controles), cuerpo);
    return cuerpo;
  }
  function ir(t) {
    seccion = t;
    pintarMenu();
    if (t === "tablero") return verTablero();
    if (t === "_conocimiento") return verConocimiento();
    if (t === "_catalogo") return verCatalogo();
    return verTabla(t);
  }
  const falla = (cuerpo, e) => { cuerpo.textContent = ""; cuerpo.append(h("div", { class: "nada" }, e.message || "No se pudo cargar.")); };

  /* ---------- tablero ---------- */
  function barras(titulo, datos) {
    const max = Math.max(1, ...datos.map((d) => d.n));
    return h("div", { class: "panel" }, h("h4", {}, titulo), datos.length
      ? datos.map((d) => h("div", { class: "barra-f" }, h("span", {}, String(d.clave ?? d._id).replace(/_/g, " ")),
          h("div", {}, h("i", { style: `width:${(100 * d.n) / max}%` })), h("em", {}, d.n)))
      : h("div", { class: "nada" }, "Sin datos todavía"));
  }
  async function verTablero() {
    const cuerpo = armazon("Tablero", h("span", { class: "empuja" }), h("button", { type: "button", class: "btn", onclick: verTablero }, "Actualizar"));
    try {
      const d = await pedir({ accion: "tablero" });
      cuerpo.textContent = "";
      const kpi = (valor, rotulo, destino) => h("button", { type: "button", class: "kpi", style: "text-align:left", onclick: () => ir(destino) }, h("b", {}, valor), h("span", {}, rotulo));
      const t = d.totales;
      cuerpo.append(h("div", { class: "kpis" },
        kpi(t.clientes, "Clientes", "clientes"), kpi(t.propiedades, "Propiedades", "propiedades"),
        kpi(t.tareas_abiertas, `Tareas abiertas (${d.tareas_vencidas} vencidas)`, "tareas"), kpi(t.aprobaciones_abiertas, "Aprobaciones esperando", "aprobaciones"),
        kpi(t.reuniones_proximas, "Reuniones próximas", "reuniones"), kpi(d.conocimiento.total, "Notas de conocimiento", "_conocimiento")));
      cuerpo.append(h("div", { class: "paneles" },
        barras("Propiedades por estado", d.propiedades_por_estado), barras("Clientes por etapa", d.clientes_por_etapa),
        barras("Tareas abiertas por prioridad", d.tareas_por_prioridad), barras("Conocimiento por marca", d.conocimiento.por_marca),
        h("div", { class: "panel" }, h("h4", {}, "Actividad reciente"), d.bitacora.length
          ? d.bitacora.map((b) => h("div", { class: "linea" }, h("span", { class: "k" }, new Date(b.ts).toLocaleString("es", { dateStyle: "short", timeStyle: "short" })),
              h("span", { class: "v" }, `${b.actor.replace("usuario:", "").replace("agente:", "")} · ${b.accion} ${b.entidad || ""}`)))
          : h("div", { class: "nada" }, "Sin actividad"))));
    } catch (e) { falla(cuerpo, e); }
  }

  /* ---------- tablas y kanban ---------- */
  function verTabla(t) {
    const st = (estado[t] = estado[t] || { q: "", filtros: {}, pagina: 1, orden: null, dir: "desc", vista: KANBAN[t] ? "kanban" : "tabla" });
    const info = meta[t];
    let espera;
    const buscar = h("input", { type: "search", placeholder: "Buscar…", value: st.q, oninput: (e) => { clearTimeout(espera); espera = setTimeout(() => { st.q = e.target.value; st.pagina = 1; cargar(); }, 350); } });
    const filtros = info.columnas.filter((c) => c.opciones && c.nombre !== (st.vista === "kanban" ? KANBAN[t] : "")).slice(0, 2).map((c) =>
      h("select", { "aria-label": bonito(c.nombre), onchange: (e) => { st.filtros[c.nombre] = e.target.value; st.pagina = 1; cargar(); } },
        h("option", { value: "" }, `${bonito(c.nombre)}: todos`), c.opciones.map((o) => h("option", { value: o, selected: st.filtros[c.nombre] === o }, o.replace(/_/g, " ")))));
    const cambiar = KANBAN[t] && h("button", { type: "button", class: "btn", onclick: () => { st.vista = st.vista === "kanban" ? "tabla" : "kanban"; delete st.filtros[KANBAN[t]]; verTabla(t); } },
      st.vista === "kanban" ? "Ver como tabla" : "Ver como tablero");
    const nuevo = !info.solo_lectura && h("button", { type: "button", class: "btn pri", onclick: () => ficha(t, null, cargar) }, "Nuevo");
    const exportar = h("button", { type: "button", class: "btn", onclick: () => aCsv(t, st) }, "Exportar");
    const subir = t === "documentos" && h("button", { type: "button", class: "btn", onclick: () => subirDocumento(cargar) }, "Subir archivo");
    const cuerpo = armazon(info.nombre, buscar, filtros, h("span", { class: "empuja" }), exportar, subir, cambiar, nuevo);

    async function cargar() {
      try {
        const kan = st.vista === "kanban" && KANBAN[t];
        const d = await pedir({ accion: "listar", tabla: t, q: st.q, filtros: st.filtros, orden: st.orden, dir: st.dir, pagina: kan ? 1 : st.pagina, tam: kan ? 100 : 25 });
        if (seccion !== t) return;
        cuerpo.textContent = "";
        if (kan) pintarKanban(d); else pintarRejilla(d);
      } catch (e) { falla(cuerpo, e); }
    }
    function pintarRejilla(d) {
      if (!d.filas.length) { cuerpo.append(h("div", { class: "nada" }, st.q || Object.values(st.filtros).some(Boolean) ? "Nada coincide con la búsqueda." : "Todavía no hay registros.")); return; }
      const cols = columnasVisibles(t);
      cuerpo.append(h("div", { class: "rejilla" }, h("table", {},
        h("thead", {}, h("tr", {}, cols.map((c) => h("th", { onclick: () => { st.dir = st.orden === c.nombre && st.dir === "asc" ? "desc" : "asc"; st.orden = c.nombre; cargar(); } },
          bonito(c.nombre) + (st.orden === c.nombre ? (st.dir === "asc" ? " ↑" : " ↓") : ""))))),
        h("tbody", {}, d.filas.map((f) => h("tr", { onclick: () => ficha(t, f, cargar, d.etiquetas_fk) }, cols.map((c) => h("td", { title: formato(c, f[c.nombre], d.etiquetas_fk), "data-th": bonito(c.nombre) }, celda(c, f[c.nombre], d.etiquetas_fk)))))))));
      const paginas = Math.max(1, Math.ceil(d.total / d.tam));
      cuerpo.append(h("div", { class: "pag" }, `${d.total} registros · página ${d.pagina} de ${paginas}`,
        h("button", { type: "button", class: "btn mini", disabled: d.pagina <= 1, onclick: () => { st.pagina--; cargar(); } }, "Anterior"),
        h("button", { type: "button", class: "btn mini", disabled: d.pagina >= paginas, onclick: () => { st.pagina++; cargar(); } }, "Siguiente")));
    }
    function pintarKanban(d) {
      const col = KANBAN[t], opciones = colDe(t, col).opciones || [];
      const extras = columnasVisibles(t).filter((c) => c.nombre !== col && !["nombre", "titulo", "referencia"].includes(c.nombre)).slice(0, 3);
      cuerpo.append(h("div", { class: "kanban" }, opciones.map((o) => {
        const propias = d.filas.filter((f) => f[col] === o);
        const carril = h("div", { class: "carril" }, h("h4", {}, h("span", {}, o.replace(/_/g, " ")), h("span", {}, propias.length)),
          propias.map((f) => h("div", { class: "tarjeta", draggable: !SIN_ARRASTRE.has(t), onclick: () => ficha(t, f, cargar, d.etiquetas_fk), ondragstart: (e) => e.dataTransfer.setData("text/plain", String(f.id)) },
            h("b", {}, tituloFila(t, f)), extras.map((c) => f[c.nombre] != null && f[c.nombre] !== "" ? h("small", {}, `${bonito(c.nombre)}: ${formato(c, f[c.nombre], d.etiquetas_fk)}`) : null))));
        if (!SIN_ARRASTRE.has(t)) {
          carril.addEventListener("dragover", (e) => { e.preventDefault(); carril.classList.add("sobre"); });
          carril.addEventListener("dragleave", () => carril.classList.remove("sobre"));
          carril.addEventListener("drop", async (e) => {
            e.preventDefault(); carril.classList.remove("sobre");
            const id = e.dataTransfer.getData("text/plain");
            try { await pedir({ accion: "actualizar", tabla: t, id, valores: { [col]: o } }); toast("Movido a " + o.replace(/_/g, " ")); cargar(); } catch (err) { toast(err.message, true); }
          });
        }
        return carril;
      })));
      if (d.total > d.filas.length) cuerpo.append(h("div", { class: "pag" }, `Mostrando ${d.filas.length} de ${d.total}: usa la vista de tabla para ver el resto.`));
    }
    cargar();
  }

  /* ---------- exportar a Excel (CSV) ---------- */
  async function aCsv(t, st) {
    try {
      const cols = meta[t].columnas;
      let filas = [], etiquetas = {}, pagina = 1, total = 1;
      while (filas.length < total && pagina <= 50) {
        const d = await pedir({ accion: "listar", tabla: t, q: st.q, filtros: st.filtros, pagina, tam: 100 });
        total = d.total; filas = filas.concat(d.filas);
        Object.entries(d.etiquetas_fk).forEach(([k, v]) => (etiquetas[k] = { ...(etiquetas[k] || {}), ...v }));
        if (!d.filas.length) break;
        pagina++;
      }
      // una celda que empiece por = + - @ se ejecutaria como formula en Excel: se le antepone un apostrofo
      const celda = (v) => { let s = v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v); if (/^[=+\-@]/.test(s) && isNaN(Number(s))) s = "'" + s; return '"' + s.replace(/"/g, '""') + '"'; };
      const lineas = [cols.map((c) => celda(bonito(c.nombre))).join(";"), ...filas.map((f) => cols.map((c) => celda(c.fk ? formato(c, f[c.nombre], etiquetas) : f[c.nombre])).join(";"))];
      const url = URL.createObjectURL(new Blob(["\ufeff" + lineas.join("\r\n")], { type: "text/csv;charset=utf-8" }));
      const a = h("a", { href: url, download: `${t}-${new Date().toISOString().slice(0, 10)}.csv` });
      document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      toast(`${filas.length} registros exportados`);
    } catch (e) { toast(e.message, true); }
  }

  /* ---------- documentos ---------- */
  function subirDocumento(alGuardar) {
    const k = cajon("Subir archivo");
    const archivo = h("input", { type: "file" }), titulo = h("input", { type: "text" });
    const tipo = h("select", {}, ["contrato", "guion", "manual", "faq", "otro"].map((o) => h("option", { value: o }, o)));
    archivo.addEventListener("change", () => { if (archivo.files[0] && !titulo.value) titulo.value = archivo.files[0].name.replace(/\.[^.]+$/, ""); });
    [["Archivo", archivo], ["Título", titulo], ["Tipo", tipo]].forEach(([r, el]) => k.cont.append(h("div", { class: "campo" }, h("label", {}, r), el)));
    const boton = h("button", { type: "button", class: "btn pri", onclick: async () => {
      const f = archivo.files[0];
      if (!f || !titulo.value.trim()) { toast("Elige el archivo y ponle título", true); return; }
      if (f.size > 25 * 1024 * 1024) { toast("Máximo 25 MB", true); return; }
      boton.disabled = true;
      try {
        const tipoArchivo = f.type || "application/octet-stream";
        const { url, s3_key } = await pedir({ accion: "subir_url", nombre: f.name, tipo: tipoArchivo });
        const r = await fetch(url, { method: "PUT", headers: { "Content-Type": tipoArchivo }, body: f });
        if (!r.ok) throw new Error("No se pudo subir el archivo");
        await pedir({ accion: "crear", tabla: "documentos", valores: { titulo: titulo.value.trim(), tipo: tipo.value, s3_key } });
        toast("Archivo guardado"); k.cerrar(); alGuardar();
      } catch (e) { toast(e.message, true); boton.disabled = false; }
    } }, "Subir");
    k.pie.append(boton);
  }

  /* ---------- aprobar / rechazar ---------- */
  async function decidir(cont, fila, cerrar, alGuardar) {
    if (!["pendiente", "en_espera"].includes(fila.estado)) return;
    const quien = h("select", {});
    cont.prepend(h("div", { class: "sub", style: "border-top:0;margin-top:8px" }, h("h4", {}, "Decidir"), h("div", { class: "campo" }, h("label", {}, "¿Quién decide?"), quien),
      h("div", { style: "display:flex;gap:8px;margin-top:10px" }, ["aprobada", "rechazada"].map((d) =>
        h("button", { type: "button", class: "btn " + (d === "aprobada" ? "pri" : "mal"), onclick: async () => {
          try {
            const r = await pedir({ accion: "resolver", id: fila.id, decision: d, usuario_id: quien.value });
            toast(r.avisar_a_directora ? `Solicitud ${d}. Recuerda avisarle a la dueña.` : `Solicitud ${d}`); cerrar(); alGuardar && alGuardar();
          } catch (e) { toast(e.message, true); }
        } }, d === "aprobada" ? "Aprobar" : "Rechazar")))));
    (await opcionesDe("usuarios")).forEach((o) => quien.append(h("option", { value: o.id }, o.et)));
  }

  /* ---------- cajon lateral y formularios ---------- */
  function cajon(titulo) {
    document.querySelectorAll(".cajon-fondo").forEach((e) => e.remove());
    const cont = h("div", { class: "cont" }), pie = h("footer", {});
    const cerrar = () => fondo.remove();
    const fondo = h("div", { class: "cajon-fondo", onclick: (e) => { if (e.target === fondo) cerrar(); } },
      h("div", { class: "cajon", role: "dialog", "aria-label": titulo },
        h("header", {}, h("h3", {}, titulo), h("button", { type: "button", class: "btn mini", onclick: cerrar }, "Cerrar")), cont, pie));
    $("crmMain").append(fondo);
    return { cont, pie, cerrar };
  }
  async function opcionesDe(tabla) {
    if (!cacheOpciones[tabla]) cacheOpciones[tabla] = (await pedir({ accion: "opciones", tabla })).opciones;
    return cacheOpciones[tabla];
  }
  const aLocal = (iso) => { const d = new Date(iso); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };

  function control(c, v) {
    if (c.fk) {
      const s = h("select", {}, h("option", { value: "" }, "—"), v != null ? h("option", { value: v, selected: true }, `#${v}`) : null);
      opcionesDe(c.fk).then((ops) => {
        s.textContent = "";
        s.append(h("option", { value: "" }, "—"), ...ops.map((o) => h("option", { value: o.id, selected: String(o.id) === String(v) }, o.et)));
      }).catch(() => {});
      return s;
    }
    if (c.opciones) return h("select", {}, h("option", { value: "" }, "—"), c.opciones.map((o) => h("option", { value: o, selected: o === v }, o.replace(/_/g, " "))));
    if (c.ui === "bool") return h("input", { type: "checkbox", checked: !!v });
    if (c.ui === "ts") return h("input", { type: "datetime-local", value: v ? aLocal(v) : "" });
    if (c.ui === "date") return h("input", { type: "date", value: v || "" });
    if (c.ui === "int" || c.ui === "num") return h("input", { type: "number", step: c.ui === "int" ? "1" : "any", value: v ?? "" });
    if (c.ui === "json") return h("textarea", { value: v == null ? "" : JSON.stringify(v, null, 2), placeholder: "{ }" });
    if (c.ui === "array") return h("input", { type: "text", value: (v || []).join(", "), placeholder: "separados por coma" });
    if (/descripcion|notas|resumen|detalle|contenido|disclaimer/.test(c.nombre)) return h("textarea", { value: v || "" });
    return h("input", { type: "text", value: v ?? "" });
  }
  function leer(c, el) {
    if (c.ui === "bool") return el.checked;
    if (c.ui === "ts") return el.value ? new Date(el.value).toISOString() : "";
    return el.value;
  }

  async function ficha(t, fila, alGuardar, etiquetas) {
    const info = meta[t], nueva = !fila;
    const k = cajon(nueva ? `Nuevo en ${info.nombre}` : tituloFila(t, fila));
    const pk = info.pk[0];
    if (info.solo_lectura) {
      info.columnas.forEach((c) => k.cont.append(h("div", { class: "linea" }, h("span", { class: "k" }, bonito(c.nombre)), h("span", { class: "v" }, formato(c, fila[c.nombre], etiquetas)))));
      return;
    }
    const controles = [];
    info.columnas.filter((c) => !c.automatica && !(nueva && /^(creado_en|actualizado_en|solicitada_en)$/.test(c.nombre))).forEach((c) => {
      const el = control(c, fila ? fila[c.nombre] : null);
      const inicial = leer(c, el);
      el.id = "f_" + c.nombre;
      controles.push({ c, el, inicial: fila && c.ui === "ts" && fila[c.nombre] ? new Date(aLocal(fila[c.nombre])).toISOString() : fila && c.fk ? String(fila[c.nombre] ?? "") : inicial });
      k.cont.append(h("div", { class: "campo" }, h("label", { htmlFor: el.id }, bonito(c.nombre) + (c.obligatorio ? " *" : "")), el));
    });
    const guardar = h("button", { type: "button", class: "btn pri" }, nueva ? "Crear" : "Guardar cambios");
    guardar.addEventListener("click", async () => {
      const valores = {};
      controles.forEach(({ c, el, inicial }) => {
        const v = leer(c, el);
        if (nueva ? v !== "" && !(c.ui === "bool" && !v) : String(v) !== String(inicial)) valores[c.nombre] = v;
      });
      if (!nueva && !Object.keys(valores).length) { toast("No hay cambios"); return; }
      guardar.disabled = true;
      try {
        await pedir(nueva ? { accion: "crear", tabla: t, valores } : { accion: "actualizar", tabla: t, id: fila[pk], valores });
        delete cacheOpciones[t];
        toast(nueva ? "Creado" : "Guardado"); k.cerrar(); alGuardar && alGuardar();
      } catch (e) { toast(e.message, true); guardar.disabled = false; }
    });
    k.pie.append(guardar);
    if (!nueva && info.puede_borrar) {
      k.pie.append(h("span", { class: "empuja" }), h("button", { type: "button", class: "btn mal", onclick: async () => {
        if (!confirm("¿Borrar este registro? No se puede deshacer.")) return;
        try { await pedir({ accion: "borrar", tabla: t, id: fila[pk] }); delete cacheOpciones[t]; toast("Borrado"); k.cerrar(); alGuardar && alGuardar(); } catch (e) { toast(e.message, true); }
      } }, "Borrar"));
    }
    if (nueva || info.pk.length !== 1) return;
    if (t === "propiedades") detalleFlexible(k.cont, fila.id);
    if (t === "aprobaciones") decidir(k.cont, fila, k.cerrar, alGuardar).catch(() => {});
    if (t === "documentos") k.pie.prepend(h("button", { type: "button", class: "btn", onclick: async () => { try { window.open((await pedir({ accion: "descargar", id: fila.id })).url, "_blank", "noopener"); } catch (e) { toast(e.message, true); } } }, "Descargar"));
    relacionados(k.cont, t, fila[pk], alGuardar);
  }

  async function relacionados(cont, t, id, alGuardar) {
    try {
      const r = (await pedir({ accion: "relacionados", tabla: t, id })).relacionados;
      Object.values(r).forEach((g) => {
        const cols = columnasVisibles(g.tabla).filter((c) => c.fk !== t).slice(0, 3);
        cont.append(h("div", { class: "sub" }, h("h4", {}, `${g.nombre} relacionados (${g.filas.length})`),
          g.filas.slice(0, 10).map((f) => h("div", { class: "linea clic", onclick: () => ficha(g.tabla, f, alGuardar, g.etiquetas_fk) },
            h("span", { class: "k" }, tituloFila(g.tabla, f)), h("span", { class: "v" }, cols.map((c) => formato(c, f[c.nombre], g.etiquetas_fk)).join(" · "))))));
      });
    } catch (e) { /* la ficha sigue sirviendo sin los relacionados */ }
  }

  async function detalleFlexible(cont, pid) {
    const caja = h("div", { class: "sub" }, h("h4", {}, "Detalle flexible (cada dato con su fuente y fecha)"), h("div", { class: "nada" }, "Cargando…"));
    cont.append(caja);
    async function pintar() {
      try {
        const d = await pedir({ accion: "prop_detalle", propiedad_id: pid });
        while (caja.children.length > 1) caja.lastChild.remove();
        const clave = h("input", { type: "text", placeholder: "clave (ej. impuestos_2026)", list: "claves" });
        const valor = h("input", { type: "text", placeholder: "valor" });
        const fuente = h("input", { type: "text", placeholder: "fuente (obligatoria)" });
        const verif = h("input", { type: "checkbox" });
        Object.entries(d.campos).forEach(([k, v]) => caja.append(h("div", { class: "linea clic", title: "Clic para editar", onclick: () => { clave.value = k; valor.value = v.valor ?? ""; fuente.value = v.fuente || ""; verif.checked = !!v.verificado; valor.focus(); } },
          h("span", { class: "k" }, (d.catalogo.find((c) => c.clave === k) || {}).etiqueta || k),
          h("span", { class: "v" }, String(v.valor), h("br"), h("small", {}, `${v.verificado ? "verificado" : "sin verificar"} · ${String(v.dato_al).slice(0, 10)} · ${v.fuente}`)),
          h("button", { type: "button", class: "btn mini mal", onclick: async (e) => { e.stopPropagation(); if (!confirm("¿Quitar este dato?")) return; try { await pedir({ accion: "prop_campo", propiedad_id: pid, clave: k, fuente: v.fuente || "crm", borrar: true }); pintar(); } catch (err) { toast(err.message, true); } } }, "Quitar"))));
        caja.append(h("datalist", { id: "claves" }, d.catalogo.map((c) => h("option", { value: c.clave }, c.etiqueta))),
          h("div", { class: "campo" }, h("label", {}, "Agregar o actualizar un dato"), clave), h("div", { class: "campo" }, valor), h("div", { class: "campo" }, fuente),
          h("label", {}, verif, " Verificado en la fuente oficial"),
          h("button", { type: "button", class: "btn", onclick: async () => { try { await pedir({ accion: "prop_campo", propiedad_id: pid, clave: clave.value, valor: valor.value, fuente: fuente.value, verificado: verif.checked }); toast("Dato guardado"); pintar(); } catch (e) { toast(e.message, true); } } }, "Guardar dato"));
      } catch (e) { while (caja.children.length > 1) caja.lastChild.remove(); caja.append(h("div", { class: "nada" }, e.message)); }
    }
    pintar();
  }

  /* ---------- base de conocimiento ---------- */
  const MARCAS = ["global", "construccion", "investment", "associates"], VIS = ["interno", "cliente", "confidencial"];
  const filtroKb = { q: "", marca: "", visibilidad: "", pagina: 1 };
  function verConocimiento() {
    let espera;
    const sel = (k, ops, rotulo) => h("select", { onchange: (e) => { filtroKb[k] = e.target.value; filtroKb.pagina = 1; cargar(); } }, h("option", { value: "" }, rotulo), ops.map((o) => h("option", { value: o, selected: filtroKb[k] === o }, o)));
    const cuerpo = armazon("Base de conocimiento",
      h("input", { type: "search", placeholder: "Buscar por significado…", value: filtroKb.q, oninput: (e) => { clearTimeout(espera); espera = setTimeout(() => { filtroKb.q = e.target.value; filtroKb.pagina = 1; cargar(); }, 600); } }),
      sel("marca", MARCAS, "Marca: todas"), sel("visibilidad", VIS, "Visibilidad: toda"), h("span", { class: "empuja" }),
      h("button", { type: "button", class: "btn pri", onclick: () => nota(null, cargar) }, "Nueva nota"));
    async function cargar() {
      try {
        const d = await pedir({ accion: "kb_listar", ...filtroKb });
        if (seccion !== "_conocimiento") return;
        cuerpo.textContent = "";
        if (!d.docs.length) { cuerpo.append(h("div", { class: "nada" }, "No hay notas que coincidan.")); return; }
        cuerpo.append(h("div", { class: "fichas" }, d.docs.map((n) => h("button", { type: "button", class: "ficha", onclick: () => nota(n, cargar) },
          h("b", {}, n.titulo), h("p", {}, n.contenido),
          h("span", { class: "pill-e" }, n.marca), " ", h("span", { class: "pill-e " + (n.visibilidad === "confidencial" ? "mal" : n.visibilidad === "cliente" ? "bien" : "") }, n.visibilidad),
          n.vigente ? null : h("span", { class: "pill-e ojo" }, "archivada")))));
        if (!filtroKb.q) {
          const paginas = Math.max(1, Math.ceil(d.total / 25));
          cuerpo.append(h("div", { class: "pag" }, `${d.total} notas · página ${filtroKb.pagina} de ${paginas}`,
            h("button", { type: "button", class: "btn mini", disabled: filtroKb.pagina <= 1, onclick: () => { filtroKb.pagina--; cargar(); } }, "Anterior"),
            h("button", { type: "button", class: "btn mini", disabled: filtroKb.pagina >= paginas, onclick: () => { filtroKb.pagina++; cargar(); } }, "Siguiente")));
        }
      } catch (e) { falla(cuerpo, e); }
    }
    cargar();
  }
  function nota(n, alGuardar) {
    const k = cajon(n ? n.titulo : "Nueva nota");
    const titulo = h("input", { type: "text", value: n ? n.titulo : "" });
    const contenido = h("textarea", { class: "grande", value: n ? n.contenido : "" });
    const sel = (ops, v) => h("select", {}, ops.map((o) => h("option", { value: o, selected: o === v }, o)));
    const marca = sel(MARCAS, n ? n.marca : "global"), vis = sel(VIS, n ? n.visibilidad : "interno");
    const etiquetas = h("input", { type: "text", value: n ? (n.etiquetas || []).join(", ") : "", placeholder: "separadas por coma" });
    const vigente = h("input", { type: "checkbox", checked: n ? n.vigente : true });
    [["Título", titulo], ["Contenido", contenido], ["Marca", marca], ["Visibilidad", vis], ["Etiquetas", etiquetas]].forEach(([r, el]) => k.cont.append(h("div", { class: "campo" }, h("label", {}, r), el)));
    k.cont.append(h("label", {}, vigente, " Vigente (los agentes la usan)"));
    k.pie.append(h("button", { type: "button", class: "btn pri", onclick: async () => {
      try {
        await pedir({ accion: "kb_guardar", id: n && n.id, titulo: titulo.value, contenido: contenido.value, marca: marca.value, visibilidad: vis.value, etiquetas: etiquetas.value.split(","), vigente: vigente.checked });
        toast("Guardado"); k.cerrar(); alGuardar();
      } catch (e) { toast(e.message, true); }
    } }, "Guardar"));
    if (n) k.pie.append(h("span", { class: "empuja" }), h("button", { type: "button", class: "btn mal", onclick: async () => {
      if (!confirm("¿Borrar la nota para siempre? Si solo quieres que no se use, desmarca «Vigente».")) return;
      try { await pedir({ accion: "kb_borrar", id: n.id }); toast("Borrada"); k.cerrar(); alGuardar(); } catch (e) { toast(e.message, true); }
    } }, "Borrar"));
  }

  /* ---------- catalogo de campos ---------- */
  async function verCatalogo() {
    const cuerpo = armazon("Campos de propiedades", h("span", { class: "empuja" }), h("button", { type: "button", class: "btn pri", onclick: () => campo(null) }, "Nuevo campo"));
    function pintar(lista) {
      cuerpo.textContent = "";
      cuerpo.append(h("div", { class: "rejilla" }, h("table", {}, h("thead", {}, h("tr", {}, ["Clave", "Etiqueta", "Tipo", "Visibilidad", "Activo"].map((x) => h("th", {}, x)))),
        h("tbody", {}, lista.map((c) => h("tr", { onclick: () => campo(c) }, [["Clave", c.clave], ["Etiqueta", c.etiqueta], ["Tipo", c.tipo_dato], ["Visibilidad", c.visibilidad], ["Activo", c.activo ? "Sí" : "No"]].map(([r, v]) => h("td", { "data-th": r }, v))))))));
    }
    function campo(c) {
      const k = cajon(c ? c.etiqueta : "Nuevo campo");
      const clave = h("input", { type: "text", value: c ? c.clave : "", disabled: !!c, placeholder: "ej. impuestos_2026" });
      const etiqueta = h("input", { type: "text", value: c ? c.etiqueta : "" });
      const sel = (ops, v) => h("select", {}, ops.map((o) => h("option", { value: o, selected: o === v }, o)));
      const tipo = sel(["texto", "numero", "moneda", "fecha", "booleano", "lista"], c ? c.tipo_dato : "texto"), vis = sel(VIS, c ? c.visibilidad : "interno");
      const activo = h("input", { type: "checkbox", checked: c ? c.activo : true });
      [["Clave", clave], ["Etiqueta", etiqueta], ["Tipo de dato", tipo], ["Visibilidad", vis]].forEach(([r, el]) => k.cont.append(h("div", { class: "campo" }, h("label", {}, r), el)));
      k.cont.append(h("label", {}, activo, " Activo"));
      k.pie.append(h("button", { type: "button", class: "btn pri", onclick: async () => {
        try { pintar((await pedir({ accion: "catalogo", guardar: { clave: clave.value, etiqueta: etiqueta.value, tipo_dato: tipo.value, visibilidad: vis.value, activo: activo.checked, aplica_a: c && c.aplica_a } })).catalogo); toast("Guardado"); k.cerrar(); }
        catch (e) { toast(e.message, true); }
      } }, "Guardar"));
    }
    try { pintar((await pedir({ accion: "catalogo" })).catalogo); } catch (e) { falla(cuerpo, e); }
  }

  window.CRM = {
    async abrir() {
      if (listo) return;
      const main = $("crmMain");
      main.textContent = "";
      main.append(h("div", { class: "nada" }, "Cargando el CRM…"));
      try { meta = (await pedir({ accion: "meta" })).tablas; listo = true; ir(seccion); }
      catch (e) { main.textContent = ""; main.append(h("div", { class: "nada" }, e.message), h("button", { type: "button", class: "btn", onclick: () => window.CRM.abrir() }, "Reintentar")); }
    },
  };
})();
