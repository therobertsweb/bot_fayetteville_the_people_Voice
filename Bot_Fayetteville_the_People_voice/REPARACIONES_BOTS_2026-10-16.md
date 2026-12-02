# Reparaciones de bots — 16 de octubre de 2026

## Resultado

Comentarios V004 fue activado en modo `--publish --watch`, conservando su historial y las reservas contra duplicados. La comprobación posterior confirmó su servicio activo, PID 2304138 y cero reinicios. El panel tiene ahora 17 bots activos; AuthorResponder, Diferenciador y Publicación por hora siguen detenidos como estaban. TheRoberts conserva su supervisor activo.

## Correcciones aplicadas

- **Generación:** se confirmó mediante una petición mínima que OpenAI responde HTTP 429 con `code=credit_balance_exhausted` y `type=insufficient_quota`. El acceso probado al sitio devolvió HTTP 200. Los errores de los publicadores que antes decían «acceso al sitio» podían corresponder a OpenAI; se corrigió ese diagnóstico.
- **Control compartido:** nuevo módulo `bot_control_panel/generation_control.py`. Coordina peticiones entre procesos por huella de clave, sin guardar claves; respeta `Retry-After`, aplica espera creciente a límites temporales y pausa una hora ante cuota agotada. Después se permite una comprobación de recuperación. No repite automáticamente ninguna petición de escritura.
- **Comentarios negativos y V004:** un rechazo de generación aborta el trabajo restante del ciclo. Los ciclos siguientes respetan la pausa compartida; V004 no reserva ni envía un comentario cuya generación falló.
- **Bienvenida:** los fallos de lectura esperan a la siguiente revisión dentro del mismo proceso. Si hay una respuesta pendiente de confirmar, el bot sigue deteniéndose para impedir duplicados. Tras el cambio completó una revisión sin errores, con cero respuestas nuevas.
- **Biblioteca:** se reparó el error literal `<pEach` por `<p>Each` del borrador de yoga. El texto reparado pasó los filtros existentes. Los nuevos borradores se validan antes de guardarse en la caché. El servicio confirmó el envío 1571 al sitio; ese mensaje del recolector no acredita por sí solo la publicación pública.
- **Elecciones Noticias:** la discrepancia era un espacio al final del título que el servidor eliminó. Se normaliza ese espacio y se conservan las comprobaciones de propietario, contenido, fotografía, URL y estado. El servicio recuperó el borrador remoto **1298** y lo registró en la cola del publicador de diez minutos; no creó otro artículo.
- **TheRoberts:** se instaló el control de generación y una pausa persistente para HTTP 429 de Buffer. Las consultas de canales e historial confirmaron HTTP 429; durante la pausa las solicitudes posteriores no llegan a Buffer. Se mantienen los controles de foto original, historial remoto y resultados inciertos.
- **Mantenimiento:** se actualizaron únicamente los hashes de programas modificados, manteniendo los modos de revisión y los bloqueos existentes. Hay copias anteriores y registro de cambios en `bot_control_panel/private/repair-20261016/`.

## Validación

125 pruebas locales distintas aprobadas entre generación compartida, comentarios, Bienvenida, envíos electorales, registro editorial, publicadores y TheRoberts. TheRoberts se probó en una copia preparada antes de instalar los cambios. Se comprobaron después estados de systemd, registros recientes y las bases locales en modo de lectura. Una comprobación posterior detectó importaciones faltantes en Forbes y Conspiración; fueron corregidas, se verificó la carga y se reiniciaron esos servicios y ProPublica.

La base electoral confirmó `remote_id=1298`, estado `draft` y error vacío; el registro editorial contiene ese borrador. La cola editorial pasó de vacía a dos borradores pendientes en la comprobación de las 08:55.

## Dependencias externas pendientes

**Es necesario recargar el saldo o resolver la facturación de la API de OpenAI.** No se cambiaron claves ni límites de gasto. Los bots pueden estar activos esperando y todavía no generar nuevos comentarios o artículos. Los límites de Buffer deben restablecerse antes de confirmar nuevos envíos a redes. No se forzaron publicaciones ni se retiraron filtros para evitar esos límites.

La [documentación oficial de OpenAI](https://developers.openai.com/api/docs/guides/error-codes) distingue los errores por falta de cuota de los límites temporales; la clasificación de esta cuenta se basa en la respuesta real recibida.

Validación local: `bot_control_panel/private/repair-20261016/validation.json`.

Comprobación de las 08:57: el publicador de diez minutos descubrió los dos borradores reparados (`community: 1`, `news: 1`). TheRoberts cargó las correcciones y registró la espera de Buffer y el motivo exacto de la cuota agotada de OpenAI. V004 seguía activo, sin reinicios.
