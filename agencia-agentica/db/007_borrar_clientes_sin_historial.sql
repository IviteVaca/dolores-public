-- Desde la consola se puede borrar un cliente creado por error. Las llaves foraneas impiden borrar uno que ya tenga
-- reuniones, contratos, tareas u otros registros: ese se marca como inactivo.
grant delete on clientes to rol_crm;
