# Generador y publicador de artículos

Este bot está separado de `publisher_bot`, que solo publica comentarios.
Consulta Pulse Trends (`trends.theroberts.io`), obtiene una fuente original,
guarda el enlace de Google Trends y genera artículos en inglés con OpenAI.

El modo predeterminado genera borradores. La publicación directa es opcional y
requiere una cuenta con permiso `Publisher`.

## Instalación

```bash
cd /home/parallels/Desktop/comment_bot/article_creator
python3 -m pip install -r requirements.txt
# Edita únicamente el .env común de bot_kali; no copies la plantilla aquí.
```

Configura `OPENAI_API_KEY` y, opcionalmente, `OPENAI_MODEL`. Si la clave está
en el `.env` del directorio raíz, el bot también puede leerla desde allí.

## Categoría y límite diario

La categoría predeterminada de este bot es `health`, tanto para la sección
editorial como para la consulta de tendencias.

`--trend-category` es la categoría usada para buscar tendencias en Pulse
Trends. No es la misma lista: Pulse acepta `news`, `health`, `business`,
`technology`, `sports`, `entertainment`, `lifestyle` y `all`.

`--limit` controla cuántos artículos intenta generar en esa ejecución.
`--daily-limit` establece el máximo diario. El estado se guarda en
`creator_state.json` y se reinicia automáticamente al cambiar la fecha UTC.

## Generar borradores

```bash
python3 article_creator.py \
  --engine bing \
  --country US \
  --region all \
  --category health \
  --trend-category health \
  --period day \
  --limit 1 \
  --daily-limit 2
```

Los borradores se guardan como JSON en `drafts/<slug>.json`. Incluyen la
tendencia, la fuente original, la URL de Google Trends y todos los campos
editoriales que usa el artículo: `title`, `title_2`, `subtitle`,
`tag_1`, `tag_2`, `content_html` y `fact_check_notes`.

`--region all` es la opción segura para Estados Unidos. Pulse Trends solo
acepta sus regiones configuradas; por ejemplo `CA`, `FL`, `IL`, `NY`, `TX` y
`WA`. `AR` no es una región válida en ese servicio.

## Ejecución constante

Comando recomendado para mantener el bot ejecutándose, publicar artículos
nuevos y revisar tendencias cada hora:

```bash
python3 article_creator.py \
  --base-url https://fayettevillethepeoplevoice.com \
  --publisher-account publisher_account.txt \
  --publish \
  --engine bing \
  --country US \
  --region all \
  --category health \
  --trend-category health \
  --period day \
  --limit 1 \
  --watch \
  --interval-minutes 60
```

En modo `--watch` no se aplica `--daily-limit`. El bot guarda las tendencias
procesadas en `creator_state.json`, omite las que ya generó y vuelve a intentar
las fuentes que fallaron. Para detenerlo, usa `Ctrl+C`.

## Publicar directamente

Crea un archivo privado con exactamente una cuenta Publisher:

```text
publisher@example.com|password
```

Por ejemplo, `publisher_account.txt`. No compartas ni subas ese archivo.

```bash
python3 article_creator.py \
  --base-url https://fayettevillethepeoplevoice.com \
  --publisher-account publisher_account.txt \
  --publish \
  --engine bing \
  --country US \
  --region all \
  --category health \
  --trend-category health \
  --period day \
  --limit 1 \
  --daily-limit 2
```

El modo `--publish` usa `POST /api/v1/posts`. Si la cuenta no tiene permiso
Publisher, la API responderá `403 Publisher permission is required`.

Al publicar, el bot envía los campos compatibles con el formulario de artículos:
titular principal, titular corto, subtítulo; dos etiquetas; contenido
HTML; categoría; URL; imagen y sección informativa. La API no acepta
`is_sponsored`, `sponsor_name` ni `published`
en este endpoint; por eso el bot no los envía y deja que el servidor determine
el estado del artículo.

El resumen se envía en `subtitle` y también en `subtitle_2`. La respuesta de la
API puede mostrar `subtitle`, pero los artículos existentes del sitio utilizan
`subtitle_2` como el campo visible del subtítulo.
