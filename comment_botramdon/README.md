# Bot de comentarios para Fayetteville The People Voice

Bot independiente que descubre artículos mediante la API de Fayetteville The
People Voice, lee su contenido, genera un comentario en inglés y lo publica
mediante la API oficial.

## Cómo funciona

El bot usa este flujo:

```text
POST /api/v1/auth/login
GET  /api/v1/posts
GET  /api/v1/posts/<post_id>
POST /api/v1/posts/<post_id>/comments
POST /api/v1/comments/<draft_id>/publish
```

Los comentarios se crean primero como borradores y después se publican. El bot
mantiene un token independiente para cada cuenta.

Importante: `GET /api/v1/posts` solamente lee/lista artículos. El bot nunca usa
`POST /api/v1/posts`, que es el endpoint para crear artículos. Para comentar,
usa exclusivamente:

```text
POST /api/v1/posts/<post_id>/comments
POST /api/v1/comments/<draft_id>/publish
```

Por seguridad, el comportamiento predeterminado es la **previsualización**. No
se publica nada a menos que se use `--publish`.

## Instalación

```bash
cd /Users/newuser/Desktop/bot_kali
.venv/bin/python -m pip install -r requirements.txt
cd comment_botramdon
cp accounts.example.txt accounts.txt
cp urls.example.txt urls.txt
```

## Configuración

### Variables de entorno

Edita `.env`:

```env
SITE_BASE_URL=http://127.0.0.1:5001
OPENAI_API_KEY=tu_api_key
OPENAI_MODEL=gpt-4o-mini
GEMINI_API_KEY=tu_clave_de_gemini
GEMINI_MODEL=gemini-3.5-flash-lite
# Opcional para utilizar primero el nivel gratuito de Gemini:
TEXT_GENERATION_PROVIDER=gemini
```

`SITE_BASE_URL` debe apuntar al servidor de la aplicación. Para una instalación
remota, usa la URL HTTPS real del sitio.

La clave de Gemini debe pertenecer a un proyecto con nivel gratuito. Si OpenAI
informa que se agotó el saldo o la cuota, el bot usa Gemini para generar texto.
Con `TEXT_GENERATION_PROVIDER=gemini` lo usa desde el principio. El nivel gratuito
tiene límites y el bot espera cuando también se agota esa cuota.

También puedes iniciar sesión en GitHub Copilot CLI y usar
`TEXT_GENERATION_PROVIDER=copilot` para generar texto con Copilot desde el
principio. Con `COPILOT_FALLBACK=1`, lo usa cuando OpenAI informa que se agotó
el saldo o la cuota. Usa `COPILOT_MODEL=auto` si tienes Copilot Free. Copilot
tiene una asignación mensual de créditos que puede agotarse.

Para usar un modelo local sin consumir cuotas de API, instala Ollama, ejecuta
`ollama pull llama3.2` y configura `TEXT_GENERATION_PROVIDER=ollama` junto con
`OLLAMA_MODEL=llama3.2` en `.env`. El servidor debe estar activo en
`http://127.0.0.1:11434`. Con `OLLAMA_FALLBACK=1` y la clave de OpenAI conservada,
el modelo local se usa cuando OpenAI confirma saldo o cuota agotados.

