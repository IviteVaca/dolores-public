/* Tarjetas de propiedades de tax deed dentro del chat: foto aerea, datos, guardar, ficha y mapa. Uso interno. */
(() => {
  const css = `
  .fichas { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; align-self: stretch; }
  .ficha-td { border: 1px solid #ddb25b; border-radius: 14px; overflow: hidden; display: flex; flex-direction: column; min-width: 0; }
  .ficha-td .foto { aspect-ratio: 16 / 10; width: 100%; object-fit: cover; background: rgba(221,178,91,.15); display: flex; align-items: center; justify-content: center; color: var(--muted); font-size: .85rem; text-align: center; }
  .ficha-td .cuerpo { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 4px; font-size: .9rem; overflow-wrap: anywhere; }
  .ficha-td b { font-size: .95rem; } .ficha-td small { color: var(--muted); }
  .ficha-td .dato { display: flex; justify-content: space-between; gap: 8px; }
  .ficha-td .botones { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .ficha-td .botones a, .ficha-td .botones button, .vermapa { border: 1px solid #ddb25b; background: transparent; color: inherit; border-radius: 999px; padding: 5px 12px; font: inherit; font-size: .82rem; text-decoration: none; cursor: pointer; }
  .ficha-td .botones button.activa { background: #ddb25b; color: #0a0a0a; }
  .vermapa { align-self: flex-start; }
  .mapa-capa { position: fixed; inset: 0; z-index: 50; background: var(--bg, #fff); display: flex; flex-direction: column; }
  .mapa-capa header { display: flex; justify-content: space-between; align-items: center; padding: 10px 16px; }
  .mapa-capa .mapa { flex: 1; min-height: 0; }
  .leaflet-popup-content, .leaflet-control-layers { color: #0a0a0a; }`;
  document.head.append(Object.assign(document.createElement("style"), { textContent: css }));

  const nodo = (tag, props, ...hijos) => {
    const e = Object.assign(document.createElement(tag), props || {});
    hijos.flat().forEach((h) => { if (h != null && h !== false) e.append(h); });
    return e;
  };
  const dinero = (v) => (v == null ? "—" : "$" + Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 }));
  const aerea = (p) => {
    const d = 0.0007, dx = d * 1.6 / Math.cos((p.lat * Math.PI) / 180);
    return `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export?bbox=${p.lon - dx},${p.lat - d},${p.lon + dx},${p.lat + d}&bboxSR=4326&imageSR=3857&size=640,400&format=jpg&f=image`;
  };
  const enlace = (texto, href) => nodo("a", { href, target: "_blank", rel: "noopener noreferrer", textContent: texto });
  const seguro = (u) => /^https:\/\//i.test(u || "");

  function tarjeta(p) {
    const foto = p.lat != null
      ? nodo("img", { className: "foto", loading: "lazy", src: aerea(p), alt: "Vista aérea aproximada · Esri" })
      : nodo("div", { className: "foto", textContent: "Sin ubicación: lote sin dirección" });
    const dato = (k, v) => nodo("div", { className: "dato" }, nodo("span", { textContent: k }), nodo("strong", { textContent: v }));
    const guardar = nodo("button", { type: "button", textContent: p.favorita ? "★ Guardada" : "☆ Guardar", className: p.favorita ? "activa" : "" });
    guardar.onclick = async () => {
      guardar.disabled = true;
      try {
        await api({ accion: "tax_guardar", id: p.id, favorita: !p.favorita });
        p.favorita = !p.favorita;
        guardar.textContent = p.favorita ? "★ Guardada" : "☆ Guardar";
        guardar.className = p.favorita ? "activa" : "";
      } catch (e) { guardar.textContent = "No se pudo"; }
      guardar.disabled = false;
    };
    const direccion = p.direccion === "Sin dirección" ? null : p.direccion;
    return nodo("div", { className: "ficha-td" }, foto, nodo("div", { className: "cuerpo" },
      nodo("b", { textContent: `#${p.id} · ${p.direccion}` }),
      nodo("small", { textContent: `${p.condado} · ${p.estado_us} · Parcela ${p.parcel_id || "—"}` }),
      dato("Oferta inicial", dinero(p.oferta)),
      dato("Assessed value", dinero(p.avaluo)),
      p.veces ? dato("Assessed / oferta", p.veces + "×") : null,
      p.precio_venta != null ? dato("Vendida en", dinero(p.precio_venta)) : null,
      dato("Subasta", p.fecha_subasta || "—"),
      dato("Estado", p.estatus),
      dato("Inundación (FEMA)", p.riesgo || "sin revisar"),
      p.legal ? nodo("details", {}, nodo("summary", { textContent: "Descripción legal" }), nodo("small", { textContent: p.legal })) : null,
      nodo("div", { className: "botones" }, guardar,
        direccion ? enlace("Zillow", "https://www.zillow.com/homes/" + encodeURIComponent(direccion) + "_rb/") : null,
        p.lat != null ? enlace("Google Maps", `https://www.google.com/maps/search/?api=1&query=${p.lat},${p.lon}`) : null,
        seguro(p.url) ? enlace("Subasta", p.url) : null)));
  }

  let leaflet = null;
  const cargarLeaflet = () => leaflet || (leaflet = new Promise((ok, mal) => {
    document.head.append(nodo("link", { rel: "stylesheet", href: "vendor/leaflet.css" }));
    document.head.append(nodo("script", { src: "vendor/leaflet.js", onload: ok, onerror: () => { leaflet = null; mal(); } }));
  }));

  const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/";
  const capasMapa = (mapa, calles) => {
    const tesela = (ruta, extra) => L.tileLayer(ESRI + ruta + "/MapServer/tile/{z}/{y}/{x}", { maxZoom: 19, attribution: "Tiles © Esri", ...extra });
    const satelite = L.layerGroup([tesela("World_Imagery"), tesela("Reference/World_Transportation"), tesela("Reference/World_Boundaries_and_Places")]);
    let elegida = "Satélite";
    try { elegida = localStorage.getItem("mapa_capa") || elegida; } catch (e) {}
    (elegida === "Calles" ? calles : satelite).addTo(mapa);
    // zonas de inundacion oficiales de FEMA (NFHL): una imagen transparente por cada cuadro del mapa
    const Fema = L.TileLayer.extend({
      getTileUrl(c) {
        const lado = 40075016.6855785 / Math.pow(2, c.z), x = -20037508.3427892 + c.x * lado, y = 20037508.3427892 - c.y * lado;
        return `https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/export?bbox=${x},${y - lado},${x + lado},${y}&bboxSR=3857&imageSR=3857&size=256,256&format=png32&transparent=true&layers=show:28&f=image`;
      },
    });
    const fema = new Fema("", { minZoom: 12, maxZoom: 19, opacity: 0.75, attribution: "Inundación: FEMA NFHL" });
    const leyenda = L.control({ position: "bottomleft" });
    leyenda.onAdd = () => {
      const d = L.DomUtil.create("div", "leyenda-fema");
      d.style.cssText = "background:#fff;color:#0a0a0a;padding:8px 10px;border-radius:8px;font-size:12px;line-height:1.5;max-width:230px;box-shadow:0 1px 6px #0004";
      const pintar = () => {
        d.innerHTML = mapa.getZoom() < 12 ? "<b>FEMA</b><br>Acércate para ver las zonas de inundación."
          : '<b>Zonas FEMA</b><br><span style="color:#5fe3f5">■</span> Celeste: riesgo alto (1% al año)<br><span style="color:#ffb866">■</span> Naranja: moderado (0.2% al año)<br><span style="color:#f08a8a">▨</span> Rayado rosado: cauce de inundación<br><span style="color:#e8dc8a">■</span> Amarillo: sin estudiar<br>Sin color: riesgo bajo';
      };
      mapa.on("zoomend", pintar);
      pintar();
      return d;
    };
    mapa.on("overlayadd", (ev) => { if (ev.layer === fema) { leyenda.addTo(mapa); try { localStorage.setItem("mapa_fema", "1"); } catch (e) {} } });
    mapa.on("overlayremove", (ev) => { if (ev.layer === fema) { leyenda.remove(); try { localStorage.removeItem("mapa_fema"); } catch (e) {} } });
    L.control.layers({ "Satélite": satelite, "Calles": calles }, { "Inundación (FEMA)": fema }, { collapsed: false, position: "topright" }).addTo(mapa);
    try { if (localStorage.getItem("mapa_fema")) fema.addTo(mapa) && leyenda.addTo(mapa); } catch (e) {}
    mapa.on("baselayerchange", (ev) => { try { localStorage.setItem("mapa_capa", ev.name); } catch (e) {} });
  };

  async function abrirMapa(lista) {
    await cargarLeaflet();
    const caja = nodo("div", { className: "mapa" });
    const capa = nodo("div", { className: "mapa-capa" });
    const cerrar = nodo("button", { type: "button", className: "vermapa", textContent: "Cerrar" });
    cerrar.onclick = () => capa.remove();
    capa.append(nodo("header", {}, nodo("b", { textContent: `${lista.length} propiedades en el mapa` }), cerrar), caja);
    document.body.append(capa);
    const mapa = L.map(caja);
    capasMapa(mapa, L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap" }));
    const color = { Bajo: "#2e9e5b", Moderado: "#e0a02a", Alto: "#d0452f", "Imposible construir": "#7a1f1f" };
    const puntos = lista.map((p) => {
      L.circleMarker([p.lat, p.lon], { radius: 9, color: "#0a0a0a", weight: 1, fillColor: color[p.riesgo] || "#ddb25b", fillOpacity: 0.95 })
        .addTo(mapa).bindPopup(nodo("div", {}, nodo("b", { textContent: `#${p.id} ${p.direccion}` }), nodo("br"), `Oferta ${dinero(p.oferta)} · ${p.fecha_subasta || ""}`));
      return [p.lat, p.lon];
    });
    mapa.fitBounds(puntos, { padding: [40, 40], maxZoom: 16 });
  }

  window.TD = { nodo, dinero, aerea: (p, z, w, h) => {
    if (!z) return aerea(p);
    const dx = (z * (w / h)) / Math.cos((p.lat * Math.PI) / 180);
    return `${ESRI}World_Imagery/MapServer/export?bbox=${p.lon - dx},${p.lat - z},${p.lon + dx},${p.lat + z}&bboxSR=4326&imageSR=3857&size=${w},${h}&format=jpg&f=image`;
  }, capasMapa, cargarLeaflet };

  window.pintarFichas = (lista, donde) => {
    const conLugar = lista.filter((p) => p.lat != null);
    if (conLugar.length) {
      const ver = nodo("button", { type: "button", className: "vermapa", textContent: `🗺 Ver en el mapa (${conLugar.length})` });
      ver.onclick = () => abrirMapa(conLugar);
      donde.append(ver);
    }
    donde.append(nodo("div", { className: "fichas" }, lista.map(tarjeta)));
  };
})();
