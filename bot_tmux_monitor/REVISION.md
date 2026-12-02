# Revisión del 30 de septiembre de 2026

Se encontró un servidor tmux del usuario en `/tmp/tmux-1000/default`, con 13 sesiones. Se revisaron procesos y salida del terminal sin hacer solicitudes a la API. Una sesión es una interfaz Codex (`codex-commentV004`), excluida del monitoreo de bots.

| Sesión | Resultado |
|---|---|
| bot_diferenciador | Detenido. Historial con HTTP 429 y último intento con inicio de sesión no confirmado. |
| bot_publica_10min | Detenido desde 04:31 UTC: «El artículo cambió de página; actualizar inventario antes de publicar». |
| responder-comentario | Detenido. Último intento con inicio de sesión no confirmado. |
| comment_v004 | Activo y comentarios PUBLICADO; historial con 429 en `/api/v1/auth/login` y conexiones reiniciadas. Audita repetidamente 272 artículos. |
| codex-publica-bot | Activo, revisiones horarias. Último lote exitoso visible a las 06:26 UTC; desde 07:27 hasta 18:34 UTC ve un borrador pero confirma cero publicaciones. Requiere revisar por qué ese borrador se omite. |
| publicher_localnews | Activo. Publicación confirmada ID 601 y ciclos cada 5 minutos. |
| publisher_business | Activo. Publicaciones confirmadas 603–606. Algunas fuentes fallan por timeout/401. |
| publisher_entretainment | Activo. Publicaciones confirmadas 607–608. Fuentes con 402 y timeout. |
| publisher_health | Activo, degradado. Rechazos HTTP 400 por títulos de más de 100 caracteres; no basta con que siga ejecutándose. |
| publisher_politics | Activo pero configuración inesperada: ejecuta article_creator.py desde publisher_business con categoría Lifestyle. Publicaciones confirmadas 610, 615, 617, 618. |
| publisher_Library | Activo. Escaneo termina; omite eventos sin imagen real verificable. No se observa éxito nuevo en el último ciclo. |
| publisher_Experience | Activo. Último escaneo registra 5 borradores remotos, incluidos IDs 614 y 616. Crea borradores (`published=False`), no publicaciones públicas. |

Actualización durante la revisión, 12:08 PDT: otra actividad en el equipo reinició `bot_publica_10min`. A las 19:07:22 UTC confirmó IDs 607, 609, 602, 612, 579 y 588, por lo que ya está activo y publica. El monitor también detectó un proceso Python nuevo en `bot_diferenciador`; su éxito todavía no está confirmado. Los estados cambian en vivo: consultar el panel para la situación actual.

Negocios y la sesión «politics» usan la misma carpeta y no especifican `--state`: ambas emplean `creator_state.json` y `drafts`, con riesgo de sobrescribir contadores e historial. El nombre de sesión politics no corresponde a la categoría real Lifestyle.

Existe evidencia de limitación del sitio (429), pero no métricas suficientes para afirmar la carga exacta o la tasa total de solicitudes. No se observaron procesos de bots con CPU elevada en la instantánea. Las publicaciones confirmadas provienen de los mensajes locales de los bots; no se verificó su visibilidad remota. No se cambiaron configuraciones ni se reiniciaron los bots.
