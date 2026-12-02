# Centro de bots FTPV

## Generación de texto y credenciales

Los bots de Fayetteville leen un único archivo privado: `.env` en la raíz de
`bot_kali`. Edita allí `DEEPSEEK_API_KEY` y `TEXT_GENERATION_PROVIDER`;
actualmente el proveedor principal es `deepseek`. Las rutas `.env` antiguas de
los bots son enlaces a ese mismo archivo. Las variables que solo corresponden
a un bot usan el prefijo `BOT__<ruta_de_carpeta>__`, con `/` reemplazada por
`__`. `bot_theroberts` de la raíz es un proyecto independiente.

Todos comparten el Python de `bot_kali/.venv`. El archivo
`bot_kali/requirements.txt` reúne las dependencias de los bots, el panel y el
decodificador de imágenes. Desde la raíz, para instalar o actualizar:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

El panel selecciona este intérprete para sus bots cuando existe. Los procesos
ya iniciados deben reiniciarse; un servicio instalado por separado debe volver
a instalarse para actualizar su ruta de Python.

Para comprobar Chat Completions y Search sin publicar nada, desde la raíz ejecuta
`python3.13 bot_control_panel/check_deepseek.py --search`. La prueba hace una
solicitud mínima a cada API y puede generar un cargo pequeño. Reinicia los bots
que ya estén ejecutándose para que carguen los cambios de `.env`.

Flujo operativo actualizado: los recolectores, incluidos los tres bots de elecciones,
envían artículos a Draft. Publicación cada 10 minutos es el único publicador activo;
Publicación por hora se conserva en el panel y queda detenido. Las elecciones registran
sus imágenes revisadas y borradores en la cola del publicador.
Todos los recolectores reciben una instrucción explícita de escribir en inglés.
El filtro de idioma comprueba los campos editoriales antes de enviarlos y el
publicador vuelve a comprobar el texto antes de publicarlo. Los borradores
detectados en español u otro idioma quedan bloqueados. El detector local vive en
`language_deps/`; para restaurarlo: `python3 -m pip install --target language_deps langdetect==1.0.9`.
La regla común exige una redacción natural, precisa y sin frases de relleno ni
experiencias o citas inventadas. Los artículos electorales utilizan fotografías
reales relacionadas con el candidato, la institución o el lugar de la noticia.
Se seleccionan fotografías grandes de Wikimedia Commons con autor, fecha y
licencia comprobados. Los créditos en inglés identifican las fotografías de
archivo. Se descartan mapas, logotipos, ilustraciones, imágenes pequeñas y fotos
de otro lugar. Cada artículo conserva su asignación y los demás artículos usan
otra fotografía; los reintentos reutilizan su propia imagen. Si no hay una foto
adecuada, el artículo queda pendiente y no recibe una portada geométrica.

Panel web en español que reutiliza las sesiones tmux y el registro privado de `bot_tmux_monitor`. Al activar un bot, crea su sesión si no existe, incluso si no hay ningún servidor tmux iniciado. No inicia bots automáticamente. El catálogo muestra los bots principales que pasaron la comprobación de configuración y acceso; excluye copias y generaciones anteriores. Publicación cada 10 minutos es fundamental y permanece visible aunque falle su comprobación de acceso, con una advertencia y sus controles disponibles.

## Iniciar la app en este equipo

Abre una terminal y ejecuta:

```sh
cd /ruta/a/bot_kali/bot_control_panel
../.venv/bin/python app.py --tcp --host 127.0.0.1 --port 8765
```

Espera el mensaje `Panel listo: http://127.0.0.1:8765` y abre **http://127.0.0.1:8765** en el navegador. Deja la terminal abierta mientras usas la app.

Para entrar, usa el usuario **admin**. Consulta la contraseña inicial en otra terminal:

```sh
cd /home/parallels/Desktop/bot_control_panel
cat private/acceso.txt
```

El archivo se crea al iniciar la app por primera vez. Si ya cambiaste la contraseña en **Ajustes**, utiliza la nueva; el archivo conserva la inicial. Iniciar el panel no activa los bots: sus controles están dentro de la app.

## Preparación inicial

Necesitas Python 3.10 o superior, `tmux` y `ps`. Para el enlace público también necesitas `cloudflared`. Puedes comprobarlos con:

```sh
python3 --version
tmux -V
command -v ps
cloudflared --version
```

