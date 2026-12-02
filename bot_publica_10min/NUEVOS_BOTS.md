# Propuesta editorial y cuentas nuevas

Investigación realizada el 10 de octubre de 2026. La recopilación electoral está
implementada en [ELECCIONES](ELECCIONES/README.md): noticias, cambios oficiales y
boletín local. Las demás propuestas y la publicación electoral remota siguen
pendientes. `users.txt` es una plantilla para cuentas nuevas; el publicador actual
no la consume.

## Prioridad de desarrollo

| Prioridad | Bot propuesto | Utilidad | Cuenta nueva sugerida |
| --- | --- | --- | --- |
| 1 | Arkansas Electoral | Cambios en candidaturas, calendario, propuestas y resultados con fuente y hora | Redacción Electoral Arkansas |
| 2 | Fayetteville Municipal | Agendas, decisiones, presupuestos y seguimiento de compromisos | Observatorio Fayetteville |
| 3 | Alertas locales | Alertas meteorológicas oficiales y actualizaciones de cada incidente | Servicio Local |
| 4 | Dinero y poder | Informes de financiación de campañas; distinguir ámbito federal y estatal | Datos Públicos Arkansas |
| 5 | Economía y mundo | Selección editorial de The Economist mediante acceso autorizado | Mesa de Economía |
| 6 | Verificación y correcciones | Contrastar afirmaciones, enlazar documentos y registrar correcciones | Verificación Editorial |

Los nombres son propuestas para cuentas editoriales identificadas como automatizadas.
Cada bot tendrá una cuenta nueva asignada explícitamente, su sesión, estado y registro.
No habrá selección aleatoria de cuentas ni reutilización de las cuentas anteriores.

## Arkansas Electoral

- Fuente principal: [Secretaría de Estado](https://www.sos.arkansas.gov/elections).
- [Resultados oficiales](https://www.sos.arkansas.gov/elections/research/election-results).
- [Búsqueda oficial de candidatos](https://candidates.arkansas.gov/).
- [Calendario 2026](https://www.sos.arkansas.gov/uploads/elections/2026_Election_Calendar_Rev._6-2025_.pdf): votación anticipada desde el 19 de octubre; elección general el 3 de noviembre. Revalidar cambios antes de cada aviso.
- [Educación electoral de University of Arkansas Extension](https://www.uaex.uada.edu/business-communities/voter-education/): contexto no partidista sobre medidas electorales.
- [Arkansas Advocate](https://arkansasadvocate.com/about/): cobertura complementaria; respetar sus [condiciones de republicación](https://arkansasadvocate.com/republishing-guidelines/), incluidos autoría, enlaces, imágenes y restricciones comerciales. No asumir permiso para traducciones o modificaciones sustanciales.

Primera versión: revisión cada hora y boletín diario de novedades verificadas;
publicar solo cambios sustanciales. Separar resultados preliminares, proyecciones
de medios y resultados certificados. No declarar ganadores a partir de una tendencia.
Las comparaciones de candidatos utilizarán las mismas preguntas y criterios para todos.
Las noticias antiguas no se presentarán como novedades por haber sido descubiertas hoy.

## The Economist

La [Content API oficial](https://developer.economist.com/) ofrece acceso a socios
con Economist Pro y socios de sindicación autorizados. Requiere solicitar acceso
y recibir credenciales. El alcance de la publicación depende del acuerdo contratado.

Para incorporar artículos al periódico, consultar al equipo de
[Syndication & Licensing](https://www.economist.com/syndication/contact-us)
(syndication@economist.com). Para una pieza concreta existe
[RightsLink / Reuse this content](https://www.economist.com/syndication/permissions).
La existencia de RSS o una suscripción de lectura no implica permiso de republicación.
No se verificó un RSS operativo en esta revisión. No hay integración activada ni
compra o solicitud enviada. Definir idioma, volumen, traducción y derechos deseados
antes de contratar.

## Otras fuentes comprobadas

- Fayetteville: [agendas, actas y vídeos municipales](https://fayetteville-ar.gov/3947/Public-Meetings-Agendas-Minutes-Videos).
- Clima: [API del National Weather Service](https://www.weather.gov/documentation/services-web-api), con previsiones y alertas. Conservar vigencia, zona y cancelaciones oficiales.
- Financiación federal: [FEC](https://www.fec.gov/data/browse-data/) y OpenFEC. Para candidaturas estatales usar [declaraciones de Arkansas](https://www.sos.arkansas.gov/elections), no atribuir a FEC cobertura estatal completa.

## Flujo propuesto para el periódico

Fuente → detección de novedades → comprobación de datos y duplicados → borrador
con enlaces → revisión editorial → publicación → seguimiento y correcciones.

Cada noticia conservará fuente, fecha del hecho, fecha de consulta, autoría editorial
y cambios posteriores. El producto debería explicar qué ocurrió, qué cambió y por
qué afecta a la comunidad. Un resumen diario en español e inglés y seguimiento por
tema aportarían más que aumentar el número de publicaciones.

El publicador actual recoge borradores de todas las cuentas admin/advertiser.
Antes de enviar borradores electorales al sitio hay que separar su cola o añadir
un control explícito de aprobación; dejarlos como borrador no garantiza revisión
humana con la configuración actual. Preparar primero borradores locales.

## Preparación de cuentas

1. Crear las cuentas nuevas en el sitio; una por bot.
2. Añadirlas a `users.txt`, una línea `correo|contraseña` por cuenta. El archivo está excluido de Git y tiene permisos 600.
3. Al implementar, asignar explícitamente cada cuenta a un bot y rechazar correos repetidos o ya usados por los bots anteriores. No registrar contraseñas en mensajes ni logs.
4. Probar inicio de sesión y borradores locales antes de activar publicación. La recopilación electoral ya funciona sin credenciales; faltan las cuentas nuevas y la integración de publicación.