Para usar DeepSeek, configura `DEEPSEEK_API_KEY` y, opcionalmente,
`DEEPSEEK_MODEL=deepseek-flash`. `TEXT_GENERATION_PROVIDER=deepseek` lo usa
desde el principio sin requerir una clave de OpenAI para estas llamadas de
texto. `DEEPSEEK_FALLBACK=1` lo activa solo cuando OpenAI informa saldo o
cuota agotados, después de Ollama, Copilot y Gemini. DeepSeek es [de pago por
tokens](https://api-docs.deepseek.com/quick_start/pricing/); la clave sola no
activa este respaldo. Los errores de saldo insuficiente y límite temporal
pausan las solicitudes compartidas entre bots.

`.env` ya no contiene credenciales de usuarios del sitio. Todas las cuentas se
leen exclusivamente desde `accounts.txt`.

### Varias cuentas

Edita `accounts.txt` con una cuenta por línea:

```text
email1@example.com|password1
email2@example.com|password2
email3@example.com|password3
```

El separador es una barra vertical (`|`). No uses comillas ni agregues espacios
innecesarios. Las cuentas deben estar verificadas, activas y autorizadas para
comentar.

Las cuentas se usan en rotación:

```text
Artículo 1 -> cuenta 1
Artículo 2 -> cuenta 2
Artículo 3 -> cuenta 3
Artículo 4 -> cuenta 1
```

El archivo `accounts.txt` está excluido de Git porque contiene contraseñas.

### Lista opcional de artículos

`urls.txt` puede contener una URL completa o un slug por línea:

```text
https://example.com/blog/article-slug
another-article-slug
```

Si no se usa `--urls`, el bot procesa los artículos descubiertos en
`GET /api/v1/posts`.

## Uso

### Comprobar la API

```bash
python3 bot.py --list-api
```

También puedes indicar explícitamente el servidor:

```bash
python3 bot.py --base-url http://127.0.0.1:5001 --list-api
```

### Previsualizar artículos

Todos los artículos:

```bash
python3 bot.py --accounts accounts.txt
```

Solo los artículos de `urls.txt`:

```bash
python3 bot.py --accounts accounts.txt --urls urls.txt
```

Los comentarios generados automáticamente siempre se solicitan en inglés.

### Publicar comentarios

Después de revisar la previsualización:

```bash
python3 bot.py --accounts accounts.txt --publish
```

Solo una selección:

```bash
python3 bot.py \
  --accounts accounts.txt \
  --urls urls.txt \
  --publish
```

Para probar el flujo con un comentario fijo, sin llamar a OpenAI:

```bash
python3 bot.py \
  --accounts accounts.txt \
  --urls urls.txt \
  --comment "This article raises an important question for the community."
```

El texto usado con `--comment` se publica exactamente como se escribe.

## Modo automático

Para que el bot siga ejecutándose y busque artículos nuevos cada hora:

```bash
python3 bot.py \
  --accounts accounts.txt \
  --publish \
  --watch
```

Cada ciclo:

1. Consulta la API.
2. Detecta artículos nuevos.
3. Ignora los artículos registrados como procesados.
4. Lee el contenido y genera el comentario.
5. Publica usando la siguiente cuenta de la rotación.
6. Guarda el estado después de una publicación exitosa.

El modo `--watch` consulta la API cada 10 minutos (600 segundos). El intervalo
es fijo y no necesita ningún parámetro adicional. El comando recomendado para
buscar artículos nuevos cada 10 minutos y publicar comentarios es:

```bash
cd /Users/work/Desktop/comment_bot

python3 bot.py \
  --base-url http://localhost:5001 \
  --accounts accounts.txt \
  --publish \
  --watch
```

El estado se guarda en `processed.json`. Para usar otro archivo:

```bash
python3 bot.py \
  --accounts accounts.txt \
  --publish \
  --watch \
  --state mi-estado.json
```

Si se usa `--urls` junto con `--watch`, solo se vigilan los slugs incluidos en
ese archivo. Sin `--urls`, se vigilan todos los artículos publicados que exponga
la API.

Detén el modo automático con `Ctrl+C`. Para que se inicie automáticamente
después de reiniciar el servidor, ejecútalo como servicio con `systemd`,
Supervisor o Docker.

## Seguridad y operación

- No subas `.env`, `accounts.txt` ni `processed.json` a Git.
- No compartas contraseñas ni claves API.
- Usa cuentas y artículos sobre los que tengas autorización.
- Respeta las reglas del sitio y conserva un intervalo entre publicaciones.
- Prueba primero sin `--publish`.
- El bot no marca un artículo como procesado si la publicación falla.

## Errores de autenticación

- `401 UNAUTHORIZED` significa que el email, la contraseña, la verificación de
  la cuenta o su estado activo no son válidos. Revisa esa línea de
  `accounts.txt`.
- `429 TOO MANY REQUESTS` significa que la API activó el límite temporal de
  intentos de login. Espera el tiempo indicado por el servidor antes de volver
  a probar; no reinicies repetidamente el bot.
- Si una cuenta falla, el bot la omite durante esa ejecución y continúa con las
  demás cuentas disponibles. Las contraseñas no se muestran en los mensajes.

En la última prueba contra `http://localhost:5001`, cuatro cuentas autenticaron
correctamente y una cuenta fue rechazada con `401 Invalid credentials or account
unavailable`. Revisa o elimina de `accounts.txt` cualquier cuenta que muestre
ese error. No vuelvas a intentar repetidamente mientras aparezca `429`, porque
la API aplica un límite temporal de intentos de login.

## Comando recomendado para producción

Después de verificar primero una previsualización, ejecuta el bot en modo
automático:

```bash
cd /Users/work/Desktop/comment_bot

python3 bot.py \
  --base-url http://localhost:5001 \
  --accounts accounts.txt \
  --publish \
  --watch
```

El comando anterior consulta artículos nuevos cada hora, rota entre las cuentas
válidas, publica comentarios en inglés y guarda los artículos publicados en
`processed.json`. Para comprobar el flujo sin publicar, elimina `--publish`.
