# Bot de comentarios

El bot consulta artículos mediante la API, genera comentarios en inglés y puede
publicarlos con las cuentas de `accounts.txt`. Por defecto solo previsualiza;
para publicar es necesario indicar `--publish`.

## Instalación

```bash
cd ..
.venv/bin/python -m pip install -r requirements.txt
cd comment_V004
cp accounts.example.txt accounts.txt
```

Configura `.env`:

```env
SITE_BASE_URL=http://127.0.0.1:5001
OPENAI_API_KEY=tu_api_key
OPENAI_MODEL=gpt-4o-mini
GEMINI_API_KEY=tu_clave_de_gemini
GEMINI_MODEL=gemini-3.5-flash-lite
```

Configura `accounts.txt` con una cuenta autorizada por línea:

```text
email1@example.com|password1
email2@example.com|password2
```

Las cuentas duplicadas por email se leen una sola vez. Las contraseñas y las
claves no deben compartirse ni subirse al repositorio.

## Funcionamiento

Cada artículo pendiente se procesa así:

1. Consulta todas las páginas de comentarios para identificar autores existentes
   y registrar los textos que la API devuelva en el campo `content`.
2. Inicia sesión con cada cuenta y conserva su sesión durante la ejecución,
   incluidos los ciclos de `--watch`. Las cuentas con login rechazado por 401
   se omiten durante el resto de esa ejecución.
3. Selecciona las cuentas que aún no han comentado y mezcla su orden al azar
   para ese artículo. Un orden puede coincidir por casualidad con el anterior.
4. Descarga el contenido del artículo una sola vez para todas esas cuentas.
5. Genera un comentario por cuenta, variando el enfoque solicitado al modelo.
6. Comprueba que el texto no figure en el historial conocido antes de publicarlo.
7. Marca el artículo como completado cuando todas las cuentas configuradas
   tienen un comentario confirmado. Una cuenta fallida impide marcarlo completo.

El bot no crea artículos. Usa estos endpoints del sitio:

```text
GET  /api/v1/posts
GET  /api/v1/posts/<post_id>
GET  /api/v1/posts/<post_id>/comments
POST /api/v1/auth/login
POST /api/v1/posts/<post_id>/comments
POST /api/v1/comments/<draft_id>/publish
```

La generación de texto usa la API de OpenAI. Las publicaciones se crean primero
como borradores y después se publican.

## Control de carga

- Pausa mínima predeterminada de **2 segundos entre peticiones HTTP**, compartida
  por todas las cuentas y las solicitudes de generación.
- Pausa predeterminada de **5 segundos entre comentarios**.
- Reutilización de las sesiones de las cuentas durante toda la ejecución.
- Los artículos guardados como completados no vuelven a auditarse.
- Una respuesta HTTP 429 aplaza la siguiente petición al menos 60 segundos y
  respeta `Retry-After` si indica una espera mayor, en segundos o como fecha HTTP.
- No se reintentan automáticamente las peticiones de escritura: una respuesta
  perdida podría corresponder a una publicación que sí se realizó.

Estos intervalos reducen la carga; ajústalos a los límites de tu servidor.

## Protección contra duplicados

`processed.json` conserva los artículos completados, las huellas de los textos
reservados para publicación y las reservas por artículo y usuario. Se utiliza
al publicar tanto con `--watch` como sin él. La escritura del archivo es atómica.

La comparación ignora mayúsculas, espacios y puntuación. Si el modelo devuelve
un texto repetido, se omite; no se entra en un bucle de regeneración. En modo
`--watch`, una cuenta que quedó sin comentario puede volver a intentarse en
otro ciclo. No se detectan paráfrasis con palabras distintas.

Antes de enviar un comentario se reserva su texto y su autor en el archivo de
estado. Si falla la creación del borrador o su publicación, esa reserva se
conserva para evitar duplicados al reiniciar. Esto puede dejar una cuenta sin
comentar: revisa el resultado en el servidor y el borrador antes de quitar
manualmente su ID de usuario de `reserved_authors` para ese artículo. No borres
todo el historial para reintentar.

