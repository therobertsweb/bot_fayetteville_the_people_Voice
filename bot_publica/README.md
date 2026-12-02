# Bot de publicación

Publica los borradores de las categorías de `config.json` de todos los usuarios mediante la cuenta administradora. Actualmente está configurada solamente **community** (minúscula). Recorre el listado de usuarios y todas las páginas de artículos de cada usuario.

Con una categoría configurada publica 6 artículos por 3.600 segundos. Con dos categorías publica 3 de cada una (6 en total); si una se agota, la restante conserva su cupo de 3. El máximo global de 6 también se conserva al cambiar la configuración o reiniciar. Procesa IDs ascendentes. No modifica categoría, autor, contenido ni destacados. En `--run`, sigue revisando cada hora cuando se agotan los borradores; `--once` termina. Para usar dos categorías, cambia `config.json` a `{"categories": ["community", "Events"]}` y reinicia el proceso. Los nombres distinguen mayúsculas y minúsculas.

## Usar

Requiere Python 3, curl y Linux. Desde esta carpeta:

```sh
python3 bot.py --check  # Consultar inventario sin publicar
python3 bot.py --once  # Publicar un lote dentro de los límites
python3 bot.py --run   # Publicar ahora y continuar cada hora
```

El equipo debe permanecer encendido y conectado. `--run` funciona mientras el proceso esté activo; no se instala al iniciar el sistema. Detener con Ctrl+C en terminal o SIGTERM al PID del proceso en segundo plano. El registro queda en `.private/bot.log` cuando se redirige allí la salida.

## Sesión

Para crear o renovar el acceso:

```sh
python3 inspect_panel.py
```

Introduce la contraseña solamente en la terminal. No se guarda. La sesión autenticada y los datos privados quedan en `.private/`, fuera de Git. El bot se detiene si caduca la sesión o se deniega el acceso. Tras renovarla, vuelve a iniciar el bot.

## Estado y errores

SQLite conserva intentos e IDs publicados entre reinicios. Un bloqueo impide ejecutar dos bots simultáneamente. El botón del sitio alterna publicar/despublicar: se verifica el estado y categoría antes del envío, se envía una sola vez y se confirma después. Una respuesta incierta detiene el bot y deja el artículo marcado `uncertain`; no se reintenta automáticamente.

Si hay un resultado incierto, revisar el artículo en el panel y reconciliar su registro antes de reiniciar. No borrar `.private/state.sqlite3`: protege contra duplicados y conserva el cupo horario. Evita publicar manualmente el mismo artículo mientras el bot lo procesa; el sitio no ofrece una operación condicional que elimine esa carrera.

Pruebas sin contactar al sitio:

```sh
python3 -m unittest -v
```
