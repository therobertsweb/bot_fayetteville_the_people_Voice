# Instrucciones para el próximo agente

## Corrección manual de las fotos de los tres drafts

El usuario autorizó expresamente editar las imágenes de los artículos 2925, 2926
y 2927. Se usó el formulario `/post/update/{id}` con las fotos JPEG de las fichas
oficiales; `official_photo` verificó nombre, fecha y referencia para cada uno.
La API confirmó después de cada cambio que seguían `published: false`, con el
mismo autor, slug, título, cuerpo y campos editoriales. Solo cambió `photo_link`.
La tabla `draft_deliveries` guarda los nuevos enlaces:

- 2925: `/static/media/posts/a356575632d544dbb0569a302537aa79.jpg`
- 2926: `/static/media/posts/1b4ac3ee564a4726a0adeed4de489011.jpg`
- 2927: `/static/media/posts/407bcd4625214a7bb7133e74ce37ef0f.jpg`

Los tres recursos se pudieron leer con sesión autenticada como JPEG. Los hashes
de los archivos servidos no coincidieron con los JPEG de origen; el sitio parece
transformarlos al guardarlos. Una consulta posterior de verificación exhaustiva
recibió HTTP 429 del sitio, así que no hacer reintentos rápidos. La instrucción
anterior de no editar estos drafts ha sido sustituida por esta petición expresa.

## Actualización sobre fotografías

- Los drafts remotos 2925, 2926 y 2927 se crearon con la imagen genérica
  `/static/assets/img/180x180.png`. Ya están en `sent`; no editarlos ni recrearlos.
- El portal Never Forgotten incluye `base64Photos` en el JSON de detalle.
  `official_sources.official_photo` vuelve a consultar la ficha citada por el
  artículo y exige coincidencia de nombre, fecha y referencia; no basta con que
  dos personas compartan el número policial. Valida JPEG/PNG/GIF/WebP y 5 MB.
- `draft_api.send_draft` sube esa foto antes de crear un draft nuevo. Si existe
  ficha pero la identidad o la imagen no se pueden verificar, detiene el envío.
  Si la ficha carece de foto, conserva la imagen genérica. No almacena las fotos
  en los archivos de investigación ni las envía al modelo.
- Se verificó la asociación de tres fotografías distintas con las tres fichas
  oficiales recientes. La lectura del draft también verifica `photo_link`.
  Pasaron 46 pruebas. La versión final está instalada; el ciclo iniciado
  `2026-11-23T03:12:15Z` terminó con OpenAI HTTP 429. El servicio sigue
  registrado cada 60 minutos. Consultar su estado actual en futuras sesiones.

## Actualización del 22 de noviembre de 2026, 21:04 Arkansas

- Se añadió `official_sources.py`: consulta la API pública de Never Forgotten
  (`/MissingPersons/AllOptions`, `MissingPersonsSearch?countyId=...` y
  `MissingPersonDetail/{id}`). Guarda evidencia en `official-sources.json`.
- Se verificaron consultas de los cuatro condados y tres fichas recientes de
  Washington. Se añadieron `namus.gov`, `washingtoncountyar.gov` y
  `sheriff.bentoncountyar.gov` a los dominios autorizados.
- Los siete días son prioridad, no un filtro obligatorio sobre la publicación.
  Se conserva la exclusión determinista de desapariciones de más de 30 días.
- Se crearon y verificaron mediante GET los drafts 2925, 2926 y 2927:
  `published: false`, contenido, autor y slug comprobados. Sus entregas están
  en `sent`. Los tres artículos explican que su estado actual no está confirmado.
- El sitio añade `rel="nofollow"` a los enlaces: `publisher.article_fields` ahora
  lo incluye para conservar la comparación estricta. No se relajó la validación.
  Se guarda el ID remoto después de verificar identidad y antes de comprobar
  contenido, para poder recuperar por GET sin permisos administrativos.
- `/admin/drafts` devuelve 403 para esta cuenta. Los IDs anteriores se recuperaron
  leyendo `/post/posts` con sesión web y luego verificando cada uno con la API.
  Nunca repetir POST para conciliar. No borrar intentos pendientes históricos.
