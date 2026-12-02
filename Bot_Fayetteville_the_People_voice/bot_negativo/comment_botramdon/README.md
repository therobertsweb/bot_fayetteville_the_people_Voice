# Bot de comentarios para Fayetteville The People Voice

Para comentarios negativos y respuestas con exclusión de contenido propio por
cuenta, consulta [README_NEGATIVE.md](README_NEGATIVE.md) y ejecuta
`python3 negative_bot.py`.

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
cd /Users/work/Desktop/comment_bot
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
cp .env.example .env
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
```

`SITE_BASE_URL` debe apuntar al servidor de la aplicación. Para una instalación
remota, usa la URL HTTPS real del sitio.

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
