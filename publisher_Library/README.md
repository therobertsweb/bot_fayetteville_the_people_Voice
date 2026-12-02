# Generador y publicador de artículos promocionales

Este bot está separado de `publisher_bot`, que solo publica comentarios.
Consulta por defecto los eventos futuros de Fayetteville Public Library
(`faylib.org/events`), filtra los que ya terminaron y genera artículos
promocionales en inglés con OpenAI. También conserva, como modo alternativo,
el flujo anterior basado en Pulse Trends.

El modo predeterminado genera borradores. La publicación directa es opcional y
requiere una cuenta con permiso `Publisher`.

## Instalación

```bash
cd /home/parallels/Desktop/Bot_libraryEvents/publisher_Library
python3 -m pip install -r requirements.txt
# Edita únicamente el .env común de bot_kali; no copies la plantilla aquí.
```

Configura `OPENAI_API_KEY` y, opcionalmente, `OPENAI_MODEL`. Si la clave está
en el `.env` del directorio raíz, el bot también puede leerla desde allí.

## Flujo de eventos

La fuente predeterminada es `events`. El bot consulta el feed JSON oficial de
Faylib, no depende del HTML renderizado del calendario y usa la zona horaria
`America/Chicago`.

Para cada evento se obtienen:

- título y subtítulo del evento;
- fecha, hora, ubicación y sala;
- descripción oficial;
- enlace de registro, cuando existe;
- imagen del calendario oficial.

Los eventos cuyo `event_end` ya pasó se descartan. Los borradores se guardan
como JSON en `drafts/<slug>.json` e incluyen la información del evento, la
fuente y los campos editoriales `title`, `title_2`, `subtitle`, `tag_1`,
`tag_2`, `content_html` y `fact_check_notes`.

## Generar borradores de eventos

```bash
python3 article_creator.py \
  --source events \
  --category community \
  --event-days 90 \
  --limit 1 \
  --daily-limit 2
```

`--event-days` define cuántos días futuros se solicitan al calendario de
Faylib. `--limit` controla cuántos artículos intenta generar en esa ejecución.
`--daily-limit` establece el máximo diario cuando no se usa `--watch`.

El estado se guarda en `creator_state.json` y se reinicia automáticamente al
cambiar la fecha UTC. En modo `--watch`, los IDs de los eventos ya procesados
se guardan en `processed_events` para evitar artículos duplicados.

## Publicar eventos automáticamente

Para publicar directamente, crea `publisher_account.txt` con una sola cuenta
Publisher:

```bash
publisher@example.com|password
```

No compartas ni subas este archivo.

```bash
python3 article_creator.py \
  --source events \
  --base-url https://fayettevillethepeoplevoice.com \
  --publisher-account publisher_account.txt \
  --publish \
  --category community \
  --event-days 90 \
  --limit 1 \
  --watch \
  --interval-minutes 60
```

En modo `--watch` el bot revisa el calendario cada cierto tiempo y no aplica
`--daily-limit`. Para detenerlo, usa `Ctrl+C`.

## Límites y opciones principales

| Opción | Predeterminado | Función |
|---|---:|---|
| `--source` | `events` | Usa `events` para Faylib o `trends` para Pulse Trends |
| `--category` | `community` | Categoría editorial del artículo |
| `--event-days` | `90` | Días futuros consultados en Faylib |
| `--limit` | `1` | Artículos intentados por ejecución |
| `--daily-limit` | `1` | Máximo diario fuera de `--watch` |
| `--watch` | desactivado | Repite la consulta automáticamente |
| `--interval-minutes` | `60` | Minutos entre consultas en `--watch` |
| `--publish` | desactivado | Publica en vez de guardar solo borradores |

## Modo alternativo: Pulse Trends

Para usar el flujo anterior basado en tendencias:

```bash
python3 article_creator.py \
  --source trends \
  --engine bing \
  --country US \
  --region all \
  --category health \
  --trend-category health \
  --period day \
  --limit 1 \
  --daily-limit 2
```

`--trend-category` acepta `all`, `news`, `sports`, `technology`,
`entertainment`, `health`, `business` y `lifestyle`. `--region all` es la
opción segura para Estados Unidos; Pulse Trends solo acepta sus regiones
configuradas.

## Publicación

El modo `--publish` usa `POST /api/v1/posts`. Si la cuenta no tiene permiso
Publisher, la API responderá `403 Publisher permission is required`.

Al publicar, el bot envía el titular principal, titular corto, subtítulo,
etiquetas, contenido HTML, categoría, URL, imagen y sección informativa. La
API no acepta `is_sponsored`, `sponsor_name` ni `published` en este endpoint;
el servidor determina el estado del artículo.

El resumen se envía en `subtitle` y también en `subtitle_2`, porque los
artículos existentes del sitio utilizan `subtitle_2` como campo visible.

## Recuperación

Reutiliza borradores locales por ID de evento. Los nuevos eventos usan URLs estables por ID; se ajustan los campos a los límites de la API. Los conflictos 409 y envíos inciertos se conservan en `blocked_events` para revisar el artículo remoto sin reenvíos automáticos.
