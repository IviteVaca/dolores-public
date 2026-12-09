-- Contactos: personas que NO son clientes (todavia o nunca): prospectos, proveedores, aliados, equipo, otros.
-- Cuando un contacto compra se convierte en cliente y queda enlazado (cliente_id).
create table contactos (
  id             bigint generated always as identity primary key,
  nombre         text not null,
  tipo           text not null default 'otro' check (tipo in ('prospecto', 'proveedor', 'aliado', 'agente_comercial', 'equipo', 'otro')),
  email          text,
  telefono       text,
  empresa        text,
  cargo          text,
  pais           text,
  idioma         text not null default 'es',
  marca_id       bigint references marcas (id),
  cliente_id     bigint references clientes (id),
  notas          text,
  creado_en      timestamptz not null default now(),
  actualizado_en timestamptz not null default now()
);
create index on contactos (lower(nombre));
create index on contactos (lower(email));
create trigger contactos_actualizado before update on contactos for each row execute function set_actualizado_en();

grant select, insert, update on contactos to rol_asistente_interno, rol_crm;
grant delete on contactos to rol_crm;
