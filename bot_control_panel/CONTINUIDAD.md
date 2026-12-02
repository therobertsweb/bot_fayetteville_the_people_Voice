# Continuidad de los recolectores y del publicador

## Estado preparado en este equipo

- `bot-forbes-collector.service`: genera con OpenAI y envía a Draft notas originales basadas en Forbes; reinicia tras fallos y arranca al iniciar el usuario del sistema.
- `bot-propublica-collector.service`: genera con OpenAI y envía a Draft notas originales basadas en ProPublica; reinicia tras fallos y arranca al iniciar el usuario del sistema.
- `bot-publica-10min.service`: publica borradores remotos de cuentas `admin` o `advertiser` cada diez minutos; ya estaba habilitado con `Restart=always`.
- `loginctl show-user parallels -p Linger` debe mostrar `Linger=yes` para iniciar los servicios tras reiniciar el equipo sin iniciar sesión.

Comprobarlos:

```sh
systemctl --user status bot-forbes-collector.service bot-propublica-collector.service bot-publica-10min.service
journalctl --user -u bot-forbes-collector.service -u bot-propublica-collector.service -u bot-publica-10min.service --since today
```

Los dos recolectores leen sus opciones del registro privado del panel mediante
`run_collector_service.py`. Si cambias opciones, reinicia el servicio desde el
panel o con `systemctl --user restart NOMBRE.service`. Ambos servicios usan
`--send-drafts` con la cuenta y la configuración OpenAI existentes de Business. Los archivos `creator_state.json` evitan repetir artículos y sus
archivos `.lock` impiden dos instancias simultáneas.

## Relación entre los bots

Los dos recolectores leen RSS, redactan con OpenAI y envían las notas originales
al Draft del sitio, guardando una copia local. La respuesta de creación debe
confirmar `published=false`, la cuenta propietaria y el enlace a la fuente.
La cuenta de Business se comprueba como `advertiser`, por lo que esos borradores
entran en la cola existente de diez minutos. Se usa la imagen destacada de cada fuente. Los permisos de reutilización fueron
confirmados por el propietario del sitio. El filtro bloquea URLs que no sean
HTTPS públicas, limita las descargas a 5 MiB y formatos admitidos, rechaza
animaciones y archivos con más de 20 millones de píxeles, y reconstruye el JPEG
sin metadatos antes de subirlo. Si ninguna imagen supera el filtro, esa nota no
se envía a Draft.

Cada servicio revisa cada 60 minutos y crea/envía hasta cinco notas por día UTC,
una por revisión. El publicador de diez minutos trabaja cuando encuentra
borradores elegibles; esta frecuencia no implica que haya material nuevo en
cada revisión. Los borradores pendientes se conservan y los envíos inciertos
se reconcilian mediante un slug estable, evitando regenerar el texto.

## Recuperación y sucesión

En otro equipo Linux, restaura estas carpetas conservando rutas o ajustando
las unidades: `bot_forbes`, `bot_propublica`, `bot_publica_10min`,
`bot_control_panel` y `publisher_business`. Conserva también los archivos de
estado y credenciales privados, especialmente `bot_publica_10min/.private/`
(`state.sqlite3` y cookies), los `creator_state.json`, los borradores, el
registro `bot_control_panel/monitoring/private/bots.json` y las configuraciones
`.env`. No guardes estos secretos en un repositorio público.

En el destino instala Python y las dependencias, habilita los servicios de
usuario con `systemctl --user link` y `enable --now`, y habilita `linger`.
Comprueba primero las fuentes, el acceso al modelo, el acceso al sitio y la
cola del publicador. No arranques dos copias del publicador sobre los mismos
borradores. Si la sesión del sitio caduca, una persona autorizada debe
renovarla; si un envío queda `uncertain`, debe reconciliarlo antes de volver a
publicar.

Para continuidad real fuera de este equipo hacen falta un servidor que siga
encendido y pagado, copias de seguridad cifradas fuera del equipo, vigilancia
externa y una persona con acceso legítimo a la cuenta del servidor, al dominio,
al sitio y a las claves. La configuración local no puede garantizar esos
recursos ni renovar por sí sola credenciales o pagos.
