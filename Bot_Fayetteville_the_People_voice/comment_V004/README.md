# Bot de comentarios

El bot consulta artículos mediante la API, genera comentarios en inglés y puede
publicarlos con las cuentas de `accounts.txt`. Por defecto solo previsualiza;
para publicar es necesario indicar `--publish`.

## Instalación

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
cp .env.example .env
cp accounts.example.txt accounts.txt
```

Configura `.env`:

```env
SITE_BASE_URL=http://127.0.0.1:5001
OPENAI_API_KEY=tu_api_key
OPENAI_MODEL=gpt-4o-mini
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

Los bots coordinan las solicitudes de OpenAI por clave mediante `bot_control_panel/generation_control.py`. Ante saldo o cuota agotados suspenden nuevas solicitudes durante una hora; después una única solicitud comprueba si el acceso se recuperó. Los límites temporales respetan `Retry-After` y aumentan la espera si se repiten. La pausa se conserva tras reinicios sin guardar la clave. El bot puede estar activo y esperando saldo; eso no confirma una nueva publicación.
