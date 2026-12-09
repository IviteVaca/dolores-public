-- Rol del CRM web (consola de administracion). Diferente al del asistente: puede editar todo y borrar solo
-- donde un error humano es facil de cometer y el dato no es historico. La bitacora solo se agrega.
create role rol_crm nologin;
grant usage on schema public to rol_crm;
grant select, insert, update on all tables in schema public to rol_crm;
revoke update on bitacora from rol_crm;
grant delete on tareas, interacciones, etiquetas, documentos, cliente_servicios to rol_crm;
grant usage on all sequences in schema public to rol_crm;

alter default privileges in schema public grant select, insert, update on tables to rol_crm;
alter default privileges in schema public grant usage on sequences to rol_crm;
