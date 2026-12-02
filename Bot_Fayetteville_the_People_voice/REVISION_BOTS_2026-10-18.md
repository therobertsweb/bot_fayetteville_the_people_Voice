# Revisión de bots — 18 de octubre de 2026

Comprobación realizada aproximadamente entre las 06:43 y las 06:47, hora de Los Ángeles. Se revisaron los 20 bots del catálogo, los servicios reales de systemd, sus registros recientes, las bases SQLite en modo de lectura y el terminal de TheRoberts. También se consultó el sitio por HTTP sin publicar contenido.

## Resultado

**No todos están funcionando correctamente.** Hay 16 servicios activos, Bienvenida en reinicio automático y tres bots detenidos desde revisiones anteriores. Un proceso activo no demuestra que esté generando o publicando.

| Bot o grupo | Resultado comprobado |
| --- | --- |
| Publicación cada 10 minutos | Activo y sin reinicios. Última revisión observada a las 06:36: cola vacía, sin publicaciones. Hoy registra 0 publicaciones y 0 envíos inciertos. |
| Elecciones: noticias, oficial y boletín | Activos, sin reinicios. Consultas recientes de fuentes sin errores; último ciclo de cada uno sin novedades. |
| ProPublica | Activo. Consulta 16 temas por ciclo sin errores recientes; no se confirmó un nuevo borrador. |
| Forbes y Conspiración / The People's Voice | Activos, pero la generación falla explícitamente con `credit_balance_exhausted`. |
| Business, Entertainment, Health y Lifestyle | Activos, pero generación bloqueada por saldo/cuota agotados. La fuente de tendencias falla y se utiliza NPR como alternativa. |
| Noticias locales, Biblioteca, Comentarios negativos y Comentarios V004 | Procesos activos y durmiendo. Sin mensajes en la ventana reciente de seis horas. Sus últimos registros disponibles muestran errores de cuota y espera compartida de generación; no se acredita trabajo reciente completado. |
| Experiencias y eventos | Activo; lee 718 eventos de ocho páginas. A las 04:08 hubo dos fallos HTTP 429 al generar; ciclos posteriores sin intentos ni borradores nuevos. |
| Bienvenida | Falla al validar la sesión administradora guardada. Estado observado: reinicio automático, salida 1, contador acumulado de 370 reinicios. La base local no registra respuestas. |
| Diferenciador y AuthorResponder | Detenidos, como en revisiones anteriores; no se activaron. |
| Publicación por hora | Detenido conforme al flujo documentado, que utiliza el publicador de diez minutos. |
| TheRoberts | Supervisor en funcionamiento; ciclos terminan con código 2 por generación bloqueada. Buffer mantiene una espera tras HTTP 429; algunos temas se omiten por falta de foto original o fuentes verificables. |

## Sitio, publicaciones y sesión

- La portada y la lista pública de artículos respondieron **HTTP 200**.
- El artículo **1588**, último envío registrado como publicado por el publicador, respondió **HTTP 200** y `published=true`. El historial local lo fecha el **16 de octubre a las 23:06:09**, hora de Los Ángeles (17 de octubre a las 06:06:09 UTC).
- El registro editorial contiene 341 artículos marcados como publicados y un pendiente, **1258**, que también está bloqueado. Esto explica que no quede material elegible en ese registro.
- Una comprobación de lectura independiente con las cookies que selecciona el verificador **no pudo confirmar el permiso administrador**. Esta sesión guardada requiere renovación o revisión. El publicador utiliza otro flujo de autenticación y sigue completando revisiones; la comprobación de cookies por sí sola no demuestra un fallo de ese flujo.
- Los tres estados compartidos de generación contienen `credit_balance_exhausted`, y los registros actuales confirman que el problema persiste. No se hicieron llamadas de generación de prueba ni se modificó la facturación.

## Lo necesario para recuperar el funcionamiento

1. Restablecer saldo o cuota de las claves de generación afectadas. Después comprobar generación real y llegada de nuevos borradores.
2. Renovar o corregir la sesión administradora usada por Bienvenida y por la verificación de cookies; comprobar acceso y un ciclo posterior antes de darlo por recuperado.
3. Comprobar la recuperación de Buffer cuando termine su espera y confirmar el siguiente envío de TheRoberts.
4. Después de resolver esos bloqueos, confirmar publicaciones y comentarios remotos; los estados activos actuales no bastan.

No se modificó código ni configuración, no se reiniciaron servicios y no se activaron bots detenidos. No se publicaron comentarios, artículos ni mensajes de prueba.

Evidencia local: `bot_control_panel/private/revision-20261018-runtime.json` y `bot_control_panel/private/revision-20261018-site.json`. Los últimos registros adicionales de los cuatro bots silenciosos y sus estados de espera se consultaron directamente con journalctl y ps.
