# Bot editorial para TheRoberts.io

Versión independiente basada en el flujo de `publisher_business/article_creator.py`.
No depende de los módulos ausentes del bot anterior ni utiliza su cuenta Publisher:
esa cuenta y `/api/v1/posts` pertenecen a otro sitio y no prueban acceso a TheRoberts.

Consulta RSS de fuentes oficiales y publicaciones especializadas:

- Ciberseguridad: CISA, CERT/CC, SANS Internet Storm Center, Krebs on Security,
  BleepingComputer, The Hacker News, SecurityWeek y Dark Reading.
- Diseño web: W3C, MDN Web Docs, web.dev, Smashing Magazine, CSS-Tricks y A List Apart.
- Marketing y tecnología: Search Engine Land, Search Engine Journal, Marketing Dive,
  TechCrunch y Ars Technica.

Clasifica temas recientes por señales de controversia, actualidad e impacto comercial.
Diseño web admite también novedades y guías sin controversia: estándares,
accesibilidad, usabilidad y rendimiento. Se publica en la categoría existente
`Technology & Development Trends`; puede seleccionarse con `--topic web_design`.
Los feeds que no tengan contenido de los últimos siete días no aportarán candidatos
hasta que publiquen novedades. Se admiten fechas RSS, Atom y Dublin Core (`dc:date`).
Es una clasificación editorial heurística, no una medición de cuáles son los temas
más polémicos de todo Internet. `sources.json` permite cambiar las fuentes.

Busca coincidencias en titulares y descripciones RSS entre noticias de distintos
dominios y lee sus artículos. Evita reutilizar como tema las fuentes de artículos
que ya ha guardado.
Por defecto requiere dos fuentes para noticias de medios. Las fuentes primarias
marcadas con `primary: true` en `sources.json` pueden sustentar un artículo por sí
solas; el modelo debe atribuir sus hallazgos y declarar que no hay confirmación
independiente. Incluye las alertas oficiales y las investigaciones de Microsoft,
Cisco Talos y Wordfence, y novedades de W3C, MDN, web.dev, Chrome, WebKit y NN/g.
Los artículos neutros también se recopilan para corroborar noticias, aunque no sean
elegibles como tema principal. Los identificadores CVE compartidos relacionan
coberturas con títulos distintos. Evita titulares sin contenido accesible y omite
noticias de más de siete días o sin fecha. Un bloqueo o paywall no se elude.
La coincidencia de titulares no garantiza corroboración: el modelo recibe la
evidencia completa y debe explicar discrepancias y limitaciones.

La recopilación tiene 28 feeds, incluidos Security Affairs, HackRead y Schneier
on Security. Antes de generar un artículo para publicar, comprueba que pueda
descargar la foto original. Un borrador sin foto no impide probar otros borradores.

Genera artículos originales en inglés para empresarios y responsables de marketing
de EE. UU., con análisis de riesgos, posiciones contrapuestas, recomendaciones,
HTML, etiquetas, metadescripción y enlaces a las fuentes. Una segunda llamada al
modelo revisa el borrador contra la evidencia, corrige afirmaciones y exige citas
dentro del texto. Ambas llamadas consumen OpenAI. Utiliza la foto principal de la
fuente original y enlaza al medio en el crédito. Las notas de comprobación son información editorial del modelo;
no sustituyen una verificación humana de las afirmaciones.

## Instalar y ejecutar

Desde la raíz del proyecto:

```bash
python3 -m pip install -r theroberts_bot/requirements.txt
cp theroberts_bot/.env.example theroberts_bot/.env
python3 theroberts_bot/bot.py --discover-only
python3 theroberts_bot/bot.py --limit 1
```

Configura `OPENAI_API_KEY` en `.env`. Si no está configurada, se reutiliza únicamente
la clave y el modelo presentes en `publisher_business/.env`. No se imprimen secretos.
Cada generación consume la API de OpenAI. La búsqueda RSS no requiere una API de pago.
La generación utiliza Responses y salida JSON estructurada:
https://developers.openai.com/api/docs/guides/structured-outputs

