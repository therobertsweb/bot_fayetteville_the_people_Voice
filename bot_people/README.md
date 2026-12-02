# NWA missing persons — artículos a Drafts

Para continuar el trabajo con otro agente, lee [AGENTS.md](AGENTS.md): incluye
arquitectura, decisiones del usuario, estado comprobado y operación del servicio.

Este bot busca reportes oficiales de personas desaparecidas en NWA, redacta
artículos en **inglés** y los envía a **Drafts** de Fayetteville The People Voice.
El otro bot se encarga de publicar. La publicación directa está deshabilitada.

## Uso

Requiere Python 3.11+, sin dependencias externas.

## Funcionamiento automático en macOS

```sh
python3 service.py install
python3 service.py status
python3 service.py stop
```

`install` registra un LaunchAgent que comienza inmediatamente, busca cada hora y
vuelve a arrancar al iniciar sesión. No necesitas dejar una terminal abierta.
El Mac debe estar encendido, con sesión iniciada y conexión. Durante la suspensión
no se ejecutan búsquedas; los intervalos perdidos no se recuperan todos de golpe.
Cada ciclo consume API. Para cambiar el intervalo, reinstala con
`python3 service.py install --minutes 120` (mínimo 15 minutos).

`status` muestra el último ciclo, entregas y errores. `stop` detiene el servicio y
lo elimina del inicio automático; para reactivarlo usa `install`.
Los registros están en `data/worker.log` (con rotación), y el estado en
`data/worker-status.json`. Los errores de arranque aparecen en `data/service.stderr.log`.

macOS protege Desktop frente a procesos de fondo. El instalador copia el código,
configuración y credenciales a `~/Library/Application Support/FayettevillePeopleVoice/MissingPersons`
con permisos privados. El servicio usa el subdirectorio `data/` de esa ubicación.
Los comandos manuales también usan esa base tras instalarse, para compartir la
deduplicación. Para aplicar cambios de código, `.env` o `config.json`, vuelve a
ejecutar `python3 service.py install`; se conserva la base de datos del servicio.

Un bloqueo impide dos ciclos automáticos simultáneos. Los errores se registran y
el siguiente intento se hace en el intervalo programado, sin reintentos rápidos.
Los fallos de un artículo no bloquean los demás. Antes de cada búsqueda se revisan
entregas pendientes de las últimas 24 horas; un POST con resultado ambiguo solo se
concilia por lectura. Los casos registrados no se vuelven a enviar por una mera
reescritura. Guarda la base SQLite: el control de duplicados depende de ella.

El servicio ejecuta `python3 bot.py cycle`, siempre con entrega a Drafts y nunca
publicación. La identidad de casos sigue dependiendo de nombre, condado, referencia
y fecha; cambios en esos datos pueden necesitar conciliación manual.

## Ejecución manual

1. Edita el `.env` común de `bot_kali` para configurar `DEEPSEEK_API_KEY` o `OPENAI_API_KEY`.
2. Conserva `user_password.txt` con el formato `correo|contraseña`, o configura
   `FTPV_EMAIL` y `FTPV_PASSWORD` en `.env`. No subas estos archivos a Git.
3. Ejecuta:

```sh
python3 bot.py site-check
python3 bot.py openai-check
python3 bot.py run
```

`run` investiga, redacta, guarda una copia local y envía cada artículo al endpoint
oficial de drafts. Hace dos solicitudes de generación y consume API. No llama al
endpoint de publicación, no comparte en redes y no modifica artículos publicados.

También puedes trabajar con borradores existentes:

```sh
python3 bot.py list
python3 bot.py send-draft ID_DEL_BORRADOR
python3 bot.py export ID_DEL_BORRADOR
python3 bot.py run --local-only
```

