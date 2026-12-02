# Bot de Experience Fayetteville

Escanea el calendario de https://www.experiencefayetteville.com/calendar,
genera artículos originales en inglés con la misma configuración OpenAI del
bot de biblioteca y los envía a **Draft** de Fayetteville The People's Voice.
Conserva el bot anterior intacto.

El calendario usa Vibemap. Este bot consulta su feed JSON con paginación,
eventos aprobados y etiqueta Fayetteville, y verifica las fechas en
`America/Chicago` (o la zona indicada por el evento). Descarta eventos vencidos,
cancelados, fuera del área y fechas inválidas. Si no existe hora final, solo
acepta eventos que todavía no empezaron. Cada ocurrencia recurrente puede
producir su propio artículo. Consulta una ventana móvil de 90 días.

## Ejecutar

Desde la raíz de este proyecto:

```bash
python3 -m pip install -r publisher_Experience/requirements.txt
# Consultar sin generar ni enviar artículos:
python3 publisher_Experience/event_bot.py --scan-only --limit 3
# Generar un artículo y enviarlo al Draft del periódico:
python3 publisher_Experience/event_bot.py --limit 1
# Revisar permanentemente, hasta 10 artículos por revisión:
python3 publisher_Experience/event_bot.py --watch --interval-minutes 60 --limit 10
```

Lee `publisher_Experience/.env` y después `publisher_Library/.env`, sin
sobrescribir variables ya configuradas. Requiere `OPENAI_API_KEY` y utiliza
`OPENAI_MODEL` (predeterminado: `gpt-4o-mini`). Usa la cuenta en
`publisher_Experience/publisher_account.txt`, junto a `event_bot.py`; se puede elegir otra mediante
`--publisher-account /ruta/cuenta.txt`, con una línea `email|password`.
No registra contraseñas ni tokens.

`--local-only` guarda artículos locales sin enviarlos. Una ejecución posterior
normal envía esos artículos pendientes, si aún están vigentes, sin generarlos
otra vez. `--scan-only` no usa OpenAI ni la cuenta Publisher.

## Funcionamiento continuo

La unidad `experience-events.service` está preparada para este equipo:

```bash
mkdir -p ~/.config/systemd/user
cp publisher_Experience/experience-events.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now experience-events.service
systemctl --user status experience-events.service
journalctl --user -u experience-events.service -n 40
```

Si el inicio manual indica que ya hay otra instancia, el servicio puede estar
ejecutándose en segundo plano. Detén el servicio antes de iniciar el bot en una
terminal. No borres `events.lock`: su existencia no bloquea el inicio; el bloqueo
se libera automáticamente cuando termina el proceso.

Para reiniciar o detener:

```bash
systemctl --user restart experience-events.service
systemctl --user stop experience-events.service
```

Con `loginctl enable-linger "$USER"` el servicio de usuario puede continuar
sin sesión abierta y arrancar al encender el equipo. La máquina debe estar
encendida y conectada; durante suspensión o apagado no puede escanear.
La unidad contiene rutas absolutas: ajustarlas si se mueve la carpeta.

## Estado y garantías

- `events.sqlite3`: cola persistente, artículos generados, IDs remotos y errores.
- `drafts/`: copia JSON de la fuente, artículo y resultado remoto.
- `events.log`: registro con rotación automática.
- Bloqueo del estado para impedir dos instancias simultáneas sobre la misma cola.
- Reintentos con espera progresiva por evento y reintentos de red para lecturas.
- Los envíos usan un slug estable por evento/ocurrencia. Una respuesta 409 queda
  marcada `conflict` para revisión, sin cambiar el slug ni crear duplicados. Puede
  significar que un envío anterior llegó aunque su respuesta se perdiera.
- Solo se considera enviado cuando la API devuelve ID y `published: false`.
  No existe una opción de publicación pública ni llamadas a `/publish`.
- No se modifican artículos remotos ya enviados ni se eliminan al expirar:
  los editores deben revisar fechas, hechos e imágenes antes de publicarlos.
- Los cambios en una fuente pendiente regeneran el artículo antes de enviarlo.
- Los eventos sin imagen propia se reintentan sin inventar una imagen.
- El máximo de intentos por escaneo controla volumen y consumo de OpenAI.
  Diez por hora puede acumular pendientes si el calendario crece más rápido;
  se puede aumentar `--limit` en la unidad y reiniciar el servicio.

No borrar la base de datos ni usar estados diferentes en procesos simultáneos.
El slug estable protege también frente a reenvíos, pero conservar el estado
evita regeneración innecesaria y mantiene los IDs de los borradores.

## Pruebas

```bash
python3 -m unittest discover -s publisher_Experience -p 'test_*.py' -v
```

Contrato verificado: [API del periódico](https://fayettevillethepeoplevoice.com/api/v1/openapi.json),
`POST /posts`: “Always creates an unpublished draft owned by the token account.”
Generación JSON basada en la [documentación oficial de OpenAI](https://developers.openai.com/api/docs/guides/structured-outputs).


#bot automatico 
python3 publisher_Experience/event_bot.py \
    --event-days 90 \
    --limit 5 \
    --state publisher_Experience/events.sqlite3 \
    --output drafts_experience \
    --watch \
    --interval-minutes 60
#iniciar bot update 

  python3 event_bot.py --watch --interval-minutes 60 --limit
  10
