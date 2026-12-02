# Publisher de The People's Voice

Adaptación del `publisher_entertainment` incluido en este proyecto. Lee los artículos
de **https://thepeoplesvoice.tv/feed/**, abre su contenido, obtiene una imagen
verificable y genera una versión original en inglés con OpenAI.

La publicación usa la misma API y los mismos campos editoriales del publisher
original: **https://fayettevillethepeoplevoice.com/api/v1/posts**. The People's Voice
es la fuente; Fayetteville es el destino. Este bot no utiliza Pulse Trends.

La categoría predeterminada del destino es `news`. Puedes cambiarla con `--category`
a una categoría aceptada por tu servidor. El texto generado distingue las afirmaciones
de la fuente de los hechos comprobados y guarda las limitaciones en `fact_check_notes`.

## Preparación

```bash
cd /home/parallels/Desktop/conspiration_bot/publisher_conspiration
python3 -m pip install -r requirements.txt
# Edita únicamente el .env común de bot_kali; no copies la plantilla aquí.
cp publisher_account.example.txt publisher_account.txt
```

Configura `OPENAI_API_KEY` y `OPENAI_MODEL` en `.env`. Para publicar, introduce
una cuenta con permiso Publisher en `publisher_account.txt`, en formato
`email|password`. No necesitas una cuenta de thepeoplesvoice.tv para leer su RSS.

También puedes reutilizar los archivos del publisher existente mediante
`--env-file ../publisher_entertainment/.env` y
`--publisher-account ../publisher_entertainment/publisher_account.txt`.
Las credenciales no se copian automáticamente al nuevo bot.

## Comprobar la fuente

```bash
python3 article_creator.py --list-only
```

Este comando muestra el RSS sin usar OpenAI, iniciar sesión, crear borradores
ni modificar el historial.

## Generar un borrador

Reutilizando la configuración del publisher existente:

```bash
python3 article_creator.py \
  --env-file ../publisher_entertainment/.env \
  --limit 1
```

Los JSON se guardan en `drafts/`, con el enlace y texto de la fuente, la fecha,
la imagen y los campos `title`, `title_2`, `subtitle`, `tag_1`, `tag_2`,
`content_html` y `fact_check_notes`. Los nombres incluyen un identificador de
la URL para evitar colisiones entre titulares similares.

## Publicar continuamente

```bash
python3 article_creator.py \
  --env-file ../publisher_entertainment/.env \
  --publisher-account ../publisher_entertainment/publisher_account.txt \
  --publish \
  --category news \
  --limit 1 \
  --watch \
  --interval-minutes 60
```

Publica hasta un artículo por revisión. Se comienza con los artículos más
recientes disponibles en el RSS. `Ctrl+C` detiene el bot. Sin `--watch` se ejecuta
una sola revisión; sin `--publish` solo genera borradores.

`--daily-limit 2` establece un máximo diario de dos artículos, también en modo
continuo. El contador se reinicia al cambiar la fecha UTC. Por defecto,
`--daily-limit 0` permite revisiones sin límite diario, como el modo continuo
del publisher original.

Puedes limitar la fuente a una sección usando, por ejemplo,
`--feed-url https://thepeoplesvoice.tv/category/news/feed/`. La categoría del RSS
y `--category` del destino se configuran por separado.

## Historial y reintentos

El estado vive en `creator_state.json` dentro de esta carpeta, separado del
publisher original. Los artículos se identifican por su URL y se omiten en
ejecuciones posteriores, también cuando no se usa `--watch`.

Un borrador generado anteriormente puede publicarse después con `--publish`,
sin volver a generar su texto ni consumir otra llamada a OpenAI. Las fuentes
que fallan se vuelven a intentar en la siguiente revisión. Para publicar se
requiere una imagen accesible de la fuente.

Si una publicación queda con estado `publishing`, el resultado del envío es
incierto y el bot la omite para evitar duplicados. Comprueba el destino: si el
artículo existe, cambia su estado a `published`; si confirmas que no existe,
cámbialo a `draft` para permitir otro intento. No ejecutes dos instancias con
el mismo archivo de estado al mismo tiempo.

## Pruebas

```bash
python3 -m unittest discover -s tests -v
```

Las pruebas usan respuestas simuladas: no consumen OpenAI ni publican artículos.