- Pasaron 41 pruebas. Se reinstala el servicio con intervalo de 60 minutos.
  Consultar su estado actual; la instantánea antigua más abajo ya no es la última.
- La instalación final coincide con el código editable. El ciclo posterior,
  iniciado `2026-11-23T03:03:56Z`, terminó a las `03:04:02Z` con OpenAI HTTP 429.
  Servicio registrado, último exit code 1, stderr de arranque vacío. No se hicieron
  reintentos rápidos. Esto no invalida los tres envíos confirmados anteriores.

## Objetivo y preferencias del usuario

Este proyecto crea artículos sobre personas desaparecidas recientemente en
Fayetteville y Northwest Arkansas (NWA), en **inglés**, y los entrega a **Drafts**
de Fayetteville The People Voice. **Otro bot publica los artículos.**

El usuario pidió funcionamiento automático y rechazó expresamente artículos sobre
desapariciones históricas (se había encontrado un caso de 2006). No reviertas estos
requisitos ni vuelvas a pedir la documentación del otro bot: ya se encontró la API
oficial y no hace falta integrar ambos bots entre sí.

Reglas funcionales que deben conservarse:

- Crear drafts únicamente. No publicar, despublicar, editar publicaciones existentes
  ni compartir en redes sociales.
- Priorizar reportes/actualizaciones de los últimos siete días.
- Excluir desapariciones de más de 30 días, sin fecha verificable o con fecha futura.
  La fecha de una noticia reciente no convierte una desaparición antigua en reciente.
- No inventar personas, fechas, testimonios, contactos, fotos ni hechos para llenar
  resultados. Un ciclo sin casos verificables es un resultado válido.
- Mantener fuentes por párrafo y buscar localizaciones/cancelaciones.
- Mantener las credenciales fuera del chat, registros y control de versiones.

## Estado comprobado al hacer este traspaso

Comprobación realizada el 22 de noviembre de 2026:

- Servicio macOS instalado y registrado con intervalo de 3600 segundos.
- Último ciclo: inicio `2026-11-22T18:28:50Z`, fin `2026-11-22T18:29:24Z`.
- Resultado: `no_drafts_created`; cero entregas en ese ciclo.
- Un borrador pendiente de una desaparición de 2006 fue excluido por antigüedad.
- `launchctl` mostraba último código de salida 0 y proceso `not running`: es normal
  entre ciclos, porque launchd inicia un proceso nuevo cada hora.
- Las 32 pruebas automatizadas pasaron antes de instalar la versión actual.
- El acceso a la API oficial de Drafts fue comprobado con las credenciales reales.
- El último ciclo completó investigación y redacción de OpenAI; la clave funciona
  para ese recorrido. Hubo anteriormente un `401 invalid_api_key`, ya no es el
  estado del último ciclo.
- No hay una creación remota de un draft real verificada de extremo a extremo en
  este traspaso. Las pruebas de creación usan respuestas simuladas. No confundas
  una fila `pending` con un envío confirmado.

Estos datos son una instantánea: consulta el estado actual antes de afirmar que el
servicio está funcionando o que se entregó un artículo.

## Ubicaciones: desarrollo frente a ejecución

Código editable del proyecto:

`/Users/newuser/Desktop/bot_missing_people`

Copia instalada que ejecuta launchd:

`/Users/newuser/Library/Application Support/FayettevillePeopleVoice/MissingPersons`

macOS denegó a launchd acceso al código en Desktop (`Operation not permitted`).
Por eso `service.py install` copia los módulos necesarios, `config.json`, `.env`
y `user_password.txt` a Application Support con permisos privados. No es necesario
desactivar la protección de macOS ni pedir acceso completo al disco.

Después de instalar, los datos activos están en el subdirectorio `data/` de la
copia instalada. El archivo local `data/service-runtime.json` hace que los comandos
manuales de `bot.py` usen esa misma base. La copia de SQLite que quede en Desktop
puede ser anterior: **no la uses como si fuera la base activa**.

