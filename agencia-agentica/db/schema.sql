-- Agencia agentica: esquema relacional (PostgreSQL 16).
-- Ejecutar UNA vez sobre una base vacia:  psql -v ON_ERROR_STOP=1 -f schema.sql
-- Lo que cambia por propiedad (impuestos, HOA, notas, campos nuevos) NO va aqui: vive en MongoDB (propiedades_detalle).
-- No se guardan SSN, ITIN, datos bancarios ni de salud: los captura un humano.

begin;

create function set_actualizado_en() returns trigger
language plpgsql as $$
begin
  new.actualizado_en = now();
  return new;
end $$;

-- ---------------------------------------------------------------- personas y accesos
create table marcas (
  id     bigint generated always as identity primary key,
  slug   text not null unique check (slug in ('construccion', 'investment', 'associates')),
  nombre text not null,
  activa boolean not null default true
);

create table usuarios (
  id               bigint generated always as identity primary key,
  nombre           text not null,
  rol              text not null check (rol in ('duena', 'ingeniero', 'cliente')),
  telegram_user_id bigint unique,
  whatsapp         text unique,
  puede_aprobar    boolean not null default false,
  avisa_a_directora     boolean not null default false,  -- si aprueba esta persona, hay que avisar a Directora
  activo           boolean not null default true,
  creado_en        timestamptz not null default now()
);

create table licencias (
  id         bigint generated always as identity primary key,
  usuario_id bigint not null references usuarios (id),
  tipo       text not null,
  estado_us  char(2) not null,
  numero     text,
  activa     boolean not null default true,
  vence_en   date,
  unique (usuario_id, tipo, estado_us)
);

create table aliados (
  id                 bigint generated always as identity primary key,
  nombre             text not null,
  area               text not null check (area in ('legal', 'contable')),
  organizacion       text,
  autoriza_reuniones boolean not null default false,
  calendario_ref     text,
  activo             boolean not null default true
);
comment on table aliados is 'Nunca se mencionan a clientes: los servicios se presentan como de Directora.';

create table agentes_comerciales (
  id                bigint generated always as identity primary key,
  nombre            text not null,
  contacto          text,
  comision_fija_usd numeric(12, 2) check (comision_fija_usd >= 0),
  activo            boolean not null default true
);

create table bitacora (
  id         bigint generated always as identity primary key,
  ts         timestamptz not null default now(),
  actor      text not null,   -- 'agente:<nombre>' o 'usuario:<id>'
  accion     text not null,
  entidad    text,
  entidad_id text,
  detalle    jsonb
);
create index on bitacora (entidad, entidad_id);
create index on bitacora (ts desc);

-- ---------------------------------------------------------------- nucleo de clientes
create table etiquetas (
  id          bigint generated always as identity primary key,
  tipo        text not null check (tipo in ('reunion', 'tema', 'intencion')),
  nombre      text not null,
  descripcion text,
  marca_id    bigint references marcas (id),
  activa      boolean not null default true
);
comment on table etiquetas is 'Lista cerrada: el clasificador escoge de aqui, nadie inventa etiquetas.';
create unique index etiquetas_unica on etiquetas (tipo, lower(nombre), coalesce(marca_id, 0));

create table productos (
  id                 bigint generated always as identity primary key,
  marca_id           bigint not null references marcas (id),
  nombre             text not null,
  categoria          text not null check (categoria in ('lote', 'taxdeed', 'seguro', 'legal', 'contable', 'credito', 'otro')),
  visible_a_clientes boolean not null default true,
  vendible_hoy       boolean not null default true,
  requiere_humano    boolean not null default false,
  estados_us         text[] not null default '{}',
  unique (marca_id, nombre)
);

create table clientes (
  id                      bigint generated always as identity primary key,
  nombre                  text not null,
  email                   text,
  telefono                text,
  pais                    text,
  idioma                  text not null default 'es',
  marca_origen_id         bigint references marcas (id),
  agente_comercial_id     bigint references agentes_comerciales (id),
  etapa                   text not null default 'nuevo'
                          check (etapa in ('nuevo', 'contactado', 'listo_reunion', 'cliente', 'inactivo')),
  canal_origen            text,
  consentimiento_contacto boolean not null default false,
  consentimiento_en       timestamptz,
  stop_marketing          boolean not null default false,
  creado_en               timestamptz not null default now(),
  check (email is not null or telefono is not null)
);
create index on clientes (marca_origen_id);
create index on clientes (etapa);
create index on clientes (lower(email));

create table cliente_servicios (
  id          bigint generated always as identity primary key,
  cliente_id  bigint not null references clientes (id) on delete cascade,
  producto_id bigint not null references productos (id),
  estado      text not null default 'interesado' check (estado in ('interesado', 'activo', 'finalizado')),
  desde       date,
  hasta       date
);
create index on cliente_servicios (cliente_id);

