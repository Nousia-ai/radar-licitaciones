# Decisiones y pendientes de la fase 1

## Decisiones que cambian el plan
- ComprasMX contesta 400, no 404, cuando un archivo no existe. Solo se tolera en enero y si ese año nunca se ha leído.
- Cada año se valida por separado. Primera lectura de 2026: mínimo 90,000 registros.
- Los criterios mal escritos no se aplican: se usa el último valor válido y se avisa.
- Una nota del Senado sin calendario no se trata como licitación nueva; se avisa una vez con su enlace.
- `POST /alertas` contesta 409 durante una corrida. n8n debe reintentar.
- Límite de memoria del contenedor: 1.5 GB (medido: hasta 592 MB de proceso y 170 MB temporales con dos años de datos).
- Un concurso sin fecha de apertura se da por cerrado a los 45 días.

## Comprobar al instalar
- Qué contesta el Diario Oficial en días inhábiles entre semana. Si no es un código 200, habría un aviso de falla falso.
- Descarga completa de ComprasMX desde el VPS y conteo de 139 (tolerancia 2).
- Nombres de las redes de Docker, construcción de la imagen, Python 3.12 y Postgres 17.

## Menores pendientes (de la revisión independiente)
- Palabras clave escritas sin comas se toman como una sola frase, sin aviso.
- Si una clave se repite en el archivo con partidas distintas, gana la última. No ocurre en los datos del 16-12-2026.
- Un concurso retirado del archivo sigue en el resumen semanal hasta su apertura.
- «Fecha límite» del Senado escrita como rango tomaría la primera fecha. Las tres notas reales no usan rango.
- Más de unas 120 fichas en un correo: Gmail podría recortarlo.

## Instalación en el VPS (17 dic 2026)
- Decisión: el radar usa su propia base Postgres 17 (`radar-db`, proyecto Docker `radar-soecic`) en lugar del Postgres compartido `postgresql-dfc6`. Motivo: Docker Manager de Hostinger no permite ejecutar comandos dentro de contenedores y no había credencial de administrador de ese Postgres; además así no se toca nada existente. Costo si es incorrecto: una base más que respaldar (≈25 MB de RAM).
- n8n llega al radar en `http://radar-soecic:8000` por la red `n8n_default`. Ningún puerto queda expuesto.
- Primera corrida: ComprasMX 95,947 filas, Senado sin licitaciones vigentes, Diario Oficial 15 notas; 6 concursos abiertos por resumir.
- Pendiente: endpoint de solo lectura para revisar conteos (p. ej. COINCIDE por año) sin acceso directo a la base.
