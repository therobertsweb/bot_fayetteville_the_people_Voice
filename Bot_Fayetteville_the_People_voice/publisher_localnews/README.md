# Bot de noticias de Fayetteville

El bot revisa el RSS público de Fayetteville Flyer, filtra noticias locales y
usa la API de OpenAI para crear borradores originales en inglés. De forma
predeterminada, los borradores se guardan en el equipo; con `--publish` también
se publican directamente en Fayetteville The People's Voice.

## 1. Requisitos

- Python 3.10 o posterior.
- Una clave válida de OpenAI API con acceso al modelo configurado y saldo/
  facturación habilitados.
- Conexión a Internet.

Ejecuta los comandos desde la carpeta del proyecto, donde están
`article_creator.py` y `requirements.txt`.

## 2. Instalar dependencias

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

En Windows PowerShell, activa el entorno con:

```powershell
.\.venv\Scripts\Activate.ps1
```

## 3. Configurar OpenAI

Copia la plantilla y edita `.env`:

```bash
cp .env.example .env
```

Pon tu propia clave API en `.env`:

```env
OPENAI_API_KEY=tu_clave_api_de_openai
OPENAI_MODEL=gpt-4o-mini
```

No escribas comillas alrededor de la clave ni compartas el archivo `.env`.
Si `.env` ya existe, edítalo sin volver a copiar la plantilla encima.

## 4. Configurar la cuenta Publisher

Para publicar en el sitio, crea `publisher_account.txt` en la carpeta del
proyecto. Debe contener exactamente una línea con el correo y la contraseña de
la cuenta Publisher separados por `|`:

```text
correo@example.com|tu_contraseña
```

No compartas ni subas este archivo al control de versiones. La publicación usa
por defecto `https://fayettevillethepeoplevoice.com`; para otro servidor, indica
su URL con `--base-url`.

## 5. Crear y publicar noticias una vez

```bash
python article_creator.py \
  --source localnews \
  --lookback-hours 72 \
  --limit 10 \
  --daily-limit 10 \
  --publish \
  --publisher-account publisher_account.txt
```

Para guardar solo borradores locales, quita `--publish` y
`--publisher-account publisher_account.txt`.

`--publish` publica los artículos en el sitio público, no como borradores
privados. Requiere una cuenta Publisher en un archivo con formato
`email|password`. El artículo solo se publica si se encuentra una imagen real y
verificable en la página fuente. Sin `--publish`, los artículos solo se guardan
como JSON local.

## 6. Vigilar noticias continuamente

```bash
python article_creator.py \
  --source localnews \
  --lookback-hours 72 \
  --watch \
  --interval-minutes 5 \
  --limit 10 \
  --publish \
  --publisher-account publisher_account.txt
```

El proceso consulta el RSS cada cinco minutos. Para detenerlo, pulsa `Ctrl+C`.
Mantén abierta la terminal mientras el bot está funcionando.

## Cobertura y fuente

- La fuente automática es `https://fayettevilleflyer.com/feed/`.
- Se revisan noticias publicadas dentro de las últimas 72 horas por defecto.
- El bot redacta usando solamente el título y el resumen disponibles en el RSS;
  al publicar, consulta la página fuente únicamente para encontrar y verificar
  una imagen.
- Prioriza noticias de Fayetteville. Solo acepta noticias de otra ciudad cuando
  el título/resumen indican que Fayetteville está directamente involucrada o
  recibirá un impacto concreto. Una mención incidental o el interés regional
  general no bastan.
- OpenAI redacta el artículo usando únicamente la información del feed; si no
  hay datos suficientes o conexión local, la noticia se omite.

## Archivos generados

- Borradores JSON: `drafts/localnews/`
- Historial de noticias procesadas: `creator_state_localnews.json`

El estado evita volver a procesar las mismas noticias en modo `--watch`. Para
revisar un periodo distinto, cambia `--lookback-hours`; por ejemplo,
`--lookback-hours 24` busca solo las últimas 24 horas.

## Opciones de ejecución

| Opción | Predeterminado | Uso |
|---|---:|---|
| `--source localnews` | — | Activa el modo automático de noticias locales |
| `--lookback-hours 72` | `72` | Antigüedad máxima de las noticias RSS |
| `--limit 10` | `1` | Máximo de borradores que intenta crear por revisión |
| `--daily-limit 10` | `1` | Máximo de artículos en ejecución única; no limita `--watch` |
| `--watch` | Desactivado | Repite las revisiones continuamente |
| `--interval-minutes 5` | `60` | Minutos entre revisiones con `--watch` |
| `--category local-news` | `local-news` | Categoría editorial del borrador |
| `--output RUTA` | `drafts/localnews` | Directorio para guardar los borradores |
| `--state RUTA` | `creator_state_localnews.json` | Archivo de noticias ya procesadas |
| `--publish` | Desactivado | Publica inmediatamente en el sitio público |
| `--publisher-account RUTA` | — | Archivo con una cuenta Publisher (`email|password`) |
| `--base-url URL` | `https://fayettevillethepeoplevoice.com` | URL del sitio Publisher |

`--limit` limita cada ciclo, no garantiza que se cree esa cantidad: el feed debe
contener noticias nuevas, pertinentes y con suficientes datos. Con `--publish`,
cualquier artículo creado y aprobado se publica inmediatamente en el sitio
público.

En ejecución única, `--daily-limit` limita cuántos artículos se generan ese día.
Con `--watch`, el bot consulta repetidamente, omite las noticias ya procesadas y
usa `--limit` como máximo por ciclo; detenerlo con `Ctrl+C` evita nuevas
publicaciones.

## Si no crea borradores

- **“No se encontraron noticias RSS recientes”**: puede que el feed no tenga
  publicaciones nuevas dentro del periodo configurado. Prueba
  `--lookback-hours 168` para revisar siete días.
- **“OMITIDO fuera de cobertura o sin datos suficientes”**: el filtro no encontró
  una conexión directa con Fayetteville o el resumen del feed no alcanza para
  redactar sin inventar hechos.
- **Error de API o autenticación**: comprueba `OPENAI_API_KEY`, que el archivo
  `.env` esté en la carpeta del proyecto y que tu cuenta de OpenAI API tenga
  facturación/crédito disponible.
- Si ves `Sincronización terminada; próximo intento...`, el modo `--watch` sigue
  ejecutándose y volverá a consultar cuando pase el intervalo configurado.
