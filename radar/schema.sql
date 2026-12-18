create table if not exists concursos (
  id bigint generated always as identity primary key,
  fuente text not null, clave text not null, numero text not null,
  titulo text not null, descripcion text not null, institucion text not null,
  orden_gobierno text not null, estado text not null, tipo_elemento text not null,
  tipo_procedimiento text not null, partidas text[] not null, participacion text not null,
  estatus text not null, publicado timestamptz, aclaraciones timestamptz,
  apertura timestamptz, fallo timestamptz, limite_bases date, url text not null,
  primera_vez timestamptz not null, ultima_vez timestamptz not null,
  unique (fuente, clave)
);
create table if not exists cambios (
  id bigint generated always as identity primary key,
  concurso_id bigint not null references concursos(id),
  campo text not null, antes text, despues text, detectado timestamptz not null
);
create index if not exists cambios_concurso on cambios (concurso_id, detectado);
create table if not exists criterios (
  nombre text primary key, valor text not null, ultimo_valido text not null, descripcion text not null
);
create table if not exists evaluaciones (
  concurso_id bigint primary key references concursos(id),
  resultado text not null, motivo text not null, ia jsonb, evaluado timestamptz not null
);
create index if not exists evaluaciones_resultado on evaluaciones (resultado);
create table if not exists alertas (
  id bigint generated always as identity primary key,
  tipo text not null, asunto text not null, html text not null,
  fallas text[] not null default '{}',
  preparada timestamptz not null, enviada timestamptz
);
create table if not exists alerta_concursos (
  alerta_id bigint not null references alertas(id),
  concurso_id bigint not null references concursos(id),
  motivo text not null, primary key (alerta_id, concurso_id)
);
create table if not exists corridas (
  id bigint generated always as identity primary key,
  inicio timestamptz not null, fin timestamptz, fuente text not null,
  ok boolean not null, leidos jsonb not null default '{}', error text,
  avisos text[] not null default '{}'
);
insert into criterios (nombre, valor, ultimo_valido, descripcion) select n, v, v, d from (values
  ('estados', 'Ciudad de México, México, Puebla, Tlaxcala, Hidalgo, Morelos, Querétaro', 'Estados donde SOECIC puede participar. No aplica al Senado.'),
  ('tipos', 'Licitación pública', 'Tipos de procedimiento.'),
  ('partidas', '216, 271, 274, 275', 'Con qué números empieza la partida presupuestal. 216 limpieza; 271, 274 y 275 vestuario, textiles y blancos.'),
  ('partidas_excluidas', '35', 'Partidas que se descartan cuando solo coincide una palabra. 35 son servicios. Puede ir vacío.'),
  ('palabras', 'limpieza, jarcería, jarciería, detergente, papel higiénico, uniformes, vestuario, blancos', 'Palabras que mandan un concurso a Revisar.'),
  ('exclusiones', 'servicio de limpieza, servicio integral de limpieza, mantenimiento, desazolve', 'Frases del título que descartan un concurso encontrado por palabra. Puede ir vacío.'),
  ('dias_minimos', '3', 'Días que deben faltar para la apertura para avisar de un concurso nuevo.')
) t(n, v, d) where not exists (select 1 from criterios);