Los cambios en el código, configuración o credenciales de Desktop **no se propagan
automáticamente**. Para desplegarlos, ejecuta `python3 service.py install` desde el
proyecto. Conserva la base activa; el instalador solo copia SQLite al instalar por
primera vez, usando el mecanismo de backup de SQLite.

Evita modificar solo la copia instalada: se sobrescribirá al reinstalar. No borres
la base ni el puntero para resolver errores, ya que perderías el registro de envíos.

## Operación del servicio

```sh
cd /Users/newuser/Desktop/bot_missing_people
python3 service.py status
python3 service.py install
python3 service.py install --minutes 120
python3 service.py stop
```

- `install`: instala o actualiza, arranca inmediatamente y programa ciclos. El
  intervalo predeterminado es 60 minutos; el mínimo permitido es 15.
- `stop`: descarga el servicio y elimina su plist de inicio automático. Para
  reactivarlo, usa `install`.
- `prepare`: genera el plist en `data/` local para inspección, sin instalarlo.
- `status`: muestra registro de launchd y estado del último ciclo.

Identificador: `com.fayettevillepeoplevoice.missing-persons`.

Plist: `~/Library/LaunchAgents/com.fayettevillepeoplevoice.missing-persons.plist`.
Esta sesión no tenía dominio gráfico `gui/501` disponible; se instaló en `user/501`
con `LimitLoadToSessionType` para `Aqua` y `Background`. El instalador detecta el
dominio disponible. No asumas que siempre existe una sesión gráfica.

La tarea ejecuta `bot.py cycle`, no un bucle que mantenga abierta la terminal.
El Mac debe estar encendido, con sesión de usuario y conexión. Los intervalos
perdidos durante suspensión no se ejecutan todos al despertar. Cada ciclo consume
API de OpenAI. No prometas funcionamiento continuo con el equipo apagado.

La instalación escribe fuera del workspace y usa launchctl: solicita la escalación
del entorno cuando corresponda. El usuario ya autorizó la automatización horaria
y el envío a Drafts; no requiere una nueva decisión editorial para cada ciclo.

## Archivos principales

| Archivo | Responsabilidad |
| --- | --- |
| `bot.py` | CLI, carga de `.env`, OpenAI Responses, investigación/redacción, validación, SQLite y resultados |
| `config.json` | Inglés, región, fuentes, máximo de cinco artículos y límites temporales |
| `recency.py` | Exclusión determinista por fecha de desaparición; no depende del prompt |
| `draft_api.py` | Login Bearer, creación de drafts, verificación y registro de entregas |
| `drafts.py` | Copias JSON locales de entrega mediante escritura atómica |
| `worker.py` | Ciclo programado, exclusión mutua, recuperación, registro y aislamiento de errores por artículo |
| `service.py` | Despliegue privado, plist y gestión de launchd |
| `publisher.py` | Utilidades heredadas, credenciales y HTML; `publish()` está expresamente deshabilitado |
| `inspect_site.py` | Herramienta histórica de inspección de formularios; no es el conector de drafts |
| `test_*.py` | Pruebas con fuentes/datos ficticios y llamadas simuladas |

No reactives el publicador HTML antiguo. La primera investigación encontró
`/post/create`, pero ese formulario publica inmediatamente. Posteriormente se
encontró la API JSON correcta.

## Contrato oficial de Drafts

Fuente: https://fayettevillethepeoplevoice.com/api/v1/openapi.json

- `POST /api/v1/auth/login`: JSON `email` y `password`; devuelve `access_token`,
  `token_type`, caducidad y `user.can_publish`. Ese permiso se requiere para crear
  drafts, aunque este bot nunca publique.
- `POST /api/v1/posts`: crea **siempre un draft no publicado** de la cuenta del token.
- `GET /api/v1/posts/{id}`: permite leer el draft propio con token.
- `GET /api/v1/admin/drafts?limit=100&cursor=...`: lectura paginada para conciliar
  una respuesta de creación perdida; puede depender de permisos administrativos.

Campos obligatorios: `url`, `title`, `content`, `photo_link`. Título máximo 100
caracteres; contenido máximo 100000; cuerpo JSON máximo 256 KiB.
No añadas `status=draft` ni `published=false` al payload sin un cambio documentado:
no son campos del esquema de entrada utilizado. La creación ya impone el estado.