Si las dependencias de Python aún no están instaladas, usa el entorno compartido de la raíz:

```sh
cd /ruta/a/bot_kali
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Usa `bot_kali/.venv/bin/python` para iniciar el panel o activa el entorno con `source .venv/bin/activate` desde la raíz. Si `python3 -m venv` indica que falta `ensurepip`, instala el paquete `python3-venv` de tu sistema. Las carpetas y configuraciones de los bots también deben existir en este equipo para poder controlarlos.

## Iniciar la app con enlace público

Esta modalidad requiere dos terminales abiertas. En la primera, inicia el panel con su socket predeterminado:

```sh
cd /ruta/a/bot_kali/bot_control_panel
../.venv/bin/python app.py
```

Cuando aparezca `Panel listo: socket local ...`, abre la segunda terminal e inicia el túnel:

```sh
cd /ruta/a/bot_kali/bot_control_panel
../.venv/bin/python cloudflare.py
```

El túnel muestra una dirección `https://...trycloudflare.com`. También puedes consultar el enlace generado desde otra terminal:

```sh
cd /home/parallels/Desktop/bot_control_panel
cat private/enlace.txt
```

Abre ese enlace en el navegador y entra con las mismas credenciales. El enlace puede cambiar cada vez que reinicias el túnel; consulta el archivo después de que aparezca la nueva dirección. El enlace solo funciona mientras el panel y el túnel estén activos y el equipo tenga conexión a Internet.

Para esta modalidad, inicia siempre el túnel con `python3 cloudflare.py`. Ejecutar directamente `cloudflared tunnel --url http://127.0.0.1:8765` genera un enlace que no se registra en la lista de hosts autorizados y apunta a un puerto que el panel por socket no utiliza.

En esta modalidad, el panel escucha en `private/panel.sock`. Para abrir `http://127.0.0.1:8765`, utiliza el comando con `--tcp` de la primera sección. `cloudflare.py` necesita el panel iniciado sin `--tcp`, porque se conecta al socket. El túnel guarda y autoriza automáticamente su enlace en `private/enlace.txt` y `private/settings.json`.

## Dejarla funcionando al cerrar la terminal

Para ejecutar la modalidad con enlace público en segundo plano, puedes usar `tmux`. Primero comprueba si las sesiones ya existen:

```sh
tmux list-sessions
```

Si no existen, inicia el panel:

```sh
tmux new-session -d -s web-bot-manager -c /ruta/a/bot_kali/bot_control_panel '../.venv/bin/python app.py'
tmux attach-session -t web-bot-manager
```

Espera a ver `Panel listo`, y pulsa **Ctrl+B**, suelta las teclas y pulsa **D** para salir de la sesión sin detener el panel. Después inicia el túnel:

```sh
tmux new-session -d -s cloudflared-bot-controlpanel -c /ruta/a/bot_kali/bot_control_panel '../.venv/bin/python cloudflare.py'
```

Sustituye `/ruta/a/bot_kali` por la ruta real del proyecto. Puedes volver a consultar la salida con `tmux attach-session -t web-bot-manager` o `tmux attach-session -t cloudflared-bot-controlpanel`. El panel y el túnel siguen funcionando al cerrar el chat o la terminal; estas sesiones no configuran el inicio automático después de reiniciar el equipo.

## Detener o reiniciar la app

Pulsa **Ctrl+C** en la terminal del panel. Si usas el enlace público, detén primero el túnel con **Ctrl+C** en su terminal y después el panel. Si están en `tmux`, entra en cada sesión con los comandos anteriores y pulsa **Ctrl+C**.

Para reiniciar, vuelve a ejecutar los comandos de la modalidad elegida. Detener el panel no detiene los bots que ya están trabajando; para detener un bot utiliza su control en la app antes de cerrar el panel.

## Problemas al iniciar

