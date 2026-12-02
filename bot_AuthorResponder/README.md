# AuthorResponder

Bot para cuentas autorizadas de Fayetteville The People Voice. Elige un artículo y un comentario al azar, responde con una cuenta de la lista y alterna artículo y cuenta en el siguiente ciclo. Publica el texto de la plantilla sin añadir etiquetas.

## Estado de la integración

Lectura pública, acceso y formulario autenticado comprobados en el sitio real. El formulario envía `content`, `parent_id` y CSRF a `/post/comment/add/<artículo>`. Se comprueba que `parent_id` coincida con el hilo seleccionado.

**Publicación real verificada:** se publicaron dos respuestas de prueba en dos artículos diferentes con dos cuentas diferentes. Ambas quedaron visibles dentro del hilo correspondiente y registradas como `confirmed` en el historial. La ejecución de prueba terminó tras esas dos respuestas.

Se corrigió el inicio de sesión masivo que bloqueaba la ejecución antes de publicar: ahora se autentica únicamente la cuenta seleccionada y se reutiliza su sesión durante la ejecución. El programa indica si está simulando o publicando y muestra el progreso de lectura, acceso y espera.

Para publicar desde esta carpeta con el entorno ya instalado:

```sh
../.venv/bin/python bot.py --config config.json --live
```

Sin `--live`, el programa solo simula una respuesta. La configuración normal publica como máximo cinco respuestas, con cinco minutos de espera entre ciclos, y termina.

## Configuración

Requiere Python 3.10+ en Linux/macOS.

```sh
cd ..
.venv/bin/python -m pip install -r requirements.txt
cd bot_AuthorResponder
cp -n config.example.json config.json
```

Edita `config.json` con al menos dos cuentas autorizadas: correo, nombre público exacto y nombre de la variable de entorno que contendrá su contraseña. No guardes contraseñas en el repositorio. Define las variables `BOT_PASSWORD_1`, `BOT_PASSWORD_2`, etc. en tu entorno o gestor de secretos antes de publicar. Los nombres públicos permiten excluir comentarios de todas las cuentas del bot.

También puedes usar `"accounts_file": "accounts.txt"` en lugar de `accounts`. El `config.json` local ya está preparado así. El formato es una cuenta por línea, `correo|contraseña`; se ignoran líneas vacías. La ruta es relativa al archivo de configuración. Las contraseñas se leen en memoria y no se imprimen ni se copian a la configuración o al historial. `accounts.txt` está excluido de Git.

Al usar una cuenta, se lee su nombre real del perfil para excluir sus comentarios de la selección. Se excluyen también las respuestas antiguas con etiqueta de bot y los nombres de otras cuentas ya conocidas durante la ejecución. Con `accounts.txt`, los nombres de cuentas aún no utilizadas no se conocen; en simulación se muestran identificadores como `Cuenta 1`, sin iniciar sesión.

- `article_urls`: artículos permitidos. Vacío descubre enlaces `/blog/` de la portada; no recorre todo el archivo.
- `reply_templates`: respuestas editables en inglés para este sitio. Se eligen aleatoriamente; **no se generan con IA ni se adaptan al contenido**.
- `interval_seconds`: espera entre ciclos, 300 segundos inicialmente.
- `login_interval_seconds`: separación entre comprobaciones en `--check-accounts`, 30 segundos inicialmente. Este modo comprueba todas las cuentas; no es necesario ejecutarlo antes de publicar. Un HTTP 429 detiene la ejecución; respeta el tiempo indicado por el servidor antes de reiniciar.
- `max_replies_per_run`: límite por ejecución, inicialmente 5.
- `max_articles`: máximo de artículos consultados por ciclo, inicialmente 10.
- `database`: historial SQLite, relativo al archivo de configuración; conserva el mismo archivo entre ejecuciones.

## Ejecución

Simular una selección sin iniciar sesión ni publicar:

```sh
python3 bot.py --config config.json
```

Publicar automáticamente, una vez configuradas las cuentas:

```sh
python3 bot.py --config config.json --live
```

Comprobar únicamente acceso y perfiles, sin publicar:

```sh
python3 bot.py --config config.json --check-accounts
```

`config.test.json` limita la prueba de integración a dos respuestas marcadas explícitamente como pruebas, con cuentas y artículos distintos. Comparte el historial con la configuración normal. Se ejecuta con `python3 bot.py --config config.test.json --live`; cada ejecución puede publicar otras dos respuestas. Para uso normal, utiliza `config.json`.

Detener con Ctrl+C. El proceso también termina al alcanzar el límite o si no encuentra un comentario elegible en un artículo diferente al anterior. La rotación impide repetir consecutivamente cuenta o artículo, incluso entre ejecuciones que comparten historial.

El historial bloquea un segundo intento sobre un comentario ya reservado. Un POST con resultado incierto queda en `pending` y detiene el proceso: comprueba en el sitio si se publicó o está en moderación antes de modificar ese registro. `confirmed` significa que el texto nuevo apareció dentro del mismo hilo al volver a cargar la página. Los comentarios se identifican por artículo, autor y texto; editar un comentario cambia esa identidad y los comentarios idénticos del mismo autor se consideran uno.

La exclusión mutua evita dos procesos con la misma base de datos. No uses copias independientes del historial para las mismas cuentas. El bot se detiene ante errores de acceso, límites HTTP o cambios del formulario; no reintenta publicaciones automáticamente.

## Verificación

```sh
python3 -m unittest discover -s tests -v
```

Las pruebas locales verifican rotación, exclusión de cuentas, restricción de dominio, formulario ausente, CSRF y prevención de reenvíos cuando la confirmación falla. No publican en la plataforma.

## Recuperación y modo continuo

`python3 bot.py --config config.json --live --watch` repite ciclos cada 15 minutos. Un HTTP 429 espera al menos 30 minutos y respeta un Retry-After mayor. Las escrituras inciertas conservan su historial y no se repiten. La configuración local separa los accesos de comprobación 180 segundos.
