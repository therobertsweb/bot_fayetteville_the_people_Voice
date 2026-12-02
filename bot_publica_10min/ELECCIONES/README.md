# ELECCIONES — Arkansas

Las portadas nuevas utilizan la imagen principal de la noticia original, obtenida
por `news_images.py` del panel. Se conserva la procedencia y se sube una copia
validada que mantiene la imagen original. No se generan portadas ni se buscan
fotografías de otro tema. Si no se puede obtener la foto principal, el artículo
queda pendiente. Las fotografías de Commons anteriores solo se conservan para
verificar registros históricos durante la migración.

`bot_control_panel/repair_source_covers.py` restaura fotos de origen de artículos
existentes, guarda copias previas y verifica que su autor y estado de publicación
se mantengan. La preparación y los resultados quedan en
`bot_control_panel/private/source-photo-repair/`.

Tres bots de recopilación local, ejecutables juntos o por separado:

| Bot | Función |
| --- | --- |
| `noticias.py` | Descubre noticias electorales en RSS/Atom de KUAF y Little Rock Public Radio; guarda título, enlace, fecha y extracto del feed. |
| `oficial.py` | Detecta cambios en las páginas electorales y de resultados de la Secretaría de Estado y la guía de University of Arkansas Extension. |
| `boletin.py` | Genera `salida/boletin.md` y `salida/boletin.json`, con noticias, cambios oficiales y salud de las fuentes. |

El ejecutor común es `bot.py`. Sin `--publish`, recopila fuentes públicas y escribe
archivos locales sin necesitar cuenta. Con `--publish`, prepara artículos originales
en inglés y los deja en Draft; el publicador de diez minutos se encarga de publicarlos.

## Uso

Desde el directorio `bot_publica_10min`:

```sh
python3 ELECCIONES/bot.py --once
python3 ELECCIONES/bot.py --watch
python3 ELECCIONES/bot.py --bot noticias --once
python3 ELECCIONES/bot.py --bot oficial --once
python3 ELECCIONES/bot.py --bot boletin --once
python3 -m unittest ELECCIONES.test_elecciones -v
```

`--watch` consulta cada 60 minutos. `fuentes.json` configura fuentes, intervalo y
antigüedad máxima (30 días). Se recarga en cada ciclo. Las dependencias están en
`requirements.txt` y ya estaban disponibles en este equipo.

Un bloqueo impide dos escritores sobre la misma base. Para ejecutar un comando
manual con el servicio activo, detener primero el servicio, o usar `--data-dir`
y `--output` separados para una prueba aislada. No borrar la base para reiniciar.

## Servicio

```sh
systemctl --user link "$PWD/ELECCIONES/elecciones.service"
systemctl --user enable --now elecciones.service
systemctl --user status elecciones.service
journalctl --user -u elecciones.service -n 30 --no-pager
systemctl --user stop elecciones.service
```

Arranca con la sesión del usuario. El equipo necesita permanecer encendido y conectado.
El servicio continúa ante el fallo de una fuente y lo muestra en el boletín.
`--once` devuelve código 1 si alguna fuente activa falla; 0 cuando todas responden.

## Supervisión diaria

La auditoría diaria comprueba que el servicio esté activo y que cada fuente habilitada
haya tenido éxito en las últimas 26 horas. Si detecta problemas, reinicia el servicio;
un cambio persistente en una fuente externa se registra, pero requiere revisión manual.
Para activarla:

```sh
systemctl --user link "$PWD/ELECCIONES/elecciones-healthcheck.service" "$PWD/ELECCIONES/elecciones-healthcheck.timer"
systemctl --user enable --now elecciones-healthcheck.timer
systemctl --user list-timers elecciones-healthcheck.timer
journalctl --user -u elecciones-healthcheck.service -n 30 --no-pager
```

Se ejecuta diariamente alrededor del mediodía. El equipo debe permanecer encendido
y el gestor systemd del usuario activo; `Persistent=true` ejecuta una auditoría
pendiente al volver a iniciarse ese gestor.

## Cuentas nuevas

`users.txt` de esta carpeta apunta al archivo `../users.txt`, reservado para
cuentas nuevas. Formato: una línea `correo|contraseña` por cuenta. No copiar
cuentas de bots anteriores. Este archivo se utiliza al crear borradores con
`--publish`; la recopilación local sin ese argumento no requiere cuenta.

## Alcance y criterios editoriales

- Los registros de fuentes conservan su autoría y texto de referencia. Los artículos enviados a Draft tienen texto editorial original en inglés y pasan una comprobación de idioma antes de enviarse.
- Deduplicación por URL sin parámetros de seguimiento, persistente en SQLite; las correcciones del mismo enlace actualizan la entrada y dejan un evento.
- En canales generales se filtran términos electorales; el canal específico de elecciones conserva todas las entradas recientes. Es una selección automática orientativa: puede omitir noticias indirectas y se debe revisar. Una noticia de contexto nacional no se etiqueta automáticamente como local.
- Fecha de publicación y fecha de detección se guardan por separado. Las fechas ausentes se indican como no verificables; no se sustituye la fecha original por la fecha de consulta.
- La primera lectura oficial establece una referencia inicial, no una noticia nueva. Cambios posteriores generan avisos para revisión.
- El monitor oficial compara texto y enlaces de las páginas. No descarga cada documento enlazado ni consulta las aplicaciones interactivas de resultados. No es un servicio de recuento en directo.
- No se deducen ganadores ni se presentan cifras como certificadas. Consultar el documento oficial correspondiente.
- `salida/boletin.json` permite integraciones posteriores. El estado y el historial quedan en `.private/elecciones.sqlite3`.
- Cada RSS expone solo sus entradas recientes (10 en los dos canales verificados); no se garantiza un archivo completo ni cobertura exhaustiva.
- Arkansas Advocate queda desactivado porque respondió HTTP 403 desde este equipo. Se conserva como fuente candidata; no se intenta eludir su protección.

Las fuentes y sus contenidos mantienen sus condiciones de uso. Estos archivos son
una mesa de recopilación local; la publicación de textos completos o traducciones
requiere revisar los permisos y la política editorial de cada fuente.
