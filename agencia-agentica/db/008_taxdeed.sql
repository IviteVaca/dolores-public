-- TaxDeed: ids y datos estrictos del scraper. El detalle flexible va en Mongo (td_detalle, td_sampling) y las fotos en S3.
-- Nada se borra: redimidas, vendidas y subastas pasadas se conservan para las metricas.
create table if not exists td_propiedades (
  id              bigint generated always as identity primary key,
  condado         text not null,
  aid             text not null,
  estado_us       text,
  parcel_id       text,
  case_number     text,
  direccion       text,
  fecha_subasta   date,
  opening_bid     numeric(14,2),
  assessed        numeric(14,2),
  estatus         text not null default 'Activa',
  precio_venta    numeric(14,2),
  comprador_tipo  text,
  primera_vez     timestamptz,
  ultima_vez      timestamptz,
  ultima_revision timestamptz,
  unique (condado, aid)
);
create index if not exists td_prop_fecha_idx on td_propiedades (fecha_subasta);
create index if not exists td_prop_estatus_idx on td_propiedades (estatus, estado_us, condado);

-- cada cambio de una propiedad (activa -> redimida / vendida / cancelada...)
create table if not exists td_historial (
  id      bigint generated always as identity primary key,
  condado text not null,
  aid     text not null,
  cuando  timestamptz not null,
  campo   text not null,
  antes   text,
  despues text,
  unique (condado, aid, cuando, campo)
);

-- cada corrida del scraper
create table if not exists td_barridos (
  id        bigint generated always as identity primary key,
  cuando    timestamptz not null,
  tipo      text,
  estado_us text,
  condado   text not null,
  desde     date,
  hasta     date,
  estatus   text,
  nuevas    int,
  vistas    int,
  cambios   int,
  unique (cuando, condado, tipo)
);

-- propiedades que una persona guarda o marca como revisadas (se desmarca, no se borra)
create table if not exists td_guardadas (
  propiedad_id bigint not null references td_propiedades (id),
  usuario      text not null,
  favorita     boolean not null default false,
  revisada     boolean not null default false,
  nota         text,
  actualizada  timestamptz not null default now(),
  primary key (propiedad_id, usuario)
);

-- metricas por condado: cuanto se redime, cuanto se vende y a que precio
create or replace view td_metricas_condado as
select estado_us, condado,
       count(*)                                                       as propiedades,
       count(*) filter (where estatus = 'Redimida')                   as redimidas,
       count(*) filter (where estatus = 'Vendida')                    as vendidas,
       count(*) filter (where estatus = 'Subasta pasada')             as sin_resultado,
       round(100.0 * count(*) filter (where estatus = 'Redimida')
             / nullif(count(*) filter (where estatus in ('Redimida', 'Vendida')), 0), 1) as pct_redimida_vs_cerradas,
       round(avg(precio_venta) filter (where estatus = 'Vendida'), 2) as venta_promedio,
       round(avg(precio_venta / nullif(opening_bid, 0)) filter (where estatus = 'Vendida'), 2) as veces_sobre_oferta_inicial,
       round(avg(precio_venta / nullif(assessed, 0)) filter (where estatus = 'Vendida'), 2)    as veces_sobre_avaluo
from td_propiedades
group by estado_us, condado;

grant select on td_metricas_condado to rol_asistente_interno, rol_crm;
