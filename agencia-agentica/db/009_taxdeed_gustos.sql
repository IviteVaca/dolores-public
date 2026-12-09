-- "Me gusta" y "no me interesa" de cada persona sobre una propiedad de tax deed
alter table td_guardadas add column if not exists gusta boolean not null default false;
alter table td_guardadas add column if not exists descartada boolean not null default false;