create table interacciones (
  id           bigint generated always as identity primary key,
  cliente_id   bigint not null references clientes (id),
  marca_id     bigint references marcas (id),
  canal        text not null check (canal in ('whatsapp', 'correo', 'telegram', 'llamada')),
  direccion    text not null check (direccion in ('entrante', 'saliente')),
  resumen      text,
  atendido_por text,   -- 'agente' o 'usuario:<id>'
  ocurrio_en   timestamptz not null default now()
);
create index on interacciones (cliente_id, ocurrio_en desc);

-- ---------------------------------------------------------------- operacion
create table reuniones (
  id                      bigint generated always as identity primary key,
  cliente_id              bigint not null references clientes (id),
  marca_id                bigint references marcas (id),
  atiende_usuario_id      bigint references usuarios (id),
  etiqueta_id             bigint references etiquetas (id),
  inicio                  timestamptz not null,
  duracion_min            integer check (duracion_min > 0),
  calendar_event_id       text,
  meet_url                text,
  estado                  text not null default 'agendada'
                          check (estado in ('agendada', 'realizada', 'no_asistio', 'cancelada')),
  consentimiento_grabacion boolean not null default false,
  resumen_corto           text,
  transcripcion_id        text   -- ObjectId (hex) del documento en Mongo transcripciones
);
create index on reuniones (cliente_id);
create index on reuniones (inicio);

create table tareas (
  id           bigint generated always as identity primary key,
  titulo       text not null,
  descripcion  text,
  estado       text not null default 'pendiente' check (estado in ('pendiente', 'en_curso', 'bloqueada', 'completada')),
  prioridad    text not null default 'media' check (prioridad in ('baja', 'media', 'alta', 'urgente')),
  vence_en     timestamptz,
  asignado_a   bigint references usuarios (id),
  cliente_id   bigint references clientes (id),
  reunion_id   bigint references reuniones (id),
  creada_por   text not null,   -- 'agente:<nombre>' o 'usuario:<id>'
  creado_en    timestamptz not null default now(),
  completada_en timestamptz
);
create index on tareas (estado, vence_en);
create index on tareas (asignado_a);

create table aprobaciones (
  id                   bigint generated always as identity primary key,
  tipo                 text not null check (tipo in ('publicacion', 'gasto', 'descuento', 'otro')),
  descripcion          text not null,
  payload              jsonb,
  solicitada_por_agente text not null,
  solicitada_en        timestamptz not null default now(),
  expira_en            timestamptz not null default now() + interval '12 hours',  -- pasada la fecha, queda en_espera (no se rechaza)
  estado               text not null default 'pendiente'
                       check (estado in ('pendiente', 'aprobada', 'rechazada', 'en_espera')),
  resuelta_por         bigint references usuarios (id),
  resuelta_en          timestamptz,
  directora_avisada         boolean not null default false,
  check (estado not in ('aprobada', 'rechazada') or (resuelta_por is not null and resuelta_en is not null))
);
create index on aprobaciones (estado, expira_en);

-- ---------------------------------------------------------------- propiedades (nucleo estable)
create table propiedades (
  id                bigint generated always as identity primary key,
  tipo              text not null default 'lote' check (tipo in ('lote', 'casa', 'otro')),
  marca_vendedora_id bigint not null references marcas (id),
  titular           text not null,
  estado            text not null default 'disponible' check (estado in ('disponible', 'apartado', 'vendido', 'retirado')),
  referencia        text unique,
  estado_us         char(2),
  condado           text,
  precio_lista      numeric(12, 2) check (precio_lista >= 0),
  precio_contado    numeric(12, 2) check (precio_contado >= 0),
  entrada_usd       numeric(12, 2) check (entrada_usd >= 0),
  tasa_pct          numeric(5, 2) check (tasa_pct >= 0),
  plazo_max_meses   integer check (plazo_max_meses > 0),
  actualizado_en    timestamptz not null default now()
);
comment on table propiedades is 'Solo lo estable que se cruza con contratos y pagos. El resto de campos vive en Mongo propiedades_detalle (mismo id).';
create index on propiedades (estado);
create index on propiedades (marca_vendedora_id);
create index on propiedades (estado_us, condado);
create trigger propiedades_actualizado before update on propiedades
  for each row execute function set_actualizado_en();

create table propiedad_internos (
  propiedad_id       bigint primary key references propiedades (id) on delete cascade,
  origen_adquisicion text check (origen_adquisicion in ('subasta', 'compra', 'otro')),
  costo_adquisicion  numeric(12, 2) check (costo_adquisicion >= 0),
  fecha_adquisicion  date,
  precio_minimo      numeric(12, 2) check (precio_minimo >= 0),
  notas_internas     text
);
comment on table propiedad_internos is 'CONFIDENCIAL: origen en subasta y precio minimo. El rol de atencion a clientes no tiene acceso.';

