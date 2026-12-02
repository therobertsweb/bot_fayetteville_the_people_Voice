# Monitor de bots

Python 3, sin dependencias adicionales. Usa tmux y ps del equipo. Inspecciona los sockets tmux del usuario en /tmp y TMUX_TMPDIR; añade rutas no estándar en `config.json` → `sockets`. No puede inspeccionar servidores remotos ni sockets de otros usuarios sin sus permisos.

Ejecutar continuamente:

```bash
python3 /home/parallels/Desktop/bot_monitor/monitor.py
```

En segundo plano con tmux:

```bash
tmux new-session -d -s bot-monitor 'python3 /home/parallels/Desktop/bot_monitor/monitor.py'
```

Abre `output/dashboard.html` en el navegador: se actualiza cada 30 segundos. `output/status.json` contiene el estado actual; `output/alerts.jsonl` registra cambios y alertas. Para ver alertas: `tail -f /home/parallels/Desktop/bot_monitor/output/alerts.jsonl`. Para detener únicamente el monitor: `tmux kill-session -t bot-monitor`. No se envían notificaciones externas. No hace falta consultar Codex ni consumir tokens para monitorear.

Una comprobación: `python3 monitor.py --once`. Pruebas: `python3 -m unittest -v test_monitor.py` desde esta carpeta.

Detecta procesos Python ausentes, sesiones desaparecidas durante la ejecución, errores HTTP 429, errores de títulos, conexión, consumo alto de CPU/memoria, categoría inesperada y publicadores que usan la misma carpeta. Marca falta de cambios en el terminal según los intervalos configurados; un bot silencioso puede estar trabajando o durmiendo. CPU es el promedio reportado por ps, no consumo instantáneo. El estado ACTIVO significa que existe un proceso, no garantiza publicaciones correctas.

Los errores visibles al arrancar se muestran como históricos y no se cuentan como errores nuevos. Los éxitos nuevos se cuentan por cambios del historial del terminal; si tmux borra o recicla completamente el historial puede haber conteos aproximados. Los datos en memoria se reinician al reiniciar el monitor. No se guardan textos completos, credenciales ni respuestas de los bots.

La vigilancia es pasiva: no llama a la API ni limita peticiones. Los controles explícitos sí inician o detienen los bots. HTTP 429 demuestra que se alcanzó un límite, pero no establece qué bot lo causó. Para medir solicitudes por minuto se necesita instrumentar los clientes HTTP o acceder a métricas del servidor.

## Iniciar, detener y reiniciar

Los controles se usan desde la terminal; el panel HTML muestra el estado y no tiene botones de control.

```bash
python3 /home/parallels/Desktop/bot_monitor/monitor.py --list-bots
python3 /home/parallels/Desktop/bot_monitor/monitor.py --start bot_publica_10min
python3 /home/parallels/Desktop/bot_monitor/monitor.py --stop bot_publica_10min
python3 /home/parallels/Desktop/bot_monitor/monitor.py --restart bot_publica_10min
```

Se registraron los comandos de los 12 bots observados. Conservan sus argumentos actuales, incluida su configuración de publicación. Iniciar un bot puede reanudar sus publicaciones reales. Se conserva también la configuración actual Lifestyle de la sesión politics; estos controles no la corrigen.

`--start` comprueba el comando y carpeta en los procesos del sistema y evita duplicar esa instancia. Abre una ventana `monitor-control` en la sesión original, o recrea la sesión si desapareció. `--stop` envía SIGINT (equivalente a Ctrl+C) únicamente a los procesos coincidentes y espera hasta 20 segundos. No mata toda la sesión ni fuerza SIGKILL. `--restart` solo inicia cuando el proceso anterior terminó. Si cambias manualmente los argumentos del bot, actualiza su registro antes de usar controles.

Para actualizar comandos tras cambios, mientras los bots estén ejecutándose:

```bash
python3 /home/parallels/Desktop/bot_monitor/monitor.py --register-running
```

Los comandos y variables necesarias se guardan en `private/bots.json`, con permisos 600 y carpeta 700. Puede contener claves si estaban en las variables del proceso: no compartir ni subir a un repositorio. El registro conserva entradas anteriores de bots detenidos. Los controles necesitan ejecutarse como el usuario dueño de tmux. El bloqueo impide inicios simultáneos realizados por este programa; no controla inicios manuales externos.

El reinicio es manual mediante estas opciones; no se activa un bucle de recuperación automática ante 429, credenciales inválidas o escrituras inciertas.
