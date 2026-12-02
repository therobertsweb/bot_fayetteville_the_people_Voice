# Bienvenida FTPV

Variante del bot existente, con una sola cuenta administradora. Ignora `advertiser`, `admin` y categorías desconocidas. Responde a comentarios de `comenter`, `commenter` y `author`, incluidas respuestas que tengan su propio `.comment-thread`. No enumera cuentas registradas sin comentarios.

Da la bienvenida y añade una respuesta mediante una plantilla que incluye un fragmento del comentario. No genera respuestas con IA. Ante menciones de bots, automatización o IA, publica solamente la bienvenida. El mensaje no lleva etiquetas de bot ni afirma ser una persona.

## Configuración

Desde esta carpeta, instala `requirements.txt`, copia `config.example.json` a `config.json` y configura una cuenta que **ya tenga permisos admin**. Define su contraseña en la variable de entorno `FTPV_ADMIN_PASSWORD`. Este programa no concede permisos.

Los selectores de categoría del ejemplo son orientativos: hay que adaptarlos al HTML real del sitio. `role_selector` debe seleccionar la categoría dentro de cada comentario; `admin_role_selector`, únicamente la categoría de la cuenta autenticada en la página posterior al acceso. Lee `data-role` o el texto del elemento. Categorías ausentes o ambiguas se omiten; si no puede verificar admin, detiene la publicación. La configuración local reutiliza la sesión Admin del publicador. Acceso, rol Admin y nombre público comprobados sin publicar. Consulta las categorías reales en /admin/users cuando se usa session_cookies.

Mantén la carpeta del bot original en su ubicación: esta variante reutiliza su acceso, formularios, control de límites y confirmación de publicaciones. Los comentarios deben estar presentes en el HTML y cada respuesta debe tener un hilo y formulario identificables como en el original; paginación o carga con JavaScript requieren adaptar la integración.

## Uso

```sh
python3 bot.py --config config.json                  # Simulación, sin publicar
python3 bot.py --config config.json --check-account  # Verificar admin
python3 bot.py --config config.json --live           # Publicar
python3 bot.py --config config.json --live --watch   # Repetir ciclos
python3 -m unittest discover -s tests -v
```

Personaliza el idioma y el texto con `welcome_template` y `reply_template`. Conserva la base SQLite: evita repetir una respuesta al mismo comentario sin cambios, bloquea autorrespuestas y detiene nuevos envíos si existe una publicación pendiente de confirmar. Un comentario editado se considera nuevo. Da la bienvenida por comentario elegible, no una sola vez por cuenta. Los límites se aplican por ciclo. En modo continuo, un fallo de lectura o HTTP 429 espera a la siguiente revisión solo si no existe ningún envío pendiente; los envíos inciertos siguen bloqueados para evitar duplicados.

La configuración local usa `session_cookies` apuntando a `../../bot_publica/.private/bot.cookies`, sin guardar la contraseña del administrador. Las cookies con vencimiento 0 se interpretan como cookies de sesión, igual que en curl. La regla compartida bloquea textos con etiquetas o presentaciones de bot/IA antes de publicar.