-- ---------------------------------------------------------------- conocimiento y reglas
create table documentos (
  id         bigint generated always as identity primary key,
  marca_id   bigint references marcas (id),
  titulo     text not null,
  tipo       text not null check (tipo in ('contrato', 'guion', 'manual', 'faq', 'otro')),
  s3_key     text not null unique,
  visibilidad text not null default 'interno' check (visibilidad in ('cliente', 'interno')),
  etiqueta_ids bigint[] not null default '{}',
  version    integer not null default 1,
  estado     text not null default 'vigente' check (estado in ('vigente', 'obsoleto')),
  subido_por bigint references usuarios (id),
  indexado   boolean not null default false,
  creado_en  timestamptz not null default now()
);

create table reglas (
  id         bigint generated always as identity primary key,
  marca_id   bigint references marcas (id),
  tipo       text not null check (tipo in ('no_mencionar', 'palabra_prohibida', 'tema_prohibido', 'tope', 'disclaimer')),
  clave      text not null,
  valor      jsonb,
  visibilidad text not null default 'interno' check (visibilidad in ('cliente', 'interno')),
  vigente    boolean not null default true
);
create unique index reglas_unica on reglas (coalesce(marca_id, 0), tipo, clave);

-- ---------------------------------------------------------------- ventas
create table contratos (
  id                  bigint generated always as identity primary key,
  propiedad_id        bigint not null references propiedades (id),
  cliente_id          bigint not null references clientes (id),
  agente_comercial_id bigint references agentes_comerciales (id),
  firmado_en          date,
  precio_final        numeric(12, 2) check (precio_final >= 0),
  entrada_usd         numeric(12, 2) check (entrada_usd >= 0),
  tasa_pct            numeric(5, 2) check (tasa_pct >= 0),
  plazo_meses         integer check (plazo_meses > 0),
  estado              text not null default 'activo'
                      check (estado in ('activo', 'completado', 'terminado_mora', 'cancelado')),
  prorroga_autorizada boolean not null default false,
  contrato_s3_key     text
);
create unique index contratos_un_activo_por_propiedad on contratos (propiedad_id) where estado = 'activo';
create index on contratos (cliente_id);

create table pagos (
  id          bigint generated always as identity primary key,
  contrato_id bigint not null references contratos (id),
  tipo        text not null check (tipo in ('entrada', 'cuota', 'extra')),
  vence_en    date not null,
  pagado_en   date,
  monto_usd   numeric(12, 2) not null check (monto_usd >= 0),
  metodo      text check (metodo in ('transferencia', 'cheque', 'title', 'otro')),
  estado      text not null default 'pendiente' check (estado in ('pendiente', 'pagado', 'vencido')),
  check (estado <> 'pagado' or pagado_en is not null)
);
create index on pagos (estado, vence_en);
create index on pagos (contrato_id);

create table comisiones (
  id                  bigint generated always as identity primary key,
  contrato_id         bigint not null references contratos (id),
  agente_comercial_id bigint not null references agentes_comerciales (id),
  monto_usd           numeric(12, 2) not null check (monto_usd >= 0),
  estado              text not null default 'pendiente' check (estado in ('pendiente', 'pagada')),
  pagada_en           date,
  check (estado <> 'pagada' or pagada_en is not null)
);
comment on table comisiones is 'CONFIDENCIAL: el rol de atencion a clientes no tiene acceso.';

-- Fase 2: agente de subastas
create table evaluaciones_subasta (
  id             bigint generated always as identity primary key,
  ref_externa    text,   -- id del registro en taxdeed-saas
  estado_us      char(2),
  condado        text,
  fecha_subasta  date,
  valor_inicial  numeric(12, 2),
  valor_mercado  numeric(12, 2),
  roi_estimado   numeric(7, 2),
  riesgo_fema    text check (riesgo_fema in ('nulo', 'bajo', 'medio', 'alto', 'desconocido')),
  gravamenes     text,
  veredicto      text check (veredicto in ('recomendar', 'descartar', 'revisar')),
  motivo         text,
  pdf_s3_key     text,
  entregada_a    bigint[] not null default '{}',   -- usuarios.id
  creado_en      timestamptz not null default now()
);

-- ---------------------------------------------------------------- roles
-- Roles sin login: el usuario de la aplicacion se crea aparte (con su secreto en Secrets Manager) y se agrega como miembro.
create role rol_asistente_interno nologin;
create role rol_atencion_cliente nologin;

grant usage on schema public to rol_asistente_interno, rol_atencion_cliente;

-- Asistente interno (Directora y Revisor): lee todo, inserta y actualiza, nunca borra. La bitacora solo se agrega.
grant select on all tables in schema public to rol_asistente_interno;
grant insert, update on all tables in schema public to rol_asistente_interno;
revoke update on bitacora from rol_asistente_interno;
grant usage on all sequences in schema public to rol_asistente_interno;

-- Atencion a clientes (fase siguiente): sin permisos sobre las tablas a proposito.
-- Se le daran solo vistas v_*_cliente, nunca propiedad_internos, comisiones, aliados, reglas ni bitacora.

commit;
