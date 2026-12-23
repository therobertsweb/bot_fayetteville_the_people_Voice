# Bots de Fayetteville The People Voice

Esta guía explica cómo preparar el proyecto, abrir el panel y controlar los bots.
El panel muestra 22 bots, incluidos `bot_people` y `gazette` como servicios
programados de macOS. La carpeta `bot_theroberts` es independiente.

## 1. Preparación

Abre una terminal en la raíz de `bot_kali`. Los comandos siguientes parten de
esa carpeta:

```sh
cd /Users/newuser/Desktop/bot_kali
mkdir -p "$HOME/Library/Application Support/FayettevillePeopleVoice"
python3 -m venv "$HOME/Library/Application Support/FayettevillePeopleVoice/SharedVenv"
ln -s "$HOME/Library/Application Support/FayettevillePeopleVoice/SharedVenv" .venv
.venv/bin/python -m pip install -r requirements.txt
```

Este proyecto ya tiene `.venv` enlazado al entorno compartido en Application
Support. Repite la instalación de `requirements.txt`
cuando cambien las dependencias. Necesitas Python 3.11 o posterior y `tmux` para
los bots del panel. `cloudflared` solo se necesita para un enlace público.

Edita **solo** el `.env` de esta raíz para las claves de API y el proveedor de
texto. Los archivos `.env` de los bots enlazan a él. El proveedor principal
actual es NVIDIA. No pegues claves en comandos, registros o mensajes. Si
cambias `.env`, reinicia los bots para que lean los valores nuevos.

Los bots usan exclusivamente la API compatible con NVIDIA para generar artículos
y comentarios. Configura `NVIDIA_API_KEY`, el modelo disponible y selecciona
`TEXT_GENERATION_PROVIDER=nvidia`.

```sh
TEXT_GENERATION_PROVIDER=nvidia
NVIDIA_API_KEY=...
NVIDIA_MODEL=qwen/qwen4-35b-a3b
NVIDIA_MAX_TOKENS=4096
```

Prueba opcional de DeepSeek, sin publicar artículos ni comentarios:

```sh
.venv/bin/python bot_control_panel/check_deepseek.py --search
```

La prueba de Chat y Search consume una pequeña cantidad de API.

## 2. Abrir el panel local

Desde la raíz del proyecto:

```sh
cd bot_control_panel
../.venv/bin/python app.py --tcp --host 127.0.0.1 --port 8765
```

Abre `http://127.0.0.1:8765` en el navegador. El usuario es `admin`. Para ver
la contraseña inicial, desde **otra terminal** ejecuta:

```sh
cd /Users/newuser/Desktop/bot_kali
cat bot_control_panel/private/acceso.txt
```

Si cambiaste la contraseña desde **Ajustes**, usa la nueva. Abrir el panel no
activa ningún bot. Deja abierta la terminal del panel mientras lo utilizas.

Para dejar el panel funcionando al cerrar la terminal, desde la raíz:

```sh
tmux new-session -d -s ftpv-panel -c "$PWD/bot_control_panel" '../.venv/bin/python app.py --tcp --host 127.0.0.1 --port 8765'
tmux attach-session -t ftpv-panel
```

Dentro de `tmux`, pulsa **Ctrl+B** y luego **D** para salir sin apagarlo. Para
volver, usa `tmux attach-session -t ftpv-panel`. Para cerrar ese panel, usa
`tmux kill-session -t ftpv-panel`. No arranques una segunda instancia en el
mismo puerto. Detener el panel no detiene los bots que ya estén trabajando.

## 3. Controlar los bots desde el panel

1. Selecciona el bot de la lista. Revisa su **Estado** y las advertencias.
2. Abre **Modo y opciones**. Elige **Observar / previsualizar** o **Trabajar en
   el sitio** y guarda. Para cambiar opciones, primero detén el bot.
3. Pulsa **Activar**. Para pararlo, pulsa **Desactivar**; para aplicar cambios en
   `.env`, código u opciones, pulsa **Reiniciar**.
4. Consulta **Actividad** para errores y **Actualizar** para renovar
   el estado. **Cuentas** permite gestionar el acceso de los bots compatibles.

El modo de trabajo puede publicar, responder comentarios o enviar borradores,
según el bot. El modo de observación puede consultar fuentes, generar texto y
guardar archivos locales; también puede consumir API. Si aparece **Sin
configurar** o una advertencia de acceso, resuélvela antes de activar el bot.
El panel muestra solo los bots principales que cumplen sus comprobaciones;
las copias y versiones antiguas no aparecen. Para iniciar todos los bots desde
la terminal usa `bots.py start-all`; también puedes activarlos individualmente
desde sus fichas.

