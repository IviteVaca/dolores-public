/* Pagina Tax Deed: descubrir, registro, mapa, guardadas y busquedas nuevas, con Dolores a un lado. Uso interno. */
(() => {
  const { nodo, dinero, aerea, capasMapa, cargarLeaflet } = window.TD;
  const raiz = () => document.getElementById("sc");
  const S = { vista: "descubrir", lista: [], total: 0, pagina: 0, filtros: { zona: "", estado_us: "", desde: "", hasta: "", riesgo: "", orden: "oportunidad", situacion: "proximas" }, cargando: false, turno: 0, ids: null };
  let cuerpo, cuenta, barraFiltros, reloj = null, armado = false;

  const consulta = (extra) => api({ accion: "tax_listar", filtros: { ...S.filtros, ids: S.ids, ...extra } });
  const direccion = (p) => (p.direccion === "Sin dirección" ? null : p.direccion);
  const enlace = (texto, href) => nodo("a", { className: "enlace", href, target: "_blank", rel: "noopener noreferrer", textContent: texto });
  const boton = (texto, accion, clase = "") => nodo("button", { type: "button", textContent: texto, className: clase, onclick: accion });
  const dato = (k, v) => nodo("div", { className: "sc-dato" }, nodo("span", { textContent: k }), nodo("strong", { textContent: v }));
  const foto = (p, clase) => (p.lat != null
    ? nodo("img", { className: clase, loading: "lazy", src: aerea(p), alt: "Vista aérea aproximada · Esri" })
    : nodo("div", { className: clase, textContent: "Sin ubicación: no hay dirección exacta" }));
  const aviso = (p) => (p.veces > 20 ? nodo("div", { className: "sc-nota", textContent: "⚠ La oferta es muy pequeña frente al assessed value. Suele haber otras deudas o condiciones: revisar antes de ilusionarse." }) : null);
  const datos = (p) => [dato("Assessed / oferta", p.veces ? p.veces + "×" : "—"), dato("Subasta", p.fecha_subasta || "sin fecha"), dato("Estado", p.estatus),
    dato("Condado", `${p.condado} · ${p.estado_us}`), dato("Parcela", p.parcel_id || "—"), dato("Inundación (FEMA)", p.riesgo || "sin revisar"),
    p.precio_venta != null ? dato("Vendida en", dinero(p.precio_venta)) : null];
  const precios = (p) => nodo("div", { className: "sc-par" },
    nodo("div", {}, nodo("small", { textContent: "Oferta inicial" }), nodo("div", { className: "sc-precio", textContent: dinero(p.oferta) })),
    nodo("div", {}, nodo("small", { textContent: "Assessed value" }), nodo("div", { className: "sc-precio neutro", textContent: dinero(p.avaluo) })));
  const enlaces = (p) => [direccion(p) ? enlace("Zillow", "https://www.zillow.com/homes/" + encodeURIComponent(p.direccion) + "_rb/") : null,
    p.lat != null ? enlace("Ver desde la calle", `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${p.lat},${p.lon}`) : null,
    p.lat != null ? enlace("Google Maps", `https://www.google.com/maps/search/?api=1&query=${p.lat},${p.lon}`) : null,
    /^https:\/\//i.test(p.url || "") ? enlace("Sitio de la subasta", p.url) : null];

  async function marcar(p, campo, valor) {
    p[campo] = valor;
    try { await api({ accion: "tax_marcar", id: p.id, campo, valor }); } catch (e) { alert("No se pudo guardar: " + e.message); }
  }
  const interruptor = (p, campo, icono, titulo, clase) => {
    const b = boton(icono, async () => { await marcar(p, campo, !p[campo]); b.classList.toggle("on", p[campo]); }, clase + (p[campo] ? " on" : ""));
    b.title = titulo;
    return b;
  };

  function visor(p) {
    if (p.lat == null) return;
    let i = S.lista.indexOf(p), zoom = 0.0012;
    const img = nodo("img", { alt: "Vista aérea" }), titulo = nodo("b", { style: "flex:1;min-width:140px" }), capa = nodo("div", { className: "sc-visor" });
    const grande = (x) => aerea(x, zoom, 1200, 850);
    const pintar = () => { const x = S.lista[i] || p; titulo.textContent = x.direccion; img.src = x.lat != null ? grande(x) : ""; };
    const niveles = [["Cerca", 0.00045], ["Lote", 0.0012], ["Barrio", 0.006]].map(([t, z]) => nodo("button", { type: "button", textContent: t, className: z === zoom ? "on" : "", onclick: (e) => { zoom = z; niveles.forEach((b) => b.classList.toggle("on", b === e.target)); pintar(); } }));
    const mover = (n) => { if (!S.lista.length) return; i = (i + n + S.lista.length) % S.lista.length; pintar(); };
    capa.append(nodo("div", { className: "barra" }, titulo, niveles, nodo("button", { type: "button", textContent: "◀", onclick: () => mover(-1) }), nodo("button", { type: "button", textContent: "▶", onclick: () => mover(1) }),
      nodo("button", { type: "button", textContent: "✕", onclick: () => capa.remove() })), nodo("div", { className: "caja" }, img));
    document.body.append(capa);
    pintar();
  }

  function cerrarFicha() { document.querySelectorAll(".sc-ficha").forEach((e) => e.remove()); }
  function ficha(p) {
    cerrarFicha();
    const nota = nodo("textarea", { placeholder: "Mis notas de esta propiedad…", value: p.nota || "" });
    nota.onchange = () => marcar(p, "nota", nota.value);
    const img = foto(p, "");
    img.onclick = () => visor(p);
    const panel = nodo("aside", { className: "sc-ficha" });
    panel.append(nodo("div", { id: "sc-interno" }));
    const dentro = nodo("div", {},
      nodo("div", { className: "sc-acciones" }, boton("← Cerrar", cerrarFicha), interruptor(p, "favorita", "★ Guardar", "Guardar", ""), boton("Preguntar a Dolores", () => dolores(`Sobre la propiedad #${p.id}: `))),
      nodo("h2", { textContent: `#${p.id} · ${p.direccion}` }), img, precios(p), aviso(p), datos(p),
      nodo("h3", { textContent: "Descripción legal" }), nodo("p", { textContent: p.legal || "No disponible" }),
      nodo("div", { className: "sc-acciones" }, enlaces(p), p.lat != null ? boton("Ver en el mapa", () => { cerrarFicha(); irMapa(p); }) : null),
      nodo("h3", { textContent: "Notas" }), nota);
    panel.textContent = "";
    // la ficha vive dentro de #sc para heredar los estilos de botones
    panel.append(dentro);
    raiz().append(panel);
  }

  const slide = (p) => {
    const img = nodo("div", { className: "sc-imagen", onclick: () => visor(p) }, p.lat != null ? nodo("img", { loading: "lazy", src: aerea(p, 0.0012, 900, 650), alt: "Vista aérea" }) : "Sin ubicación: no hay dirección exacta");
    const no = boton("✕", async () => { await marcar(p, "descartada", true); const s = cuerpo.scrollTop; art.remove(); S.lista = S.lista.filter((x) => x !== p); cuerpo.scrollTop = s; }, "redondo");
    no.title = "No me interesa";
    const art = nodo("article", { className: "sc-slide" }, img, nodo("div", { className: "sc-info" },
      nodo("h2", { textContent: p.direccion }), precios(p), aviso(p),
      nodo("div", { className: "sc-acciones" }, no, interruptor(p, "gusta", "♥", "Me gusta", "redondo"), interruptor(p, "favorita", "★", "Guardar", "redondo"),
        boton("Ver ficha", () => ficha(p), "oro"), p.lat != null ? boton("Mapa", () => irMapa(p)) : null, enlaces(p)),
      datos(p), nodo("small", { textContent: "Desliza para ver la siguiente. El assessed value es fiscal, no de mercado." })));
    return art;
  };
  const carta = (p) => nodo("div", { className: "sc-carta", tabIndex: 0, onclick: () => ficha(p) }, foto(p, "foto"), nodo("div", {},
    nodo("b", { textContent: p.direccion }), nodo("small", { textContent: `${p.condado} · ${p.estado_us} · ${p.fecha_subasta || "sin fecha"}` }),
    dato("Oferta inicial", dinero(p.oferta)), dato("Assessed value", dinero(p.avaluo)),
    nodo("small", { textContent: [p.gusta ? "♥" : "", p.favorita ? "★ guardada" : "", p.estatus !== "Activa" ? p.estatus : ""].join(" ") })));

  async function cargar(mas = false) {
    const turno = ++S.turno;
    if (!mas) { S.pagina = 0; S.lista = []; cuerpo.textContent = ""; cuerpo.append(nodo("div", { className: "sc-vacio", textContent: "Cargando…" })); }
    S.cargando = true;
    try {
      const d = await consulta({ pagina: S.pagina, tam: S.vista === "descubrir" ? 12 : 24, vista: S.vista === "guardadas" ? "guardadas" : "" });
      if (turno !== S.turno) return;
      if (!mas) cuerpo.textContent = "";
      cuerpo.querySelectorAll(".sc-mas").forEach((e) => e.remove());
      S.total = d.total;
      S.lista.push(...d.propiedades);
      cuenta.textContent = `${d.total.toLocaleString("es")} propiedades · datos al ${d.datos_al}`;
      if (!S.lista.length) cuerpo.append(nodo("div", { className: "sc-vacio", textContent: S.vista === "guardadas" ? "Aún no has guardado ni marcado propiedades." : "Nada con esos filtros." }));
      else if (S.vista === "descubrir") cuerpo.append(...d.propiedades.map(slide));
      else {
        let rejilla = cuerpo.querySelector(".sc-rejilla");
        if (!rejilla) { rejilla = nodo("div", { className: "sc-rejilla" }); cuerpo.append(rejilla); }
        rejilla.append(...d.propiedades.map(carta));
        if (S.lista.length < d.total) cuerpo.append(nodo("div", { className: "sc-mas" }, boton("Ver más", () => { S.pagina++; cargar(true); })));
      }
    } catch (e) {
      if (turno === S.turno) { cuerpo.textContent = ""; cuerpo.append(nodo("div", { className: "sc-vacio" }, e.message + " ", boton("Reintentar", () => cargar()))); }
    }
    S.cargando = false;
  }

  let mapa = null, capa = null, cajaMapa = null, grupos = null;
  const cargarGrupos = () => grupos || (grupos = new Promise((ok, mal) => {
    document.head.append(nodo("script", { src: "vendor/leaflet.markercluster.js", onload: ok, onerror: () => { grupos = null; mal(new Error("no cargó el agrupador del mapa")); } }));
  }));
  const circuloGrupo = (c) => {
    const n = c.getChildCount(), lado = n < 10 ? 38 : n < 100 ? 46 : n < 1000 ? 54 : 62;
    return L.divIcon({ html: `<span>${n.toLocaleString("es")}</span>`, className: "sc-grupo", iconSize: [lado, lado] });
  };
  async function mostrarMapa(enfocar) {
    const turno = ++S.turno;
    cuerpo.textContent = "";
    cajaMapa = nodo("div", { className: "sc-mapa" });
    cuerpo.append(cajaMapa);
    await cargarLeaflet();
    await cargarGrupos();
    const d = await consulta({ vista: "mapa" });
    if (turno !== S.turno) return;
    if (mapa) mapa.remove();
    mapa = L.map(cajaMapa);
    capasMapa(mapa, L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap" }));
    capa = L.markerClusterGroup({ iconCreateFunction: circuloGrupo, showCoverageOnHover: false, maxClusterRadius: 55, disableClusteringAtZoom: 16, chunkedLoading: true }).addTo(mapa);
    const color = { Bajo: "#2e9e5b", Moderado: "#d99518", Alto: "#d0452f" };
    cuenta.textContent = `${d.propiedades.length} en el mapa de ${d.total.toLocaleString("es")}`;
    d.propiedades.forEach((p) => {
      L.circleMarker([p.lat, p.lon], { radius: p.favorita ? 11 : 8, color: "#0a0a0a", weight: p.favorita ? 3 : 1, fillColor: color[p.riesgo] || "#ddb25b", fillOpacity: 0.95 })
        .addTo(capa).bindPopup(nodo("div", {}, nodo("b", { textContent: p.direccion }), nodo("br"), `Oferta ${dinero(p.oferta)} · Assessed ${dinero(p.avaluo)}`, nodo("br"),
          boton("Ver ficha", async () => { const r = await consulta({ ids: [p.id], situacion: "todas", pagina: 0 }); if (r.propiedades[0]) ficha(r.propiedades[0]); })));
    });
    if (enfocar) {
      mapa.setView([enfocar.lat, enfocar.lon], 18);
      L.circleMarker([enfocar.lat, enfocar.lon], { radius: 22, color: "#ddb25b", weight: 4, fillOpacity: 0.15 }).addTo(mapa).bindPopup(enfocar.direccion).openPopup();
    } else if (d.propiedades.length) mapa.fitBounds(d.propiedades.map((p) => [p.lat, p.lon]), { padding: [40, 40], maxZoom: 15 });
    else mapa.setView([29, -90], 5);
  }
  function irMapa(p) { ir("mapa", p); }

  async function panelScraper() {
    const turno = ++S.turno;
    clearTimeout(reloj);
    let d;
    try { d = await api({ accion: "tax_corridas" }); } catch (e) { d = { corridas: [], error: e.message }; }
    if (turno !== S.turno || S.vista !== "buscar") return;
    const activa = d.corridas.some((c) => c.estado === "corriendo");
    const condados = d.condados || {};
    const bonito = (c) => c.replace(" (LGBS)", "").replace(" (GA)", "").replace(" County Tax Sale", "").replace(" Tax Deed", "").replace(" Taxdeed", "");
    const elegidos = (S.elegidos = S.elegidos || { texas: new Set(), georgia: new Set(), florida: new Set() });
    const estado = (clave, titulo) => {
      const lista = condados[clave] || [];
      const marca = elegidos[clave];
      const b = boton("", async () => {
        b.disabled = true;
        try {
          const r = await api({ accion: "tax_correr", origen: clave, condados: [...marca] });
          if (!r.ok) alert(r.motivo);
        } catch (e) { alert(e.message); }
        panelScraper();
      }, "oro");
      b.disabled = activa;
      const rotulo = () => {
        b.textContent = marca.size ? `Buscar ${marca.size} condado${marca.size > 1 ? "s" : ""}` : clave === "florida" ? "Elige condados" : "Buscar todo";
        b.disabled = activa || (clave === "florida" && (marca.size < 1 || marca.size > 5));
      };
      const casillas = lista.map((c) => {
        const caja = nodo("input", { type: "checkbox", checked: marca.has(c.id) });
        caja.onchange = () => { marca[caja.checked ? "add" : "delete"](c.id); rotulo(); };
        return nodo("label", { className: "sc-condado" }, caja, ` ${bonito(c.id)} `, nodo("small", { textContent: String(c.n) }));
      });
      const filtro = nodo("input", { type: "search", placeholder: "Buscar condado…" });
      filtro.oninput = () => casillas.forEach((e) => { e.hidden = !e.textContent.toLowerCase().includes(filtro.value.toLowerCase()); });
      const sub = nodo("details", { open: S.abierto === clave }, nodo("summary", { textContent: `Elegir condados (${lista.length})` }),
        nodo("div", { className: "sc-acciones" }, filtro, boton("Quitar selección", () => { marca.clear(); casillas.forEach((e) => { e.firstChild.checked = false; }); rotulo(); })),
        nodo("div", { className: "sc-condados" }, casillas));
      sub.ontoggle = () => { S.abierto = sub.open ? clave : null; };
      rotulo();
      return nodo("div", { className: "sc-bloque" }, nodo("div", {}, nodo("b", { textContent: titulo }), nodo("br"),
        nodo("small", { textContent: `${lista.length} condado${lista.length === 1 ? "" : "s"}` })), b, lista.length > 1 ? sub : null);
    };
    const corrida = (c) => nodo("div", { className: "sc-bloque" }, nodo("div", {},
      nodo("b", { textContent: c.nombre + (c.cuando ? " · " + new Date(c.cuando).toLocaleString("es", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "") }), nodo("br"),
      nodo("small", { textContent: c.estado === "corriendo" ? `${c.paso || ""} · ${c.progreso || 0}%` : c.estado === "error" ? "No se completó: " + (c.error || "")
        : `Listo: ${c.vistas || 0} leídas, ${c.nuevas || 0} nuevas, ${c.cambios || 0} cambiaron de estado` + (c.fallos && c.fallos.length ? ". Falló: " + c.fallos.join("; ") : "") })),
      c.estado === "corriendo" ? nodo("div", { className: "sc-barra" }, nodo("i", { style: `width:${c.progreso || 5}%` })) : null);
    cuerpo.textContent = "";
    cuenta.textContent = "";
    cuerpo.append(nodo("div", { className: "sc-panel" },
      nodo("div", { className: "sc-nota", textContent: "Opcional. Elige un estado y, si quieres, solo algunos condados. Una búsqueda a la vez." }),
      estado("texas", "Texas"), estado("georgia", "Georgia"),
      estado("florida", "Florida (de 1 a 5 condados por búsqueda)"),
      d.corridas.length ? nodo("h3", { textContent: "Último resultado por estado" }) : null, d.corridas.map(corrida)));
    if (activa) reloj = setTimeout(panelScraper, 5000);
  }

  function dolores(texto) {
    let caja = raiz().querySelector(".sc-dolores");
    if (!caja) {
      const hilo = nodo("div", { className: "hilo" }, nodo("div", { className: "msg", textContent: "Pregúntame sin salir de aquí: «propiedades en Dallas con oferta menor a 10000», «ficha de la #312»…" }));
      const entrada = nodo("input", { placeholder: "Pregunta a Dolores…" });
      const form = nodo("form", {}, entrada, nodo("button", { textContent: "Enviar" }));
      form.onsubmit = async (e) => {
        e.preventDefault();
        const t = entrada.value.trim();
        if (!t) return;
        entrada.value = "";
        hilo.append(nodo("div", { className: "msg yo", textContent: t }));
        const espera = nodo("div", { className: "msg", textContent: "…" });
        hilo.append(espera); hilo.scrollTop = hilo.scrollHeight;
        try {
          const r = await api({ accion: "preguntar", agente: "principal", pregunta: t });
          espera.textContent = "";
          espera.append(mdHtml(r.respuesta));
          if (r.fichas && r.fichas.length) espera.append(nodo("button", { type: "button", textContent: `Ver estas ${r.fichas.length} en pantalla`, onclick: () => { S.ids = r.fichas.map((x) => x.id); S.filtros.situacion = "todas"; ir("registro"); } }));
          if (r.confirmar) espera.append(nodo("small", { textContent: " Responde sí o no." }));
        } catch (err) { espera.textContent = err.message; }
        hilo.scrollTop = hilo.scrollHeight;
      };
      caja = nodo("div", { className: "sc-dolores" }, nodo("header", {}, nodo("b", { textContent: "Dolores" }), nodo("button", { type: "button", textContent: "✕", onclick: () => caja.remove() })), hilo, form);
      raiz().append(caja);
    }
    const entrada = caja.querySelector("input");
    if (texto) entrada.value = texto;
    entrada.focus();
  }

  function ir(vista, enfocar) {
    S.vista = vista;
    clearTimeout(reloj);
    cerrarFicha();
    raiz().querySelectorAll(".sc-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.v === vista));
    barraFiltros.style.display = vista === "buscar" || vista === "guardadas" ? "none" : "";
    cuerpo.classList.toggle("deslizar", vista === "descubrir");
    cuerpo.scrollTop = 0;
    if (vista === "mapa") mostrarMapa(enfocar).catch((e) => { cuerpo.textContent = e.message; });
    else if (vista === "buscar") panelScraper();
    else cargar();
  }

  function armar() {
    armado = true;
    const seccion = raiz();
    const campo = (clave, tipo, ph) => nodo("input", { type: tipo, placeholder: ph, value: S.filtros[clave], oninput: (e) => { S.filtros[clave] = e.target.value; esperar(); } });
    const lista = (clave, opciones) => {
      const s = nodo("select", {}, opciones.map(([v, t]) => nodo("option", { value: v, textContent: t })));
      s.value = S.filtros[clave];
      s.onchange = () => { S.filtros[clave] = s.value; S.ids = null; recargar(); };
      return s;
    };
    let pausa = null;
    const recargar = () => (S.vista === "mapa" ? mostrarMapa() : cargar());
    const esperar = () => { clearTimeout(pausa); pausa = setTimeout(() => { S.ids = null; recargar(); }, 500); };
    cuenta = nodo("span", { className: "sc-cuenta" });
    barraFiltros = nodo("div", { className: "sc-filtros" }, campo("zona", "search", "Ciudad, condado o ZIP"),
      lista("estado_us", [["", "Todos los estados"], ["FL", "Florida"], ["TX", "Texas"], ["GA", "Georgia"]]),
      campo("desde", "number", "Oferta desde $"), campo("hasta", "number", "Oferta hasta $"),
      lista("riesgo", [["", "Cualquier riesgo"], ["Bajo", "Riesgo bajo"], ["Moderado", "Moderado"], ["Alto", "Alto"]]),
      lista("situacion", [["proximas", "Subastas próximas"], ["Futura", "Sin fecha aún"], ["Sin postor", "Sin postor (compra directa)"], ["Redimida", "Redimidas"], ["Vendida", "Vendidas"], ["todas", "Todas"]]),
      lista("orden", [["oportunidad", "Mejor assessed / oferta"], ["precio", "Oferta más baja"], ["fecha", "Subasta más cercana"]]), cuenta);
    cuerpo = nodo("div", { className: "sc-cuerpo" });
    cuerpo.onscroll = () => {
      if (S.vista === "descubrir" && !S.cargando && S.lista.length < S.total && cuerpo.scrollTop > cuerpo.scrollHeight - cuerpo.clientHeight * 3) { S.pagina++; cargar(true); }
    };
    const tab = (v, t) => nodo("button", { type: "button", textContent: t, onclick: () => { if (v !== "registro") S.ids = null; ir(v); } });
    const tabs = [["descubrir", "Descubrir"], ["registro", "Registro"], ["mapa", "Mapa"], ["guardadas", "Guardadas"], ["buscar", "Buscar nuevas"]].map(([v, t]) => { const b = tab(v, t); b.dataset.v = v; return b; });
    seccion.append(nodo("div", { className: "sc-cab" }, nodo("h1", {}, "Tax Deed", nodo("small", { textContent: "Florida · Texas · Georgia" })), nodo("div", { className: "sc-tabs" }, tabs)),
      barraFiltros, cuerpo, nodo("div", { className: "sc-burbuja" }, boton("D", () => dolores(), "")));
    ir("descubrir");
  }

  window.SCRAPER = { abrir: () => { if (!armado) armar(); } };
})();