- **`ModuleNotFoundError`**: activa `.venv` e instala `requirements.txt` siguiendo Preparación inicial.
- **`cloudflared` o `tmux` no encontrado**: instala el programa que falta en el sistema. Para abrir el panel local no necesitas `cloudflared`.
- **`El panel ya está escuchando en este socket`**: ya hay un panel iniciado. Consulta sus sesiones de `tmux` o detén la instancia anterior antes de reiniciarlo.
- **`Address already in use`**: el puerto local está ocupado. Puedes usar `python3 app.py --tcp --host 127.0.0.1 --port 8766` y abrir **http://127.0.0.1:8766**.
- **`Inicia primero el panel con python3 app.py`**: inicia el panel en la primera terminal sin `--tcp` y espera el mensaje `Panel listo` antes de iniciar el túnel.
- **El enlace público no abre**: revisa que ambas terminales sigan activas y que estés usando el último enlace generado por el túnel.
- **`Host no autorizado`**: el dominio que abriste no está registrado en el panel. Si iniciaste el túnel directamente con `cloudflared`, detenlo con **Ctrl+C**, comprueba que el panel esté iniciado con `python3 app.py` y ejecuta `python3 cloudflare.py`. Abre el nuevo enlace de `private/enlace.txt`; se autoriza automáticamente sin reiniciar el panel.
- **`502: Bad gateway`**: el túnel no puede conectar con el panel. Si el panel indica `socket local`, utiliza `python3 cloudflare.py` para conectarlo al socket.

Todo el panel está en `/home/parallels/Desktop/bot_control_panel`: código, recursos web, monitor en `monitoring/`, regla compartida, pruebas y configuración privada. Los enlaces de compatibilidad del monitor y la regla en Desktop apuntan a esta carpeta. Los bots mantienen sus carpetas de trabajo.

## Controles

Selecciona un bot para activar, detener con SIGINT, reiniciar, consultar terminal, cambiar opciones de CLI o editar los límites y plantillas disponibles. El panel descubre opciones leyendo el código mediante AST, sin ejecutar sus programas. No admite comandos de shell arbitrarios. Un bot activo debe detenerse antes de cambiar opciones. Arranques y paradas utilizan el bloqueo compartido del monitor y no matan las sesiones ni los otros bots.

**Activar** prepara la carpeta del socket y crea la sesión tmux del bot seleccionado cuando hace falta. Ejecuta su comando guardado en su carpeta de trabajo y con sus variables de entorno. Si la sesión ya existe, abre una ventana `monitor-control`; si el bot ya está activo, evita iniciar otra instancia. No hace falta abrir una sesión manualmente antes de usar este control.