### Bots gestionados por el panel

| Grupo | Bot mostrado | Identificador interno |
| --- | --- | --- |
| Elecciones | Election News | `elecciones_noticias` |
| Elecciones | Official Election Updates | `elecciones_oficial` |
| Elecciones | Election Briefing | `elecciones_boletin` |
| Respuestas | Diferenciador | `bot_diferenciador` |
| Respuestas | AuthorResponder | `responder-comentario` |
| Respuestas | Bienvenida FTPV | `welcome_bot` |
| Comentarios | Comentarios V004 | `comment_v004` |
| Comentarios | Comentarios negativos | `bot_negativos` |
| Publicadores | Publicación por hora | `codex-publica-bot` |
| Publicadores | Publicación cada 10 minutos | `bot_publica_10min` |
| Publicadores | Noticias locales | `publicher_localnews` |
| Publicadores | Experiencias y eventos | `publisher_Experience` |
| Publicadores | Biblioteca y comunidad | `publisher_Library` |
| Publicadores | Business | `publisher_business` |
| Publicadores | Entertainment | `publisher_entretainment` |
| Publicadores | Health | `publisher_health` |
| Publicadores | Lifestyle | `publisher_politics` |
| Publicadores | Conspiración | `publisher_conspiration` |
| Publicadores | Forbes | `publisher_forbes` |
| Publicadores | ProPublica | `publisher_propublica` |
| Servicios | Personas desaparecidas | `bot_people` |
| Servicios | Gazette | `gazette` |

Los dos publicadores programados pueden estar activos a la vez. Revisa su
actividad para evitar publicaciones duplicadas.

### Un solo comando para iniciar todos

Desde la raíz del proyecto:

```sh
.venv/bin/python bots.py start-all
.venv/bin/python bots.py status
.venv/bin/python bots.py stop publisher_health
.venv/bin/python bots.py start publisher_health
```

`start-all` inicia los 20 bots del catálogo y registra los dos servicios de macOS.
Los bots ya activos se conservan sin reiniciarse. `stop NOMBRE` detiene solo el
bot indicado. Usa los identificadores de la tabla; `status` los muestra todos.

### Panel de control en terminal

```sh
.venv/bin/python botctl.py
```

Muestra una lista numerada con los bots ACTIVOS y DETENIDOS y acepta comandos
(escribe `h` para la ayuda):

| Comando | Acción |
| --- | --- |
| `Enter` | Actualizar el estado |
| `s 3 5` o `s publisher_health` | Iniciar uno o varios bots |
| `x 3 5` | Detener uno o varios bots |
| `r 3` | Reiniciar |
| `a` / `z` | Iniciar todos / detener todos (`z` pide confirmación) |
| `q` | Salir (los bots siguen corriendo) |

Los mismos controles existen sin menú: `bots.py status|start|stop|restart NOMBRE`,
`bots.py start-all` y `bots.py stop-all`.

### Despliegue en un servidor Ubuntu

```sh
sudo apt update && sudo apt install -y git tmux curl python3 python3-venv python3-pip
git clone <URL-DEL-REPOSITORIO> bot_kali && cd bot_kali
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt      # si hay requirements en cada bot, instálalos también
cp .env.example .env && nano .env              # NVIDIA_API_KEY, NVIDIA_MODEL, TEXT_GENERATION_PROVIDER=nvidia
chmod 600 .env
.venv/bin/python bots.py start-all
.venv/bin/python botctl.py
```

- Copia a mano los archivos privados que no están en Git (`publisher_account.txt`,
  `users.txt`, configuraciones de cuentas); nunca los subas al repositorio.
- Los bots corren en sesiones `tmux` privadas: sobreviven al cerrar SSH. Si el
  servidor se reinicia, vuelve a ejecutar `bots.py start-all`. Para arrancar solos,
  añade con `crontab -e`:
  `@reboot sleep 30 && cd /RUTA/bot_kali && .venv/bin/python bots.py start-all`
- Comprueba la salida a NVIDIA: `curl -s -o /dev/null -w "%{http_code}\n" https://integrate.api.nvidia.com/v1/models` (debe responder 200 o 401 con clave inválida, nunca error de conexión).
- `bot_people` y `gazette` usan LaunchAgents de macOS (sección 4) y no se registran
  en Ubuntu; si los necesitas, ejecútalos con cron llamando a su `bot.py`
  según sus guías.
