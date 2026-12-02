# ProPublica · artículos originales a Draft

Lee el [RSS oficial](https://www.propublica.org/feeds/propublica/main), selecciona temas con señales de controversia y usa
la API de OpenAI para redactar una nota original en inglés. Cada nota incluye
un enlace al artículo exacto de ProPublica, añadido y validado después de generar
el texto. Utiliza el texto disponible en el RSS como fuente para una nota original y breve, atribuyendo los hallazgos y los socios editoriales. No guarda el cuerpo original en el JSON.

## Flujo activo

RSS → OpenAI → Draft del sitio → publicador existente de cada diez minutos.

El panel y el servicio usan `--send-drafts`, la configuración OpenAI de
`publisher_business/.env` y la cuenta de `publisher_business/publisher_account.txt`.
Antes de enviar se verifica que la cuenta pueda crear artículos y tenga un rol
`admin` o `advertiser`, elegible para el publicador. Esta comprobación utiliza
la sesión administradora existente de `bot_publica_10min`.

El recolector solo llama a `POST /api/v1/posts` y comprueba que la respuesta
confirme `published=false`, el propietario y el enlace a la fuente. El bot de
diez minutos decide cuándo activar la publicación pública.

```bash
cd /home/parallels/Desktop/bot_propublica
python3 article_creator.py --list-only
python3 article_creator.py --env-file ../publisher_business/.env \
  --publisher-account ../publisher_business/publisher_account.txt \
  --category news --send-drafts --watch --interval-minutes 60
```

Sin `--send-drafts`, la CLI solo guarda borradores locales. `--publish` se mantiene
como alias de compatibilidad para enviar a Draft. El modo «Trabajar en el sitio»
del panel activa el envío. Detén el servicio antes de ejecutar manualmente el
mismo bot: el bloqueo del archivo de estado impide dos instancias simultáneas.

## Imágenes, límites y recuperación

El orden de selección es: imagen del artículo (página y RSS), búsqueda gratuita
por palabras del titular en Wikimedia Commons y, solo si ambas fallan, generación
con OpenAI. Commons se filtra por licencia reutilizable, tamaño y formato; la
atribución y el enlace a su ficha se añaden al contenido enviado. Las imágenes
relacionadas se identifican como ilustrativas y las generadas como hechas con IA.

Todas pasan por la validación HTTPS/IP pública, límites de tamaño y decodificación
restringida existentes. Se guardan reconstruidas como JPEG en
`bot_control_panel/private/news-images/`, junto con procedencia y créditos.
`source_image_url` puede contener una referencia interna `news-image:<hash>`.
Los reintentos reutilizan esa copia, incluso si la URL original deja de funcionar.
Un fallo de subida al sitio no dispara otra generación.

Configuración opcional en el archivo `.env` utilizado por el servicio:

- `OPENAI_IMAGE_MODEL=gpt-image-2`: modelo para el último recurso.
- `NEWS_IMAGE_DAILY_LIMIT=2`: máximo conjunto de intentos de generación por día UTC
  para Forbes y ProPublica; `0` desactiva la generación de imágenes.

La generación solicita una sola imagen de 1024×1024, calidad `low`, JPEG.
Se reserva el intento antes de llamar a la API: un fallo o timeout no vuelve a
intentarse para la misma noticia ese día. Al agotar el cupo, las noticias sin
imagen quedan para revisiones posteriores, sin gastar en redactar su texto.
La búsqueda no requiere otra clave ni utiliza un modelo para elaborar consultas.
Los borradores antiguos con imágenes inaccesibles también usan esta cadena.

Referencias de implementación: [Images API](https://developers.openai.com/api/reference/resources/images/methods/generate)
y [MediaWiki Imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo).

Los valores iniciales son una nota por revisión, revisión cada 60 minutos y
un máximo de cinco generaciones y cinco envíos por día UTC. `--daily-limit 0`
elimina el límite diario. `--min-score` controla el filtro temático.

Los borradores pendientes se envían aunque su fuente ya haya salido del RSS.
Cada URL tiene un slug estable en el sitio. Ante una respuesta perdida, el
estado `sending` permite localizar el artículo remoto antes de reintentar;
`queued` confirma el envío. Los reintentos reutilizan el texto guardado.

El servicio se reinicia tras fallos y lee las opciones del panel en cada arranque.
Consulta `bot_control_panel/CONTINUIDAD.md` para recuperación y requisitos externos.
