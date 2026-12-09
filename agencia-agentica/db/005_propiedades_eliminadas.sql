-- "Borrar" una propiedad la oculta sin perderla: se puede deshacer y no rompe contratos ni historial.
alter table propiedades add column if not exists eliminada_en timestamptz;
comment on column propiedades.eliminada_en is 'Si tiene fecha, la propiedad fue borrada por una persona: no se lista ni se cuenta.';
