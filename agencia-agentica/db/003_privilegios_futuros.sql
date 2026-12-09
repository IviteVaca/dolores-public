-- Las tablas que se creen en migraciones futuras heredan los mismos permisos del asistente interno
-- (leer, insertar, actualizar; nunca borrar). Las migraciones corren como administrador.
alter default privileges in schema public grant select, insert, update on tables to rol_asistente_interno;
alter default privileges in schema public grant usage on sequences to rol_asistente_interno;

-- Los indices de busqueda frecuente del asistente
create index if not exists clientes_nombre_lower_idx on clientes (lower(nombre));
