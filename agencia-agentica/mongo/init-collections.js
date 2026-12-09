// Colecciones, validadores e indices de la base "agencia" (idempotente: se puede volver a correr).
// Usa la conexion global `db` (como root). Embeddings: Amazon Titan Text Embeddings V2, 1024 dimensiones, coseno.
// Si se cambia de modelo hay que recrear los indices vectoriales (la dimension no se puede modificar).
// El validador exige fuente, fecha y verificado en cada campo de propiedad; que la clave exista en catalogo_campos
// lo comprueba la aplicacion.
const d = db.getSiblingDB("agencia");

const entero = { bsonType: ["int", "long"] };
const visibilidad3 = { enum: ["cliente", "interno", "confidencial"] };

function asegurar(nombre, esquema, indices) {
  const opts = { validator: { $jsonSchema: esquema }, validationLevel: "strict", validationAction: "error" };
  if (d.getCollectionNames().includes(nombre)) {
    d.runCommand(Object.assign({ collMod: nombre }, opts));
    print("coleccion actualizada: " + nombre);
  } else {
    d.createCollection(nombre, opts);
    print("coleccion creada: " + nombre);
  }
  indices.forEach((i) => d.getCollection(nombre).createIndex(i.keys, i.opts || {}));
}

const campoPropiedad = {
  bsonType: "object",
  required: ["valor", "fuente", "dato_al", "verificado"],
  properties: {
    unidad: { bsonType: "string" },
    fuente: { bsonType: "string" },
    dato_al: { bsonType: "date" },
    verificado: { bsonType: "bool" },
    nota: { bsonType: "string" },
  },
};

asegurar("propiedades_detalle", {
  bsonType: "object",
  required: ["propiedad_id", "tipo", "campos"],
  properties: {
    propiedad_id: entero,
    tipo: { enum: ["lote", "casa", "otro"] },
    campos: { bsonType: "object", additionalProperties: campoPropiedad },
    notas: { bsonType: "array", items: { bsonType: "object", required: ["texto", "ts"] } },
    media: { bsonType: "array", items: { bsonType: "object", required: ["s3_key"] } },
  },
}, [{ keys: { propiedad_id: 1 }, opts: { unique: true } }]);

asegurar("catalogo_campos", {
  bsonType: "object",
  required: ["clave", "etiqueta", "tipo_dato", "aplica_a", "visibilidad", "activo"],
  properties: {
    clave: { bsonType: "string", pattern: "^[a-z][a-z0-9_]{1,59}$" },
    etiqueta: { bsonType: "string" },
    tipo_dato: { enum: ["numero", "moneda", "texto", "fecha", "booleano", "lista"] },
    unidad: { bsonType: "string" },
    aplica_a: { bsonType: "array", minItems: 1, items: { enum: ["lote", "casa", "otro"] } },
    visibilidad: visibilidad3,
    activo: { bsonType: "bool" },
  },
}, [{ keys: { clave: 1 }, opts: { unique: true } }]);

asegurar("propiedades_publico", {
  bsonType: "object",
  required: ["propiedad_id", "campos"],
  properties: { propiedad_id: entero, campos: { bsonType: "object" } },
}, [{ keys: { propiedad_id: 1 }, opts: { unique: true } }]);

asegurar("transcripciones", {
  bsonType: "object",
  required: ["reunion_id", "texto_completo"],
  properties: { reunion_id: entero, texto_completo: { bsonType: "string" } },
}, [{ keys: { reunion_id: 1 }, opts: { unique: true } }]);

asegurar("resumenes_reunion", {
  bsonType: "object",
  required: ["reunion_id", "etiqueta", "resumen", "visibilidad"],
  properties: { reunion_id: entero, etiqueta: { bsonType: "string" }, resumen: { bsonType: "string" }, visibilidad: { enum: ["interno"] } },
}, [{ keys: { reunion_id: 1 }, opts: { unique: true } }, { keys: { etiqueta: 1 } }]);

asegurar("conocimiento", {
  bsonType: "object",
  required: ["marca", "visibilidad", "titulo", "contenido", "vigente"],
  properties: {
    marca: { enum: ["construccion", "investment", "associates", "global"] },
    visibilidad: visibilidad3,
    titulo: { bsonType: "string" },
    contenido: { bsonType: "string" },
    etiquetas: { bsonType: "array", items: { bsonType: "string" } },
    vigente: { bsonType: "bool" },
  },
}, [{ keys: { marca: 1, visibilidad: 1, vigente: 1, etiquetas: 1 } }]);

asegurar("feedback", {
  bsonType: "object",
  required: ["objetivo", "original", "correccion", "ts"],
  properties: { objetivo: { enum: ["etiqueta", "resumen", "respuesta"] }, ts: { bsonType: "date" } },
}, [{ keys: { objetivo: 1, ref_id: 1 } }]);

asegurar("mensajes_asistente", {
  bsonType: "object",
  required: ["canal", "rol", "contenido", "ts"],
  properties: { usuario_id: entero, usuario_ref: { bsonType: "string" }, canal: { enum: ["web", "telegram", "whatsapp"] }, rol: { enum: ["usuario", "asistente", "herramienta"] }, ts: { bsonType: "date" } },
}, [{ keys: { usuario_ref: 1, ts: -1 } }]);  // los mensajes se conservan; "limpiar" solo los oculta

asegurar("datos_cliente", {
  bsonType: "object",
  required: ["cliente_id"],
  properties: { cliente_id: entero },
}, [{ keys: { cliente_id: 1 }, opts: { unique: true } }]);

asegurar("digest_tendencias", {
  bsonType: "object",
  required: ["campo", "fecha", "hallazgos"],
  properties: { campo: { bsonType: "string" }, fecha: { bsonType: "date" }, hallazgos: { bsonType: "array" } },
}, [{ keys: { campo: 1, fecha: -1 } }]);

asegurar("cache_respuestas", {
  bsonType: "object",
  required: ["pregunta_normalizada", "respuesta", "marca", "visibilidad", "expira_en"],
  properties: { visibilidad: visibilidad3, expira_en: { bsonType: "date" } },
}, [{ keys: { expira_en: 1 }, opts: { expireAfterSeconds: 0 } }, { keys: { marca: 1, visibilidad: 1 } }]);

// ---- Indices vectoriales (mongot). Idempotente: solo crea el que falta. Tardan unos segundos en quedar READY.
function indiceVectorial(coleccion, nombre, filtros) {
  const c = d.getCollection(coleccion);
  if (c.getSearchIndexes().some((i) => i.name === nombre)) {
    print("indice vectorial ya existe: " + nombre);
    return;
  }
  c.createSearchIndex(nombre, "vectorSearch", {
    fields: [{ type: "vector", path: "embedding", numDimensions: 1024, similarity: "cosine" }]
      .concat(filtros.map((f) => ({ type: "filter", path: f }))),
  });
  print("indice vectorial creado: " + nombre);
}
indiceVectorial("conocimiento", "conocimiento_vec", ["marca", "visibilidad", "vigente"]);
indiceVectorial("resumenes_reunion", "resumenes_vec", ["etiqueta"]);
indiceVectorial("cache_respuestas", "cache_vec", ["marca", "visibilidad"]);

print("colecciones listas: " + d.getCollectionNames().length);