- Actualizar: `git pull`, y reinicia los bots cambiados con `botctl.py` (`r N`).
  Si editas un script, su hash en `bot_publica_10min/AUDITORIA/politica.json`
  debe actualizarse tras la revisión, o el guard de derechos bloqueará la publicación.

### Iniciar bots desde sus carpetas

Todos los comandos parten de `/Users/newuser/Desktop/bot_kali`. El `.env` raíz
debe contener las claves y `TEXT_GENERATION_PROVIDER=nvidia` con un
`NVIDIA_MODEL` disponible. Para probar primero sin publicar, usa los modos por
defecto:

```sh
# Comentarios: previsualizar sin publicar
cd comment_botramdon
../.venv/bin/python bot.py \
  --base-url https://fayettevillethepeoplevoice.com \
  --accounts accounts.txt

# Publicador de salud: generar un borrador
cd ../publisher_heallth
../.venv/bin/python article_creator.py \
  --engine bing --country US --region all \
  --category health --trend-category health --period day \
  --limit 1 --daily-limit 1
```

Para publicar, añade `--publish` y el archivo privado de la cuenta Publisher:

```sh
cd /Users/newuser/Desktop/bot_kali/publisher_heallth
../.venv/bin/python article_creator.py \
  --base-url https://fayettevillethepeoplevoice.com \
  --publisher-account publisher_account.txt \
  --publish --engine bing --country US --region all \
  --category health --trend-category health --period day \
  --limit 1 --daily-limit 1
```

Para publicar comentarios, añade `--publish` al comando del bot de comentarios.
Usa `--limit 1` cuando esté disponible o un archivo `--urls` con una selección
reducida para evitar publicaciones accidentales. Revisa siempre la salida y
`bots.py status` después de iniciar o detener procesos.

Para listar los identificadores guardados sin iniciar nada:

```sh
cd /Users/newuser/Desktop/bot_kali
.venv/bin/python bot_control_panel/monitoring/monitor.py --list-bots
```

## 4. Servicios programados en macOS

Estos dos bots aparecen en el grupo **Servicios** del panel. **Activar** registra
el servicio, **Desactivar** lo quita del inicio automático y **Actividad** muestra
el resultado del último ciclo. También puedes usar sus comandos: `install` registra el servicio e inicia
su primer ciclo; `status` solo consulta su estado y `stop` lo detiene y elimina
del inicio automático. Usa siempre el Python común:

### Personas desaparecidas (`bot_people`)

```sh
cd /Users/newuser/Desktop/bot_kali/bot_people
../.venv/bin/python service.py status
../.venv/bin/python service.py install
../.venv/bin/python service.py stop
```

Busca casos oficiales y envía artículos a Drafts; otro bot puede publicarlos.
La instalación copia el código y el `.env` a una carpeta privada de Application
Support. Tras cambiar código o `.env`, vuelve a ejecutar `install`. Consulta
[su guía](bot_people/README.md) para ejecución local y registros.

### Gazette (`gazette`)

```sh
cd /Users/newuser/Desktop/bot_kali/gazette
../.venv/bin/python service.py status
../.venv/bin/python service.py install
../.venv/bin/python service.py stop
```

Prepara borradores a partir de titulares y enlaces; no publica directamente.
Su servicio también conserva datos en Application Support. Consulta
[su guía](gazette/README.md) para los comandos manuales y registros.

## 5. Acceso remoto opcional

Para abrir el panel mediante un enlace temporal de Cloudflare, inicia el panel
**sin** `--tcp` en la primera terminal y el túnel en la segunda:

```sh
cd /Users/newuser/Desktop/bot_kali/bot_control_panel
../.venv/bin/python app.py
```

```sh
cd /Users/newuser/Desktop/bot_kali/bot_control_panel
../.venv/bin/python cloudflare.py
```

El túnel muestra la dirección pública y la guarda en
`bot_control_panel/private/enlace.txt`. Cierra ambos procesos con **Ctrl+C**.
No compartas el enlace ni la contraseña del panel. Consulta el
[manual del panel](bot_control_panel/README.md) para ajustes y solución de errores.
# bot_fayetteville_the_people_Voice
# bot_fayetteville_the_people_Voice
# FTPV_NVIDIA_BOTS
# FTPV_NVIDIA_BOTS
