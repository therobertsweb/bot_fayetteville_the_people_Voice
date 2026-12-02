# Publicador y Biblioteca — 19 de octubre de 2026

Comprobación a las 11:40–11:42, hora de Los Ángeles.

- Biblioteca: reiniciado ftpv-publisher_Library.service a las 11:40:36. Ciclo de calendario completado a las 11:40:38 sin eventos nuevos pendientes; próxima revisión en 60 minutos. Cuenta actual verificada mediante inicio de sesión API HTTP 200, ID de usuario 43. No se guardaron credenciales en este informe.
- Publicador: el servicio estaba activo pero mantenía cargada una versión anterior del validador de idioma. El artículo 1670 fallaba en el proceso antiguo y pasa con el código actual. Se reinició bot-publica-10min.service a las 11:41:15; detectó un borrador elegible. Se verificó después por API administrativa que el artículo 1670 tiene published=true.
- Los artículos 1629, 1630 y 1631 siguen en borrador: únicamente sus photo_link difieren del registro editorial, y las imágenes actuales no figuran en la tabla de imágenes revisadas. Se conserva la validación; requieren revisar las imágenes antes de entrar nuevamente en la cola.
- Ambos servicios comprobados activos después del reinicio. No se modificó código, credenciales, contenido, historial ni restricciones de revisión.