Para generar con DeepSeek, configura `DEEPSEEK_API_KEY`, opcionalmente
`DEEPSEEK_MODEL=deepseek-flash`, y `TEXT_GENERATION_PROVIDER=deepseek`. Para
usarlo solo cuando OpenAI confirme cuota o saldo agotados, configura
`DEEPSEEK_FALLBACK=1`. DeepSeek usa su [API Responses](https://api-docs.deepseek.com/api/create-response/)
y [cobra por tokens](https://api-docs.deepseek.com/quick_start/pricing/).
`DEEPSEEK_REASONING_EFFORT=none` reduce el uso de tokens de razonamiento.

```bash
python3 theroberts_bot/bot.py --topic cybersecurity --limit 1
python3 theroberts_bot/bot.py --topic marketing --language Spanish --limit 1
python3 theroberts_bot/bot.py --watch --interval-minutes 10 --daily-limit 3
python3 theroberts_bot/bot.py --revise theroberts_bot/drafts/ARCHIVO.json --language English
```

Guarda el ranking en `drafts/candidates.json` y cada artículo en JSON y HTML.
El límite diario es UTC y se aplica también con `--watch`. SQLite conserva los
artículos generados y publicados; los duplicados se detectan por URL normalizada
y similitud de titular. Si solo hay una fuente disponible puedes usar
`--min-sources 1`; sus afirmaciones se atribuyen a esa fuente, no se presentan como
confirmación independiente. Publicar en dos idiomas requiere estados/directorios
independientes usando `--state` y `--output`.

## Conectar la publicación

El archivo de credenciales es `theroberts_bot/.env`. Los ajustes confirmados del
sitio y las redes se guardan aparte en `deployment.json`, que tiene prioridad
sobre esos mismos ajustes en `.env`. Así, reemplazar `.env` para cambiar una clave
no elimina la ruta de publicación ni los tres canales autorizados. Para cambiar
el sitio, el modo de publicación o los canales, edita `deployment.json`; no guardes
claves ni contraseñas allí. La clave de generación se llama
`OPENAI_API_KEY` (no `OPEN_AI_KEY`). Para acceso al sitio mediante email/contraseña,
configura `THEROBERTS_AUTH=dashboard`, `THEROBERTS_EMAIL` y `THEROBERTS_PASSWORD`.
La configuración confirmada para TheRoberts es:

```dotenv
THEROBERTS_AUTH=dashboard
THEROBERTS_PUBLISH_PATH=/dashboard/articles/new
THEROBERTS_PUBLISH_FORMAT=form
```

`bearer` y `THEROBERTS_API_TOKEN` son una alternativa para una API JSON documentada;
no sustituyen el login con email/contraseña del formulario actual.

### Conectar una sesión del navegador

Si puedes entrar manualmente pero la cuenta del `.env` no pasa la prueba del bot,
puedes conectar una sesión real. Desde una terminal de tu escritorio con interfaz
gráfica, ejecuta:

```bash
python3 -m pip install -r theroberts_bot/requirements-browser.txt
python3 theroberts_bot/connect_site.py
```

Se abrirá una ventana nueva de Chromium. Inicia sesión tú mismo. El conector no
imprime ni guarda la contraseña: conserva solamente las cookies autenticadas en
`data/browser-session.json`, con permisos privados, y activa
`THEROBERTS_AUTH=browser-session` en `.env`. También inspecciona formularios del
panel sin enviarlos y guarda sus nombres de campos en `data/website-contract.json`
para terminar de configurar el contrato de publicación real. No publica artículos.

La máquina tiene Chromium instalado. Si lo ejecutas en otra máquina sin Chromium,
instala el navegador de Playwright con `python3 -m playwright install chromium`.
El conector necesita una pantalla; no puede abrir su ventana desde una sesión sin
`DISPLAY`/`WAYLAND_DISPLAY`. La ejecución periódica del bot no necesita una pantalla.
Cuando la sesión expire, vuelve a conectar. El bot comprueba el acceso y obtiene
el CSRF antes de publicar; no sigue redirecciones al login ni intenta publicar con
una sesión vencida. Este conector es opcional: la cuenta actual ya permite entrar
directamente mediante email y contraseña, sin una sesión de navegador exportada.

El modo `form` conserva las cookies del login, carga el CSRF actualizado del
formulario y envía `title`, `slug`, `category`, `excerpt`, `content` y `hero_upload`.
Descarga y carga la foto principal de la primera fuente del artículo, conservando
el archivo original y añadiendo un crédito con enlace al medio. Busca `og:image`,
`twitter:image` o una imagen del cuerpo. Admite JPEG, PNG y WebP, hasta 10 MB y
al menos 320×180 píxeles. Si no puede obtenerla, conserva un borrador para reintentar;
no crea una portada gráfica. La descarga usa una sesión separada de las credenciales
del panel. Buffer comparte después esa misma foto desde el artículo publicado.
La categoría de ciberseguridad es `Cyber Security`. Después de enviar, comprueba
el slug único en `/api/articles/preview` y verifica el título en la página pública;
una redirección del formulario por sí sola no cuenta como publicación confirmada.

El adaptador `json` alternativo envía `title`, `title_2`, `subtitle`, `content_html`,
`tag_1`, `tag_2`, `meta_description`, `category`, `language` y `slug`. Si conectas
otra API documentada puedes renombrar sus campos:

```dotenv
THEROBERTS_FIELD_MAP={"content_html":"content","category":"categories"}
```

Buffer utiliza la portada que tenga el artículo publicado en el sitio.

```bash
python3 theroberts_bot/bot.py --publish --limit 1
python3 theroberts_bot/bot.py --publish --watch --daily-limit 3
```

Publica primero los borradores pendientes sin volver a generarlos. Envía una clave
de idempotencia; el servidor debe admitirla para protección adicional. Si una
publicación termina con resultado incierto, guarda `publication_unknown` y no la
reintenta automáticamente. Verifica el sitio y después corrige el estado en SQLite
a `published` o `draft`.

## Funcionamiento continuo en tmux

El modo activo es la sesión `theroberts-bot`. Un supervisor ejecuta un ciclo cada
5 minutos, como máximo un artículo por ciclo y 144 artículos diarios. Cada ciclo
recarga las credenciales y la configuración. Si el proceso del bot falla, el
supervisor vuelve a intentarlo en el siguiente ciclo. Si no hay fuentes suficientes,
no genera artículos de relleno. La última prueba de OpenAI confirmó generación
estructurada real con la nueva clave, además del acceso al modelo.

```bash
tmux attach -t theroberts-bot
```

Para salir sin detenerlo, pulsa **Ctrl+B**, suelta ambas teclas y luego pulsa **D**.
Cerrar la terminal tampoco detiene la sesión. Puedes revisar el registro sin entrar:

```bash
tail -n 30 theroberts_bot/data/continuous.log
```

`theroberts-tmux.service` arranca esta misma sesión al reiniciar. El usuario tiene
`Linger=yes`, por lo que el servicio no requiere mantener abierta la sesión gráfica.
El equipo debe permanecer encendido y con Internet para trabajar. El temporizador
anterior está desactivado para tener un solo supervisor.

Para instalar este modo en esta máquina:

```bash
python3 theroberts_bot/install_tmux.py
```

Para detenerlo y desactivar su arranque:

```bash
systemctl --user disable --now theroberts-tmux.service
```

## Temporizador alternativo (actualmente desactivado)

El temporizador `theroberts-editorial.timer` ejecuta un ciclo cada diez minutos.
Cada ciclo procesa como máximo un artículo, con límite de 144 artículos generados
por día UTC. Si no encuentra información suficiente, no crea artículos de relleno.
Los ciclos no se solapan: systemd no arranca otra instancia mientras el servicio
esté activo. Una consulta fallida no detiene el temporizador; el próximo ciclo
vuelve a ejecutar el bot. Un ciclo sin temas adecuados es una salida normal.
La duración del trabajo puede retrasar una ejecución.

```bash
python3 theroberts_bot/install_service.py
systemctl --user status theroberts-editorial.timer
journalctl --user -u theroberts-editorial.service -n 30 --no-pager
```

La instalación activa el temporizador, inicia el primer ciclo y deja el arranque
automático configurado. En esta máquina el usuario tiene `Linger=yes`, por lo que
el servicio funciona después de cerrar la sesión y arranca al reiniciar. El equipo
debe permanecer encendido y con Internet; durante suspensión o apagado no trabaja.

Usa `--auto-publish`: mientras no exista `THEROBERTS_PUBLISH_PATH` guarda borradores.
Cuando se complete `.env` con la API real y sus credenciales, los siguientes ciclos
publicarán automáticamente, empezando por los borradores pendientes. No hace falta
reiniciar el temporizador después de cambiar `.env`. La generación consume OpenAI.

Para detenerlo:

```bash
systemctl --user disable --now theroberts-editorial.timer
systemctl --user stop theroberts-editorial.service
```

También puedes ejecutar `--watch --interval-minutes 10 --limit 1 --daily-limit 144`
desde una terminal, pero no debes ejecutarlo con el mismo estado mientras el
temporizador esté activo.

## Verificación

### Configuración de Buffer

La integración envía la foto principal del artículo como imagen adjunta, y el
texto contiene exactamente el título publicado, dos saltos de línea y el enlace
público. No añade el cuerpo del artículo, extractos ni hashtags.

Configura estos campos en `theroberts_bot/.env`:

```dotenv
BUFFER_ENABLED=true
BUFFER_API_KEY=
BUFFER_CHANNEL_IDS=
BUFFER_MODE=shareNow
```

Consulta los IDs de tus canales (solo lectura, sin enviar publicaciones):

```bash
python3 theroberts_bot/bot.py --buffer-channels
```

Pon los IDs de las redes elegidas separados por comas en `BUFFER_CHANNEL_IDS`.
No se seleccionan automáticamente todos los canales de tu cuenta.
`shareNow` solicita el envío inmediato tras publicar el artículo; `addToQueue`
respeta el calendario de tu cuenta de Buffer. El ciclo del bot sigue siendo de
diez minutos. La aceptación por Buffer no garantiza que la red social haya
terminado de publicar; consulta Buffer para ver el estado de entrega.

Solo comparte registros confirmados como `published`. Obtiene el enlace de la
respuesta del sitio o lo busca por ID en `/api/articles/preview`, verifica la
página y el título, y lee `og:image` o la primera imagen dentro de `<article>`.
Comprueba que la foto se pueda descargar sin autenticación como archivo de imagen.
No utiliza la foto de los medios investigados ni inventa una ruta a partir del ID.
Si falta la foto, la página no está disponible o falta la configuración, espera
a otro ciclo sin volver a publicar el artículo en el sitio.

Guarda los resultados en la tabla SQLite `social_posts`, por artículo y canal:
`accepted` no se vuelve a enviar y `rejected` puede reintentarse en el próximo ciclo.
Antes de crear publicaciones consulta el historial de Buffer. Si encuentra el mismo
título/enlace con imagen en estado `sent`, `sending` o `scheduled`, lo reconcilia
como aceptado sin reenviarlo. Un estado `unknown` solo se reconcilia mediante lectura;
si no encuentra confirmación, no lo reenvía. Un canal fallido no repite los envíos
aceptados en los demás. Los estados `sending` de una ejecución interrumpida pasan
a `unknown`. Facebook incluye el metadato obligatorio `type=post`.

Puedes verificar el estado o completar redes pendientes sin generar artículos:

```bash
python3 theroberts_bot/bot.py --buffer-posts
python3 theroberts_bot/bot.py --share-pending --limit 1
python3 theroberts_bot/bot.py --check-openai
```

Los envíos pendientes se procesan antes de generar artículos, para que un problema
de OpenAI no impida compartir artículos que ya están publicados.

La API de Buffer usa GraphQL y autenticación bearer. La implementación sigue el
[ejemplo oficial de publicación con imagen](https://developers.buffer.com/examples/create-image-post.html)
y los [campos actuales de creación](https://developers.buffer.com/types/CreatePostInput.html).
Además de las pruebas simuladas, se verificó una publicación real en TheRoberts y
su presencia con imagen en estado `sent` en LinkedIn, Facebook y X el 12 de octubre
de 2026. El artículo de prueba fue el análisis de ShinyHunters y confianza de marca.

```bash
cd theroberts_bot
python3 -m unittest -v
```

Las pruebas cubren RSS/Atom, fechas, clasificación, selección, HTML, configuración,
envío simulado, redirecciones, límite diario y publicaciones inciertas. No publican
artículos ni consumen la API de OpenAI.