El cliente restringe las rutas permitidas y nunca llama a `/posts/{id}/publish`.
Verifica `published is False`, autor, slug, título y contenido en la respuesta y
en una lectura posterior. No registra ni persiste el token.

`draft_photo_link` usa la imagen genérica del sitio `/static/assets/img/180x180.png`
solo cuando no hay foto oficial verificable. No representa a la persona desaparecida.
No se generan fotografías de casos.

## Datos, deduplicación y errores

En el directorio de datos activo:

- `bot.sqlite3`: tablas `drafts` y `draft_deliveries`.
- `runs/{fecha}/research.json`, `writing.json`, `research-summary.txt`, `result.json`.
- `outbox/`: copias locales de drafts; su presencia no demuestra entrega remota.
- `exports/`: previsualizaciones.
- `worker-status.json`: estado del último ciclo.
- `worker.log`: registro con rotación de 2 MB y tres backups.
- `service.stderr.log`: errores de arranque.

`case_key` se deriva de nombre, condado, referencia oficial y fecha de desaparición.
`draft_id` identifica también el contenido. Cambios en esos datos de identidad
pueden generar otra clave: no hay deduplicación semántica completa.

El intento se registra como `pending` **antes** del POST. Una respuesta ambigua no
provoca otro POST: se intenta conciliar mediante lectura. No borres `pending` ni
la base para forzar reintentos. Una entrega confirmada queda en `sent` con ID remoto.
Reescribir un caso ya registrado no debe crear otro draft; el worker lo omite.

Antes de investigar, el worker revisa borradores locales recientes (24 horas) sin
entrega o con entrega pendiente. También aplica el límite de antigüedad del caso.
Un fallo por artículo no bloquea los demás. Un bloqueo `flock` evita ciclos
automáticos simultáneos. Los errores generales quedan registrados para el siguiente
intervalo: no hay reintentos rápidos ilimitados.

El otro bot podría publicar inmediatamente después de recibir el draft. Si eso
ocurre antes de verificarlo, este bot puede dejar el envío pendiente; no debe
despublicar ni alterar el artículo para satisfacer su comprobación.

## Comandos manuales y comprobaciones

```sh
python3 bot.py openai-check
python3 bot.py site-check
python3 bot.py run --local-only
python3 bot.py run
python3 bot.py list
python3 bot.py send-draft ID
python3 bot.py export ID
python3 -m unittest -q
```

`openai-check` consulta modelos sin generar texto: verifica autenticación, no saldo
ni todos los permisos de Responses. `site-check` verifica el login de la API de
Drafts. `run` y `send-draft` pueden crear drafts remotos que el otro bot publicará:
no envíes fixtures de pruebas a la cola real.

Antes de desplegar cambios funcionales: ejecuta las pruebas pertinentes, reinstala
el servicio, comprueba `service.py status` y los logs de la copia instalada. No
confundas instalación exitosa con ciclo exitoso; ya hubo un arranque que falló por
la protección de Desktop.

## Credenciales y límites conocidos

`.env` contiene configuración de OpenAI. `user_password.txt` tiene el formato
`correo|contraseña`; alternativamente se usan `FTPV_EMAIL` y `FTPV_PASSWORD`.
Las variables exportadas tienen prioridad sobre `.env`. Ambos archivos y `data/`
están ignorados por Git. Nunca imprimas su contenido, tokens ni cuerpos de error
que puedan repetir una clave. No incluyas secretos en futuras instrucciones.

La búsqueda usa OpenAI web search restringida a dominios oficiales. Puede fallar
por falta de indexación, páginas dinámicas o HTTP 403. El último ciclo no encontró
casos elegibles. No relajes el filtro para obtener artículos a toda costa. La
validación de enlaces no prueba por sí sola cada afirmación del modelo.

Mejoras posibles sin cambiar el objetivo: mejorar acceso a fuentes oficiales,
trazabilidad y deduplicación de identidad. Cualquier ampliación debe conservar la
recencia, fuentes verificables y entrega exclusiva a Drafts.