El catálogo incluye Comentarios negativos y Conspiración (The People's Voice). Noticias locales utiliza la carpeta `publisher_localnews`; conserva el identificador de sesión `publicher_localnews` por compatibilidad. Conspiración publica en la categoría `Opinion` y reutiliza `.env` y `publisher_account.txt` de `conspiration_bot/publisher_entertainment`. Business y Lifestyle son categorías distintas; los nuevos arranques de Lifestyle usan su propio estado y carpeta de borradores.

Forbes · Temas polémicos (`bot_forbes/`) y ProPublica · Investigación
(`bot_propublica/`) leen sus RSS y redactan notas originales con la API de OpenAI.
En modo «Trabajar en el sitio», `--send-drafts` las envía al Draft remoto para
el publicador de diez minutos. Reutilizan la clave y la cuenta de Business;
comprueban que esta cuenta sea elegible. Cada nota enlaza su fuente y utiliza
la imagen destacada de la fuente tras pasar el filtro de seguridad. Consulta
los README de ambos bots.

Los recolectores Forbes y ProPublica tienen servicios de usuario `systemd` que arrancan tras reiniciar el equipo y leen las opciones guardadas en el panel. Cuando esos servicios están instalados, los botones Activar, Detener y Reiniciar del panel los controlan mediante `systemd`. El publicador de cada 10 minutos usa su servicio existente. Consulta `CONTINUIDAD.md` para el estado y los límites de la recuperación.

Para volver a comprobar los bots después de actualizar credenciales o renovar la sesión administradora, ejecuta `python3 verify_bots.py`. También puedes comprobar solo algunos, por ejemplo `python3 verify_bots.py bot_negativos publisher_conspiration publicher_localnews`. Verifica acceso y fuentes sin generar texto ni publicar contenido, y guarda el informe en `private/bot-verification.json`. Los bots que fallan quedan fuera de la lista salvo Publicación cada 10 minutos, que permanece visible como «Revisar acceso» y permite volver a intentar el arranque después de renovar la sesión. El informe conserva el motivo del fallo. Recarga el panel después de la comprobación. Si cambias código o dependencias, reinicia el panel para que vuelva a comprobar la carga de los programas.

Modo observar: desactiva `--send-drafts`/`--publish`/`--live`; en los publicadores por horario utiliza `--check`; Experience utiliza `--scan-only`. En las otras variantes previsualiza según su CLI, puede consumir IA y guardar borradores locales. Las comprobaciones de cuenta y consultas se seleccionan en Modo y opciones. Para publicar una sola vez desde los publicadores por horario selecciona modo de trabajo y activa `once`.

El estado Activo significa que existe un proceso, no que cada publicación funcione. El terminal puede incluir errores históricos. No hay reinicio automático ante límites HTTP o accesos rechazados. Las sesiones de Codex, los módulos auxiliares, las pruebas y Findme (buscador personal) no son bots de FTPV.

### Conteos del publicador de cada 10 minutos

El publicador solo procesa artículos de cuentas con rol **admin** o **advertiser**, leído del valor seleccionado en el formulario de rol de cada usuario y comprobado de nuevo antes de publicar. Las etiquetas antiguas «Publisher» y «Commenter» no sustituyen ese valor; la insignia de rol solo se usa si no hay selector (como en las cuentas admin). Los demás roles y las cuentas sin rol reconocido quedan excluidos. Las categorías de artículos se descubren dentro de esas cuentas; se mantiene un artículo por categoría cada diez minutos.

El bloque **Artículos** muestra la cola de **En draft** que puede procesar ese publicador y **Publicados hoy**, que cuenta únicamente los registros confirmados (`published`) de su historial local. El día se calcula en `America/Los_Angeles` según la fecha del registro del bot; los envíos inciertos y las publicaciones de otros bots quedan excluidos. El historial local se consulta cada minuto y la cola remota cada cinco minutos. **Actualizar conteo** permite consultar antes. Si falta acceso al sitio, se muestra «Conteo no disponible» o el último conteo con su fecha, nunca un cero supuesto.

### Cambiar usuarios y contraseñas

Selecciona un bot y abre **Cuentas**. Puedes cambiar el correo, reemplazar la contraseña y añadir o quitar cuentas cuando el bot admite varias. Las contraseñas existentes no se muestran: deja el campo vacío para conservarlas. Detén el bot antes de guardar; si comparte el archivo con otro bot, el panel muestra cuáles son y exige detenerlos también. Las cuentas nuevas necesitan contraseña, no se aceptan correos duplicados y los bots de rotación conservan un mínimo de dos cuentas.

Para configurar **Publicación cada 10 minutos**, abre su pestaña **Cuentas**, introduce el correo y la contraseña administradores y pulsa **Guardar cuentas**. El panel comprueba el rol administrador antes de guardar `bot_publica_10min/account.txt` con permisos `0600` y renovar las cookies. La contraseña existente no se muestra; un campo vacío la conserva. El publicador utiliza ese archivo para renovar automáticamente el acceso API y la sesión web. También puedes guardarlo con `python3 inspect_panel.py --save-account` desde su carpeta. Conserva la sesión anterior si falla la comprobación. Tras guardar, puedes volver a activar el bot y actualizar el conteo de borradores. Los bots cuyas cuentas se editan permanecen visibles con un aviso hasta volver a comprobar su acceso.

Comprobación del 1 de octubre de 2026: 11 bots principales validaron configuración y acceso; los publicadores de fuentes externas también validaron su lectura. Salud respondió HTTP 401. Bienvenida y los publicadores por hora y cada 10 minutos necesitan renovar la sesión administradora. Publicación cada 10 minutos permanece en el panel por ser fundamental; Bienvenida y Publicación por hora quedan excluidos hasta pasar otra comprobación. Las comprobaciones de cuentas de comentarios y respuestas autenticaron una cuenta por bot; las pruebas locales cubren publicación con respuestas simuladas. La comprobación no demuestra que todas las cuentas o futuras publicaciones funcionen.

## Respuestas y moderación

El historial SQLite muestra los textos guardados por AuthorResponder, Diferenciador y Bienvenida. Las versiones que solo guardan hashes/IDs necesitan consultar el sitio: elige un artículo del historial o del explorador paginado y pulsa Consultar sitio. Se leen todas sus páginas de comentarios y respuestas. La atribución al bot usa textos e IDs de autor conocidos; otros comentarios se muestran por ID de usuario sin atribuirlos falsamente. Las observaciones son reglas locales: etiquetas antiguas, textos repetidos y envíos sin confirmar.

La API pública no ofrece DELETE. El panel reutiliza la sesión Admin guardada en `bot_publica/.private/bot.cookies` o las credenciales de moderación que guardes. Antes de eliminar, comprueba el texto, el autor y el ID público y encuentra el formulario real del sitio para ese comentario. Muestra una confirmación de cinco minutos. Al confirmar vuelve a comprobarlo, envía una sola vez y verifica su ausencia. No borra el historial de deduplicación del bot. El sitio puede eliminar respuestas relacionadas. Las operaciones quedan auditadas en private/audit.jsonl; no guarda contraseñas ni texto completo en la auditoría.

Bienvenida reutiliza la sesión Admin del publicador, verifica el rol de la cuenta actual y consulta la lista paginada de usuarios para identificar las categorías reales. Ignora roles desconocidos, admin y advertiser. Si la sesión caduca, se detiene: renueva la sesión del publicador mediante su flujo habitual (`bot_publica/inspect_panel.py`). No guarda la contraseña del administrador. Los comentarios deben conservar los formularios y la estructura de hilos que utiliza el bot original.

Se protege el acceso mediante contraseña, cookie HttpOnly/SameSite, comprobación CSRF/Origin y lista de hosts admitidos. Los registros ocultan claves y contraseñas conocidas. La configuración privada existente puede contener credenciales: no compartir esas carpetas.

## Validar

### Imágenes de los publishers

Los colectores utilizan la imagen principal de la noticia que resumen: primero los metadatos de portada de la página y las imágenes del propio artículo o feed. Los eventos conservan la imagen de su ficha original. La subida conserva esa imagen; no dibuja banners, no busca sustitutos de otro tema ni genera ilustraciones. Las cachés antiguas de imágenes generadas se descartan. Si no hay una imagen principal verificable, el artículo queda pendiente.

Los publishers principales y sus copias usan `bot_image_guard.py` antes de crear el artículo. Solo descargan imágenes por HTTPS desde IP públicas; cada redirección se valida y la conexión se fija a la IP validada para evitar cambios de DNS. La descarga no utiliza cookies, tokens de publicación ni proxies del entorno. Se limita a 5 MiB y a JPEG, PNG, WebP o GIF estático, comprobados por su contenido y tipo declarado.

Un proceso separado, sin variables de credenciales heredadas y con límites de memoria, CPU y tiempo, verifica el archivo completo (máximo 20 millones de píxeles), lo decodifica y genera un JPEG nuevo de hasta 4096 píxeles por lado. No conserva metadatos ni bytes añadidos. No es un sandbox completo del sistema operativo ni un antivirus. El decodificador usa el Python compartido de `bot_kali/.venv`:

```sh
cd /ruta/a/bot_kali
.venv/bin/python -m pip install -r requirements.txt
```

`/home/parallels/Desktop/bot_image_guard.py` enlaza al módulo del panel, igual que la regla compartida de texto. Se debe mantener actualizado Pillow en el entorno compartido.

Solo el archivo reconstruido se envía a `POST /api/v1/media/images`, una vez y sin seguir redirecciones. El artículo utiliza la ruta `/static/...` devuelta por esa subida. Nunca utiliza la URL externa como alternativa si falla la subida. Tampoco se permiten imágenes incrustadas, scripts o atributos activos dentro del HTML del artículo. Si falla la descarga, validación o subida, ese artículo no se envía. La API documenta un límite de 30 subidas por usuario y hora; HTTP 429 bloquea el envío, sin reintento inmediato del archivo.

Esta protección se aplica a nuevos envíos. No revisa archivos antiguos del servidor, no demuestra la causa de un posible incidente y no sustituye las restricciones de ejecución y almacenamiento del servidor. Referencias: [OWASP: File Upload](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html), [Pillow: Image](https://pillow.readthedocs.io/en/stable/reference/Image.html).

`python3 -m unittest discover -s /home/parallels/Desktop/bot_control_panel/tests -v`

Las pruebas de moderación usan respuestas simuladas; durante la creación del panel no se borraron comentarios reales ni se activaron publicadores.

Todos los generadores anteponen la regla común de `bot_output_guard.py` y validan el texto antes del envío. Se bloquean etiquetas de automatización y presentaciones de bot/IA; la validación también se aplica a plantillas y comentarios fijos guardados desde el panel. Los publicadores por horario no generan respuestas.

Prueba opcional del enlace real en navegador: `PLAYWRIGHT_NODEJS_PATH=/usr/bin/node python3 tests/browser_smoke.py` (usa Playwright y Chromium instalados en este equipo; no activa bots ni elimina comentarios).