Los archivos de estado antiguos con solo `processed_post_ids` siguen siendo
válidos. Sus artículos completados se omiten, por lo que sus textos históricos
no se incorporan automáticamente al historial. La protección textual cubre
los textos registrados desde este cambio y los comentarios leídos de artículos
pendientes cuyo contenido exponga la API. No elimina duplicados ya existentes.

Ejecuta **una sola instancia del bot** con el mismo archivo de estado; no hay
bloqueo entre procesos. Si agregas cuentas nuevas, los artículos ya completados
seguirán omitiéndose. Para revisarlos, elimina únicamente sus IDs de
`processed_post_ids`, conservando las huellas y las reservas.

## Uso

Listar artículos sin generar ni publicar:

```bash
python3 bot.py --list-api
```

Previsualizar (puede consumir llamadas de generación a OpenAI):

```bash
python3 bot.py --accounts accounts.txt
```

La previsualización lee el historial y comprueba duplicados durante ese ciclo,
pero no publica ni guarda cambios en el archivo de estado.

Publicar los comentarios pendientes:

```bash
python3 bot.py --accounts accounts.txt --publish
```

Buscar artículos nuevos cada **10 minutos**, después de terminar cada ciclo:

```bash
python3 bot.py --accounts accounts.txt --publish --watch
```

Aumentar las pausas si el servidor necesita menos carga:

```bash
python3 bot.py --accounts accounts.txt --publish --watch --request-interval 5 --delay 15
```

Detén el bot con `Ctrl+C`. Si ya tenías una instancia ejecutándose, detenla antes
de iniciar la versión actualizada.

### Opciones

| Opción | Función | Valor predeterminado |
| --- | --- | --- |
| `--base-url` | URL del servidor | `SITE_BASE_URL` o `http://127.0.0.1:5001` |
| `--accounts` | Archivo `email\|password` | `accounts.txt` |
| `--urls` | Archivo con URLs o slugs seleccionados | Todos los artículos |
| `--list-api` | Lista los artículos y termina | Desactivado |
| `--publish` | Habilita publicaciones | Desactivado |
| `--watch` | Repite la consulta cada 600 segundos tras cada ciclo | Desactivado |
| `--state` | Archivo de historial | `processed.json` |
| `--request-interval` | Pausa mínima entre peticiones HTTP | 2 segundos |
| `--delay` | Pausa entre comentarios | 5 segundos |
| `--comment` | Texto fijo, sin generación con OpenAI | Generación automática |

Los intervalos no pueden ser negativos. `--comment` también pasa por el control
de duplicados: un mismo texto fijo no se publica para todas las cuentas.

Un archivo opcional `urls.txt` puede contener:

```text
https://example.com/blog/article-slug
another-article-slug
```

Para usarlo:

```bash
python3 bot.py --urls urls.txt --accounts accounts.txt --publish
```

## Errores y pruebas

Un 401 durante el login omite la cuenta: revisa las credenciales y su estado.
Un 429 activa la espera compartida: evita reiniciar repetidamente el bot.
Una reserva pendiente requiere revisar el servidor antes de reintentar.

Ejecuta las pruebas locales con:

```bash
python3 -m unittest -v
```

Las pruebas simulan las APIs: verifican el control de textos repetidos entre
reinicios, el orden mezclado, la descarga única del contenido, la reutilización
de sesiones, la omisión de cuentas fallidas y artículos completados, la
previsualización sin escritura y la espera ante un 429. No publican en el sitio.

## Renovación de acceso

Renueva tokens antes de su vencimiento y una vez ante un rechazo 401 explícito, conservando el ID de borrador al publicar. Un bloqueo impide dos instancias sobre el mismo historial. Solo se liberan reservas cuando la creación fue rechazada explícitamente; los resultados inciertos permanecen reservados.

## Recuperación de generación (16 de octubre de 2026)

