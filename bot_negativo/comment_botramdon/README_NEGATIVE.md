# Bot de comentarios negativos

`negative_bot.py` usa el bot original para generar críticas breves en inglés
sobre el evento, la acción, la decisión o la noticia descritos en el artículo.
Los comentarios expresan reservas sobre aspectos concretos del tema y las
respuestas contestan la postura del otro usuario sobre ese tema. No evalúan
la redacción, la estructura ni la información que falta en el artículo.
Las críticas expresan desacuerdo sin insultos personales ni acusaciones inventadas.

Cada cuenta de `accounts.txt` procesa los artículos ajenos y puede responder
comentarios ajenos. No se reparte un artículo entre cuentas: cada cuenta tiene
su propio registro de acciones. Tampoco responde comentarios dentro de un
artículo suyo. Si no puede verificar al autor, omite el artículo o comentario.

## Uso

Desde esta carpeta, instala `requirements.txt` y configura `.env` y
`accounts.txt` como en el bot original (una cuenta `email|password` por línea).

Previsualizar comentarios y respuestas:

```bash
python3 negative_bot.py --accounts accounts.txt
```

Publicar y buscar artículos y comentarios nuevos cada 10 minutos:

```bash
python3 negative_bot.py --accounts accounts.txt --publish --watch
```

Solo comentarios nuevos o solo respuestas:

```bash
python3 negative_bot.py --mode comments
python3 negative_bot.py --mode replies
```

También admite `--urls urls.txt`, `--delay 5`, `--interval 600`,
`--state otro-estado.json` y `--comment "I disagree with this reasoning."`.
El texto fijo se usa literalmente tanto en comentarios como en respuestas.
Sin `--publish` no crea borradores ni publica comentarios.

## Contrato de API configurado

La copia local de OpenAPI 2.0.0 de Fayetteville The People Voice confirma
`user.id` en el login, `author.id` en artículos, `author_id` en comentarios
y `parent_id` para respuestas. Los endpoints y esquemas relevantes se conservan
en `api-contract.json`. La configuración `.env` usa ese contrato:

- El login devuelve `access_token` y opcionalmente `user` o `data.user` con
  `id` y/o `email`. Si no devuelve ID, consulta `GET /api/v1/auth/me`.
- El detalle del artículo y cada comentario identifican al autor con
  `author_id`, `user_id`, `created_by_id`, `author_email`, `user_email`, o un
  objeto `author`, `user` o `created_by` que contiene `id` o `email`.
- `GET /api/v1/posts/{post_id}/comments` devuelve
  `{"data": [{"id": 1, "content": "Texto", "user_id": 2}], "pages": 1}`.
- Para responder, crea un borrador en
  `POST /api/v1/posts/{post_id}/comments` con `content` y `parent_id`.
  Debe devolver `data.id` y aceptar la publicación posterior con
  `POST /api/v1/comments/{draft_id}/publish`.

Se pueden adaptar las rutas y el campo de relación desde `.env`:

```env
API_ME_PATH=/api/v1/auth/me
API_COMMENTS_PATH=/api/v1/posts/{post_id}/comments
API_REPLY_PATH=/api/v1/posts/{post_id}/comments
API_REPLY_PARENT_FIELD=parent_id
```

`API_REPLY_PATH` también admite `{comment_id}`. El login documentado devuelve el ID del usuario, por lo que no requiere
consultar la ruta de perfil alternativa. No se ha publicado contenido durante
la configuración. La dirección configurada es `https://fayettevillethepeoplevoice.com`.
La lista de artículos respondió HTTP 200 durante la comprobación de conexión.

## Estado y pruebas

`negative_processed.json` guarda acciones por cuenta, artículo y comentario
respondido después de publicar correctamente. Se consulta también en ejecuciones
sin `--watch`, para evitar repetir acciones. La previsualización no modifica
el archivo. Una acción fallida puede reintentarse; si el servidor publica pero
se pierde la respuesta HTTP o falla el guardado local, conviene verificar en
la aplicación antes de reintentar.

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```

Las pruebas simulan dos cuentas, la exclusión de artículos y comentarios
propios, autores desconocidos, persistencia, acciones repetidas y publicación
fallida.

## Arranque configurado

El bot carga `.env` y las cuentas desde su propia carpeta, incluso al ejecutarlo
desde otra ubicación. Usa ambos modos, 5 segundos entre acciones y búsquedas
cada 600 segundos. Estos valores se configuran mediante `NEGATIVE_MODE`,
`NEGATIVE_DELAY` y `NEGATIVE_INTERVAL`.

```bash
./run_negative.sh --check
./run_negative.sh
./run_negative.sh --publish --watch
```

`--check` comprueba el login de cada cuenta, la lista de artículos y la autoría
y comentarios del primer artículo disponible. No llama a OpenAI ni publica.
No valida la escritura de respuestas; esa estructura se verificó con OpenAPI.

En modo continuo, si la API rechaza una petición con HTTP 401 por un token
caducado, el bot vuelve a autenticarse y reintenta esa petición una sola vez.

La comprobación real de configuración autenticó las cuatro cuentas y leyó
640 artículos por cuenta. La autoría del artículo de muestra y la lectura
de sus comentarios pasaron la comprobación. Resultado en
`configuration-check.json`. No se crearon borradores ni publicaciones.