`--local-only` permite generar sin enviar. `queue ID` prepara una copia JSON local.
Con `TEXT_GENERATION_PROVIDER=deepseek`, el bot usa DeepSeek para investigar y
redactar sin requerir `OPENAI_API_KEY`. Para mantener OpenAI como principal y usar
DeepSeek ante cuota o saldo agotados, configura `DEEPSEEK_API_KEY` y
`DEEPSEEK_FALLBACK=1`. La investigación con DeepSeek usa la
[API de búsqueda](https://api-docs.deepseek.com/guides/search/) del ejemplo,
filtra los resultados a dominios oficiales y luego usa Responses para redactar.
Cada búsqueda con resultados y la generación de texto tienen costo; consulta la
[tarifa vigente](https://api-docs.deepseek.com/quick_start/pricing/).
La generación usa `DEEPSEEK_REASONING_EFFORT=none` por defecto para reducir tokens.

## API oficial verificada

Documentación encontrada y consultada:
[OpenAPI del sitio](https://fayettevillethepeoplevoice.com/api/v1/openapi.json).

- `POST /api/v1/auth/login`: correo y contraseña; devuelve un Bearer token.
- `POST /api/v1/posts`: **siempre crea un draft sin publicar**, propiedad de la
  cuenta del token. Requiere permiso `can_publish` aunque solo se creen drafts.
- `GET /api/v1/posts/{id}`: permite comprobar el draft propio con el token.
- `GET /api/v1/admin/drafts`: se usa únicamente para conciliar un envío cuya
  respuesta se perdió, sin repetir la creación.

El conector solo permite esas operaciones. No utiliza los formularios HTML que
publican directamente ni la ruta `/posts/{id}/publish`. No añade campos inventados
como `status=draft`: la API documenta ese comportamiento en la propia creación.
Comprueba que la respuesta y la lectura posterior tengan `published: false`,
la cuenta correcta y el contenido enviado. Los tokens solo se mantienen en memoria.

Campos obligatorios: `url`, `title`, `content` y `photo_link`. El título admite
hasta 100 caracteres. `config.json` usa inicialmente la imagen genérica del sitio
`/static/assets/img/180x180.png`; no es la fotografía de ninguna persona. Puedes
sustituir `draft_photo_link` por una imagen autorizada HTTPS o una ruta `/static/`.

## Registro y reintentos

Los artículos e intentos de envío se guardan en `data/bot.sqlite3`; la investigación
en `data/runs/`; las copias locales en `data/outbox/` y las previsualizaciones en
`data/exports/`. Mantén la base de datos entre ejecuciones.

El bot registra el intento antes de enviar y conserva el ID remoto. Volver a enviar
el mismo borrador no crea otro. Si se pierde la respuesta, `send-draft` intenta
verificar el draft existente; no repite el POST automáticamente. Otra versión del
mismo caso se conserva localmente y se bloquea su envío para evitar duplicados.
Los cambios de nombre, referencia o fecha pueden requerir conciliación manual.

Si el otro bot publica antes de la comprobación, esta puede detectar el cambio y
no confirmar el envío como draft; no intentará despublicar ni alterar el artículo.
No hay sincronización entre varias bases locales.

## Cobertura y contenido

La configuración inicial cubre Washington, Benton, Madison y Carroll, Arkansas,
priorizando siete días de reportes/actualizaciones. Solo se admiten desapariciones
ocurridas en los últimos 30 días (`max_case_age_days: 30`). La comprobación se hace
en código antes de guardar resultados y antes de enviarlos, también para borradores
pendientes. Una actualización reciente de un caso histórico no lo hace elegible.
Los casos sin fecha verificable, con fecha futura o demasiado antiguos se excluyen.
Fuentes prioritarias: Never Forgotten,
Arkansas DPS, Fayetteville Police, NCMEC y NamUs. No es un censo exhaustivo de todos
los casos; las fuentes inaccesibles o no indexadas pueden quedar fuera.

Además de la búsqueda web, el bot consulta la API JSON pública que utiliza
Never Forgotten: obtiene los condados, busca por condado y abre las fichas de
desapariciones de los últimos 30 días. Contrasta nombre y fecha entre el índice
y la ficha; excluye discrepancias y no incorpora fechas de nacimiento.
Guarda la evidencia y los límites de cobertura en `official-sources.json` dentro
de cada ciclo. Una caída del portal se registra sin impedir la búsqueda web.
Los siete días son una prioridad de investigación, no una exclusión de fichas
recientes verificables dentro del límite de 30 días. La consulta de una ficha no
se presenta como fecha de publicación ni demuestra por sí sola un estado activo.

Cada párrafo lleva fuentes. Se solicita comprobar localizaciones y cancelaciones,
y se conserva el estado `missing`, `located` o `uncertain`. La estructura y los
vínculos se validan, pero esto no demuestra automáticamente la veracidad de cada
frase. Las dudas permanecen en el expediente local para revisión. Si la ficha
oficial contiene una foto, el envío vuelve a consultarla, comprueba nombre, fecha
y referencia, y sube la imagen antes de crear el draft. Si la identidad no coincide,
detiene el envío. Si la ficha no tiene foto, usa la imagen genérica configurada.
Las fotos no se guardan en los expedientes ni se envían al modelo. No se inventan
fotografías, ubicaciones privadas ni detalles que no consten en fuentes oficiales.

## Verificación

```sh
python3 -m unittest -v
```

El login de la API oficial se verificó con las credenciales proporcionadas. La
creación de drafts se prueba con respuestas simuladas: no se enviaron artículos
ficticios a la cola que recoge el otro bot. Falta configurar OpenAI para ejecutar
el recorrido con un artículo real.

Referencias:

- [OpenAI: búsqueda web](https://developers.openai.com/api/docs/guides/tools-web-search)
- [OpenAI: salidas estructuradas](https://developers.openai.com/api/docs/guides/structured-outputs)
- [Arkansas: recursos oficiales](https://arkansasag.gov/divisions/community-relations/missing-persons/)
