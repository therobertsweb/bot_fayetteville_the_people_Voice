# Revisión de bots — 13 de octubre de 2026

Revisados los 20 bots principales del panel FTPV y el bot TheRoberts. La comprobación final de configuración, acceso y fuentes pasó para los 20 bots del panel. La comprobación final de procesos confirmó 16 bots del panel activos, sin instancias duplicadas; TheRoberts también está activo. Cuatro bots del panel estaban detenidos antes de la revisión y siguen detenidos.

## Reparaciones aplicadas

- Elecciones: se corrigió la ruta de carga de los módulos compartidos de imágenes. El boletín dejó de reiniciarse y confirmó el borrador 1420.
- Bienvenida: se actualizó la configuración para usar la sesión actual del publicador de diez minutos. Completó una revisión sin errores y con cero reinicios después del cambio.
- Business, Entertainment, Health y Lifestyle: se reconoce el material ya registrado, se conservan borradores para reintentos y se utilizan URLs estables por fuente. Los registros posteriores al cambio muestran fuentes omitidas por estar registradas y nuevos envíos 1422, 1423 y 1424.
- Business, Entertainment, Health, Lifestyle y Library: se corrigieron URLs que podían terminar en guion al truncarse.
- Business, Entertainment, Health y Lifestyle: los errores HTTP 401, 403 y 429 al enviar detienen el ciclo y conservan el borrador para la siguiente revisión.
- Publicador de diez minutos: se confirmó que el artículo 1422 sí se publicó y se reconciliaron sus datos locales sin volver a enviarlo. Tras reiniciarlo, el publicador confirmó las publicaciones 1421 y 1420 y quedó esperando su siguiente revisión. El modo continuo ahora consulta cualquier intento incierto antes de permitir otro envío. Si no puede resolverlo, no continúa publicando.
- Verificación: se usa la sesión compartida actual, con lectura correcta de las cookies; se espacian las comprobaciones y se guardan fechas por bot. Las elecciones no reciben una marca de acceso a generación con IA que no se comprobó.
- Pruebas: se aislaron los controles de systemd para que las pruebas del catálogo no controlen servicios reales. Una ejecución inicial detuvo Comentarios negativos; fue restaurado y comprobado activo. También se actualizó la prueba antigua de publicación para comprobar el formulario CSRF que usa el bot.
- Se actualizaron los hashes de los programas modificados en el registro de mantenimiento, conservando los estados y bloqueos de revisión existentes.

## Estado final

| Bot | Ejecución | Acceso/configuración | Última comprobación UTC |
| --- | --- | --- | --- |
| responder-comentario | Detenido desde antes | Correcto | 2026-10-13T15:47:52Z |
| bot_diferenciador | Detenido desde antes | Correcto | 2026-10-13T15:47:25Z |
| bot_negativos | Activo | Correcto | 2026-10-13T15:48:30Z |
| comment_v004 | Detenido desde antes | Correcto | 2026-10-13T15:48:11Z |
| publisher_conspiration | Activo | Correcto | 2026-10-13T15:48:51Z |
| bot_publica_10min | Activo | Correcto | 2026-10-13T15:55:23Z |
| codex-publica-bot | Detenido desde antes | Correcto | 2026-10-13T15:55:07Z |
| welcome_bot | Activo | Correcto | 2026-10-13T15:49:57Z |
| publicher_localnews | Activo | Correcto | 2026-10-13T15:50:46Z |
| publisher_Library | Activo | Correcto | 2026-10-13T15:51:22Z |
| publisher_Experience | Activo | Correcto | 2026-10-13T15:51:04Z |
| publisher_health | Activo | Correcto | 2026-10-13T15:53:29Z |
| publisher_business | Activo | Correcto | 2026-10-13T15:52:13Z |
| publisher_entretainment | Activo | Correcto | 2026-10-13T15:52:40Z |
| publisher_politics | Activo | Correcto | 2026-10-13T15:53:56Z |
| publisher_forbes | Activo | Correcto | 2026-10-13T15:49:21Z |
| publisher_propublica | Activo | Correcto | 2026-10-13T15:49:41Z |
| elecciones_boletin | Activo | Correcto | 2026-10-13T15:46:58Z |
| elecciones_oficial | Activo | Correcto | 2026-10-13T15:46:43Z |
| elecciones_noticias | Activo | Correcto | 2026-10-13T15:46:28Z |

TheRoberts: proceso activo en tmux, 54 pruebas locales aprobadas. Sus registros muestran consultas de fuentes y temas omitidos por no contar con fuentes independientes suficientes; no se certificó una nueva publicación remota de este bot.

## Validación y límites

Todas las suites locales ejecutadas terminaron correctamente después de las correcciones. El publicador de diez minutos pasó 75 pruebas; las nuevas pruebas también cubren reutilización del borrador tras un fallo, deduplicación por fuente, URLs válidas y pausa ante HTTP 429.

La comprobación de acceso de AuthorResponder, Diferenciador y los dos bots de comentarios autenticó una cuenta por bot, no todas sus cuentas. Los tres bots electorales comprobaron sus siete cuentas asignadas. El acceso al modelo se comprueba mediante consulta de disponibilidad; no se generaron artículos adicionales como parte de la prueba de acceso.

Algunos borradores de eventos siguen pendientes porque sus textos o HTML no superan los filtros. Los filtros siguen bloqueándolos antes del envío. Los límites HTTP, las fuentes que no responden y futuros vencimientos de sesiones dependen de los servicios externos; un proceso activo no garantiza que todos sus artículos se publiquen.

Publicación por hora permanece detenida según el flujo del proyecto, que usa el publicador de diez minutos. Diferenciador, AuthorResponder y Comentarios V004 permanecen detenidos como estaban al iniciar esta revisión. Las copias antiguas y los ZIP no son instancias adicionales activas.

Informes técnicos: `bot_control_panel/private/bot-verification.json`, `bot_control_panel/private/local-test-audit.json` y `bot_control_panel/private/operational-maintenance.json`.