Los bots coordinan las solicitudes de OpenAI por clave mediante `bot_control_panel/generation_control.py`. Ante saldo o cuota agotados suspenden nuevas solicitudes a OpenAI durante una hora; si `GEMINI_API_KEY` está configurada, las solicitudes de texto usan Gemini durante esa pausa. Después una única solicitud comprueba si OpenAI se recuperó. Los límites temporales respetan `Retry-After` y aumentan la espera si se repiten. Gemini también pausa las solicitudes cuando alcanza su propio límite. Las pausas se conservan tras reinicios sin guardar las claves. El bot puede estar activo y esperando cuota; eso no confirma una nueva publicación.

Para usar primero el nivel gratuito de Gemini y evitar cargos de OpenAI por estas solicitudes de texto, añade `TEXT_GENERATION_PROVIDER=gemini` al `.env`. Obtén la clave en [Google AI Studio](https://aistudio.google.com/apikey) y verifica que pertenezca a un proyecto con nivel gratuito. El nivel gratuito tiene límites por minuto y por día; no garantiza generación ilimitada. Esta opción cubre las llamadas `chat/completions` del bot, no las de imágenes o `responses`.

También puedes usar tu cuenta de GitHub Copilot para texto. Instala e inicia sesión en [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli), y añade `TEXT_GENERATION_PROVIDER=copilot` al `.env` para usarlo desde el principio. Si prefieres OpenAI primero y Copilot solo cuando se agote el saldo de OpenAI, usa `COPILOT_FALLBACK=1`. Copilot se prueba antes que Gemini cuando ambos respaldos están configurados. `COPILOT_MODEL=auto` funciona con Copilot Free; el plan tiene una asignación mensual de créditos y puede agotarse. El bot no autoriza herramientas de Copilot para leer, escribir, ejecutar comandos ni consultar URLs.

Para generar texto en tu computadora con Ollama, instala Ollama, ejecuta `ollama pull llama3.2` y comprueba que el servidor local esté activo. Añade al `.env`:

```env
TEXT_GENERATION_PROVIDER=ollama
OLLAMA_MODEL=llama3.2
OLLAMA_BASE_URL=http://127.0.0.1:11434
```

En este modo no hace falta `OPENAI_API_KEY` para las llamadas de texto que usan el control compartido. Si prefieres OpenAI primero, conserva su clave y usa `OLLAMA_FALLBACK=1`; Ollama se intenta antes de Copilot y Gemini cuando OpenAI confirma saldo o cuota agotados. El bot solo acepta un servidor Ollama en la propia máquina y rechaza modelos `:cloud` para evitar desviar estas solicitudes a un servicio remoto. Necesitas espacio para el modelo y suficiente memoria para ejecutarlo. Esta integración cubre `chat/completions`, no las llamadas de imágenes o `responses`.

DeepSeek también puede generar texto con sus [API de Chat y Responses](https://api-docs.deepseek.com/). Configura `DEEPSEEK_API_KEY` y `DEEPSEEK_MODEL=deepseek-flash`. Para usarlo desde el principio, añade `TEXT_GENERATION_PROVIDER=deepseek`; en este modo no necesitas `OPENAI_API_KEY` para estas llamadas de texto. Para usarlo solo si OpenAI informa que se agotó el saldo o la cuota, conserva la clave de OpenAI y añade `DEEPSEEK_FALLBACK=1`. En ese caso se intenta después de Ollama, Copilot y Gemini. DeepSeek cobra por tokens según su [tarifa vigente](https://api-docs.deepseek.com/quick_start/pricing/): configurar la clave por sí sola no activa este respaldo. Si DeepSeek responde que no hay saldo o que alcanzó un límite temporal, los bots comparten una pausa antes de volver a intentarlo. La ruta `/v1/tools/search` que aparece en los ejemplos de DeepSeek devuelve resultados web; la generación de artículos y comentarios se hace mediante Chat o Responses.

Por defecto, `DEEPSEEK_REASONING_EFFORT=none` evita gastar tokens en razonamiento. Puedes cambiarlo a `low`, `high` o `max` si la calidad de un artículo lo requiere.
