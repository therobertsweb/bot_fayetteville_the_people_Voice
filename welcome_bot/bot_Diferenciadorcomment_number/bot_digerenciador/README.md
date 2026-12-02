# Diferenciador de comentarios

Revisa los artículos y añade respuestas cuando sus totales de comentarios coinciden. Por ejemplo, para 3, 3 y 4, propone 3, 5 y 4: dos respuestas en el segundo artículo. Puede necesitar más de dos para resolver todos los empates.

Elige aleatoriamente entre tus cuentas autorizadas, sin repetir la última cuenta utilizada. Las respuestas se publican sin añadir etiquetas. Usa plantillas configurables; no genera texto con IA.

## Preparación

Requiere Python 3.10+ en Linux/macOS.

```sh
cd /Users/newuser/Desktop/bot_kali
.venv/bin/python -m pip install -r requirements.txt
cd welcome_bot/bot_Diferenciadorcomment_number/bot_digerenciador
cp config.example.json config.json
```

Configura `accounts` con al menos dos cuentas autorizadas y define sus contraseñas mediante las variables de entorno indicadas en `password_env`. Alternativamente, configura `accounts_file` con un archivo `correo|contraseña`, una cuenta por línea; su ruta es relativa a la configuración. No compartas ese archivo.

Configura `article_urls` con todos los artículos que quieras comparar. Si está vacío, descubre enlaces de la portada. `max_articles` limita la revisión (10 inicialmente); la garantía se limita a los artículos seleccionados en esa ejecución. La selección permanece fija durante la ejecución.

## Uso

Simulación: muestra los totales actuales, objetivos y respuestas necesarias sin acceder a las cuentas ni publicar:

```sh
python3 bot.py --config config.json
```

Publicación:

```sh
python3 bot.py --config config.json --live
```

Verificar cuentas sin publicar:

```sh
python3 bot.py --config config.json --check-accounts
```

`max_replies_per_run` limita las publicaciones; `interval_seconds` separa las respuestas y `login_interval_seconds` los accesos. Conserva la base SQLite entre ejecuciones. Detén con Ctrl+C.

## Conteo y límites

Cuenta los elementos HTML de `comment_selector`, por defecto `.comments-container .comment-box`, incluyendo respuestas y cuentas del bot. Verifica que el selector represente cada comentario y respuesta del sitio una sola vez. Si el sitio pagina o carga comentarios mediante JavaScript, este conteo no representa necesariamente el total: hace falta adaptar la integración antes de publicar. Un contenedor ausente detiene el bot.

Revisa todos los totales después de cada publicación y comprueba el conteo del artículo justo antes del envío. Detiene la ejecución si no puede confirmar la respuesta y un aumento de exactamente uno. La actividad simultánea de otros usuarios puede cambiar los conteos; no garantiza mantenerlos únicos permanentemente.

No responde a comentarios de las cuentas del bot. Además, antes de enviar compara el autor del comentario recién leído con el nombre público de la cuenta autenticada, ignorando mayúsculas y espacios redundantes: bloquea las autorrespuestas incluso si falla la exclusión previa. Si falta el nombre público, también detiene el envío. Los artículos sin comentarios elegibles, incluidos los que tienen cero comentarios, requieren intervención; no crea comentarios raíz. Puede responder varias veces al mismo hilo para resolver un empate. Si alcanza el límite, puede dejar empates pendientes.

Un envío incierto queda `pending` y bloquea nuevas ejecuciones de publicación hasta revisar el sitio y el historial. No reintenta automáticamente ni evita límites HTTP 429. La integración real de este nuevo comportamiento no ha sido probada; las pruebas son locales y no publican.

## Pruebas

```sh
python3 -m unittest discover -s tests -v
```

## Recuperación y modo continuo

`python3 bot.py --config config.json --live --watch` repite ciclos cada 15 minutos. Un HTTP 429 espera al menos 30 minutos y respeta un Retry-After mayor. Las escrituras inciertas conservan su historial y no se repiten. La configuración local separa los accesos de comprobación 180 segundos.
