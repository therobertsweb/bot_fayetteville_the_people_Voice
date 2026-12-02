# Bot de publicación cada 10 minutos

Basado en `bot_publica`. Solo procesa borradores de cuentas con rol `admin` o `advertiser`, comprobado en el valor seleccionado de su formulario de rol; las etiquetas antiguas Publisher/Commenter no representan ese rol. En cuentas sin selector, como admin, usa la insignia de rol. Excluye cualquier otro rol, incluidos `publisher`, `commenter` y roles ausentes o desconocidos. Comprueba de nuevo el rol antes de enviar cada publicación. Detecta automáticamente las categorías de artículos de esas cuentas y publica un artículo por categoría al iniciar; repite cada 10 minutos desde el final del lote. Elige primero los IDs más antiguos. Las categorías nuevas se detectan en la siguiente revisión; las vacías no publican nada.

Requiere Python 3, Beautiful Soup (`beautifulsoup4`, también utilizado por el panel), curl y Linux. Desde esta carpeta:

```sh
python3 bot.py --check  # Consultar sin publicar
python3 bot.py --reconcile  # Comprobar un intento pendiente sin publicar
python3 bot.py --once   # Publicar un artículo de cada categoría
python3 bot.py --run    # Publicar ahora y continuar cada 10 minutos
```

Para guardar la cuenta administradora, ejecuta `python3 inspect_panel.py --save-account`. Después de comprobar el rol administrador, guarda `account.txt` con formato `correo|contraseña` y permisos `0600`; el archivo está excluido de Git. También puedes actualizarla desde **Cuentas** en el control panel. No compartas este archivo. El publicador relee la cuenta para renovar automáticamente el acceso API y la sesión web. Si falla el acceso durante una revisión, sigue activo y vuelve a intentarlo en diez minutos. El equipo debe permanecer encendido y conectado. Con `--run` en una terminal, detener con Ctrl+C.

Para mantenerlo activo con systemd del usuario, desde esta carpeta:

```sh
systemctl --user link "$PWD/bot-publica-10min.service"
systemctl --user enable --now bot-publica-10min.service
systemctl --user status bot-publica-10min.service
journalctl --user -u bot-publica-10min.service -f
```

El servicio se inicia con la sesión del usuario. Para que arranque incluso sin iniciar sesión, un administrador debe habilitar `loginctl enable-linger` para este usuario.

Guarda su estado y bloqueo en `.private/`. El límite de un intento por categoría en 600 segundos persiste entre reinicios. No redistribuye cupos de categorías vacías. Verifica que el artículo siga en borrador, envía una sola vez y confirma el resultado. Si una publicación no se puede confirmar, se detiene y requiere revisar el artículo y reconciliar el registro `uncertain` en SQLite. No borres la base de datos de estado.

Si una publicación queda sin confirmar, ejecuta `python3 bot.py --reconcile` para consultar el estado real de los intentos pendientes. Si el artículo está publicado, se marca como confirmado; si sigue en borrador, se libera para un próximo intento. Este comando no envía publicaciones. La caducidad normal del acceso se renueva utilizando `account.txt`; una cuenta inválida debe corregirse en **Cuentas** o con `python3 inspect_panel.py --save-account`.

Evita ejecutar otros publicadores sobre los mismos borradores al mismo tiempo: el botón del sitio alterna publicar y despublicar y no ofrece una operación atómica para evitar carreras entre procesos independientes.

Si un borrador ya no coincide con su revisión (por ejemplo, cambió su imagen), se omite y se registra su ID y el motivo sin detener los demás artículos. Se comprueba de nuevo en la siguiente revisión; restaurar los datos revisados permite que vuelva a la cola. Los fallos de acceso y las publicaciones sin confirmar mantienen su tratamiento de reintento y reconciliación.

Pruebas sin conexión: `python3 -m unittest -v`.

Los formularios de acceso y publicación envían `Referer` y `Origin` del sitio:
su protección CSRF los exige además de la sesión y del token del formulario.

La propuesta de nuevos bots y sus fuentes está en [NUEVOS_BOTS.md](NUEVOS_BOTS.md).
`users.txt` queda reservado para cuentas nuevas, con formato `correo|contraseña`;
el publicador actual no utiliza ese archivo. No copiar allí cuentas de otros bots.
