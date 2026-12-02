# Revisión de bots — 16 de octubre de 2026

Comprobación realizada alrededor de las 08:41, hora de Los Ángeles. Se consultaron los procesos reales, los servicios systemd de usuario y los registros recientes de los 20 bots principales del panel, además del terminal de TheRoberts. Se comparó el resultado con la revisión del 13 de octubre.

## Resultado

No todos están funcionando correctamente. En la instantánea hay 15 servicios del panel activos, uno en espera de reinicio automático y cuatro detenidos. TheRoberts tiene su supervisor activo, pero sus ciclos terminan con error.

| Bot | Estado observado y resultado reciente |
| --- | --- |
| Publicación cada 10 minutos | Activo, sin reinicios desde su arranque. Revisión 08:37: cola revisada de 0 borradores aptos; ninguna publicación confirmada en ese ciclo. |
| Noticias locales | Activo; el acceso al sitio devuelve HTTP 429 y aborta cada ciclo reciente. |
| Business | Activo; HTTP 429 del sitio. Fuente de tendencias no disponible; usa su fuente alternativa NPR. |
| Entertainment | Activo; HTTP 429 del sitio. Usa fuente alternativa NPR. |
| Health | Activo; HTTP 429 del sitio. Usa fuente alternativa NPR. |
| Lifestyle | Activo; HTTP 429 del sitio. Usa fuente alternativa NPR. |
| Forbes | Activo; errores HTTP 429 al procesar artículos. El registro resumido no identifica qué petición concreta devuelve ese estado. |
| ProPublica | Activo; consulta 16 temas por ciclo, sin errores en las últimas líneas. No se confirmó un nuevo envío. |
| Conspiración | Activo; consulta 10 artículos RSS por ciclo, sin errores en las últimas líneas. No se confirmó un nuevo envío. |
| Experiencias y eventos | Activo; lee 757 eventos de 8 páginas; último escaneo con 0 intentos y 0 borradores remotos. |
| Biblioteca y comunidad | Activo; repite un borrador de yoga que el filtro rechaza por HTML o imágenes incrustadas no admitidas. |
| Elecciones: noticias | Activo; lee fuentes, pero el envío falla porque el sitio no confirma identidad, propiedad y contenido del artículo. |
| Elecciones: oficial | Activo; consulta fuentes sin errores recientes; último ciclo sin novedades. |
| Elecciones: boletín | Activo; revisiones sin errores recientes y sin novedades. |
| Comentarios negativos | Activo; numerosas llamadas consecutivas a generación fallan con HTTP 429 de OpenAI. El proceso continúa intentando otros comentarios. |
| Bienvenida | En reinicio automático: ConnectionError a las 08:39; salida 1. El contador de reinicios acumulado desde el arranque del servicio es 19. Los ciclos anteriores terminaron con 0 respuestas. |
| Diferenciador | Detenido; ya figuraba detenido en la revisión del 13 de octubre. |
| AuthorResponder | Detenido; ya figuraba detenido en la revisión del 13 de octubre. |
| Comentarios V004 | Detenido; ya figuraba detenido en la revisión del 13 de octubre. |
| Publicación por hora | Detenido; el flujo documentado utiliza el publicador de diez minutos. |
| TheRoberts | Supervisor activo; ciclos recientes terminan con código 2 por HTTP 429 de OpenAI. También pospone envíos por no poder verificar historial/canales de Buffer y omite temas sin foto original disponible. |

## Prioridades de reparación

1. Investigar la causa de los HTTP 429 del sitio y de OpenAI; limitar los reintentos de Comentarios negativos y aplicar esperas apropiadas. Los registros revisados no permiten distinguir cuota agotada de límite temporal de OpenAI.
2. Revisar el error de conexión y la recuperación de Bienvenida.
3. Investigar la falta de confirmación de envíos electorales antes de reintentarlos, comprobando si existen remotamente para evitar duplicados.
4. Corregir el borrador bloqueado de Biblioteca manteniendo la validación de contenido.
5. Revisar la cola apta del publicador y el acceso a Buffer de TheRoberts.

## Alcance

Esta fue una revisión operativa: no se modificó código, no se activaron ni detuvieron servicios y no se hicieron publicaciones de prueba. Un servicio activo o un ciclo sin errores no acredita una publicación remota correcta. No se ejecutó la verificación masiva de accesos para no añadir autenticaciones mientras el sitio ya devuelve HTTP 429. Los cuatro bots detenidos no se consideran fallos nuevos.

Evidencia por servicio: `bot_control_panel/private/revision-20261016-runtime.json`, con estados y últimas siete líneas disponibles dentro de una ventana de seis horas. TheRoberts se comprobó mediante su terminal tmux.
