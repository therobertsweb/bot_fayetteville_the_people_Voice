# Revisión de todos los bots — 3 de noviembre de 2026

Auditoría aproximadamente entre las 18:39 y las 18:44, hora de Los Ángeles. Se comprobaron los 20 bots del catálogo y TheRoberts mediante servicios reales, registros del día, carga de programas, historial SQLite de solo lectura y consultas HTTP públicas.

**No todos funcionan correctamente.** De los 20 servicios del catálogo, 17 están activos, dos esperan reinicio después de fallar y uno está detenido. Los 20 programas pasan la comprobación de carga y opciones de línea de comandos. Eso no demuestra publicación correcta.

| Bot o grupo | Resultado observado |
| --- | --- |
| Publicación cada 10 minutos | Activo; los ciclos recientes fallan por HTTP 502 al acceder al sitio. Historial local: 13 publicaciones hoy, cero envíos inciertos. Última confirmación local: artículo 2159 a las 15:26:24. No se pudo comprobar su estado remoto actual. |
| Diferenciador | En reinicio automático por HTTP 502; 40 reinicios acumulados en la instantánea. |
| AuthorResponder | En reinicio automático por HTTP 502; 38 reinicios acumulados en la instantánea. |
| Comentarios V004 | Activo; falla la consulta de artículos por HTTP 502. Después imprime que no hay artículos nuevos, aunque la lectura falló; ese mensaje no acredita una cola vacía. |
| Comentarios negativos | Activo; errores HTTP 502 al consultar artículos con varias cuentas. |
| Bienvenida | Activo; lecturas interrumpidas por HTTP 502 y espera de 15 minutos. |
| Forbes y ProPublica | Activos; generaron borradores con OpenAI hoy, pero los envíos posteriores fallan por HTTP 502. Antes aparece HTTP 530. |
| Business y Health | Activos; guardan borradores locales, pero el acceso API para enviarlos devuelve HTTP 502. Algunos artículos también quedan pendientes por falta de imagen verificable. |
| Entertainment y Lifestyle | Activos; usan NPR como fuente alternativa cuando falla Trends; los últimos candidatos quedan pendientes por falta de imagen principal verificable. |
| Conspiración / The People's Voice | Activo; lee diez artículos del RSS. Último candidato omitido por falta de imagen verificable. |
| Noticias locales | Activo; ciclos recientes terminan sin errores explícitos ni nuevos envíos confirmados. No se puede acreditar el funcionamiento completo mientras falle el sitio. |
| Biblioteca | Activo; no puede conectar a faylib.org: Network is unreachable. |
| Experiencias y eventos | Activo; el escaneo de api.vibemap.com falla por Network is unreachable. |
| Elecciones Noticias | Activo; dos fuentes fallan por ConnectionError en el último ciclo. |
| Elecciones Oficial | Activo; dos fuentes responden y una falla por ConnectionError. |
| Elecciones Boletín | Activo; ciclos recientes con 34 historias, cero actualizaciones y cero errores de fuentes. No se verificó publicación remota nueva. |
| Publicación por hora | Detenido, conforme al flujo previo que utiliza el publicador de diez minutos. |
| TheRoberts (adicional al catálogo) | Supervisor activo; último ciclo observado termina con código 1. Buffer conserva una pausa tras HTTP 429 de aproximadamente 16,65 días. También se omiten temas sin fuentes independientes o foto verificable. |

## Fallo principal y límites de la revisión

La portada y `/api/v1/posts` de fayettevillethepeoplevoice.com devolvieron HTTP 502 en consultas directas fuera del aislamiento. La respuesta identifica Cloudflare y contiene `error code: 502`. Esto confirma que el acceso falla; no identifica por sí solo la causa interna del servidor. Se debe revisar el alojamiento, la aplicación y la conexión con Cloudflare antes de dar por recuperada la publicación.

Las fuentes de Biblioteca y Experiencias y varias fuentes electorales también presentan fallos de conectividad. Hace falta resolver esa conectividad y volver a comprobar sus ciclos. Los estados compartidos de generación ahora contienen `request_spacing`, con cero fallos, y los registros de Forbes y ProPublica muestran generación real hoy: no se reproduce el diagnóstico antiguo de cuota agotada.

No se dispone en esta revisión de acceso administrativo al alojamiento del sitio ni al servicio de Buffer para resolver esos bloqueos externos. No se modificó código productivo, credenciales, servicios ni filtros, y no se hicieron publicaciones de prueba. Los bots conservan sus esperas y controles contra duplicados.

## Pruebas y evidencia

Se ejecutaron 126 pruebas existentes del panel: 121 pasaron inicialmente y cinco no pudieron usar sockets tmux dentro del aislamiento. Al repetir fuera del aislamiento el archivo completo de control, sus siete pruebas pasaron. Quedan así comprobadas las 126 pruebas distintas, sin fallos pendientes de esa ejecución.

Evidencia de estados, registros, carga de programas y bases: `bot_control_panel/private/revision-20261103-runtime.json`. Ese archivo es privado y contiene detalles de cuentas presentes en los registros; no compartir públicamente.

La recuperación completa queda pendiente de restablecer el acceso al sitio, las fuentes afectadas y Buffer, y confirmar después un ciclo y sus resultados remotos. Reiniciar procesos por sí solo no acredita esa recuperación.

## Comprobación posterior de API y bots

Las consultas HTTP directas posteriores siguen confirmando HTTP 502 en la portada, la API de artículos y la página de acceso del periódico. La API exacta de Trends responde HTTP 200 con una lista válida de 12 temas de Business; el RSS de NPR también responde HTTP 200. Los errores DNS de estas dos fuentes dentro del aislamiento no se reprodujeron fuera de él.

Systemd confirma el publicador de diez minutos, Business, Entertainment, Health y Noticias locales en `active/running`. Diferenciador y AuthorResponder están en `activating/auto-restart`, sin proceso principal, después de los fallos HTTP 502. La base local contiene 86 artículos marcados como borrador y ningún intento de publicación incierto; esos registros locales no acreditan su estado remoto actual ni que todos puedan publicarse.

Se conservaron los servicios y la configuración. El problema inmediato es recuperar el acceso al periódico y luego comprobar el flujo completo de los bots. La evidencia adicional se guarda en `bot_control_panel/private/api-bots-review-20261103.json`; contiene extractos privados de registros y no debe compartirse públicamente.
