# GhostWare — Bot de ventas y tickets (v4 · premium gamer)

## Qué hay de nuevo
- **Foto de cada videojuego:** al elegir un juego en el catálogo aparece su banner (CS2, GTA V / FiveM, Rob Run, Rust, Blood Strike, MTA). Las fichas de producto muestran la foto de su juego si el producto no tiene imágenes propias.
- **Banner de GhostWare** al inicio de cada ticket, en el panel de compras, el carrito, el pago y los paneles de tickets. El logo GW va como miniatura al costado.
- **Sin hosting:** las imágenes viajan con el bot, en la carpeta `imagenes/`. Si preferís links (postimg, etc.), siguen funcionando y tienen prioridad.
- **Estilo gamer:** títulos en negrita-sans (𝗖𝗘𝗡𝗧𝗥𝗢 𝗗𝗘 𝗖𝗢𝗠𝗣𝗥𝗔𝗦), subtítulos en versalitas, citas con `>`, tablas de planes y totales en bloques de código, medidor de stock `▰▰▰▱▱▱`, marcadores `▸` `❯` `✦`.
- **Entrega de productos:** después de **Confirmar pago**, el Staff toca **Entregar producto**, pega la key o los datos y el bot se los manda al cliente en el ticket (oculta con spoiler) y por DM. La key no queda en el log ni en el transcript.
- **Mis pedidos:** botón en el panel con las últimas 5 compras confirmadas del cliente.
- El bot muestra "Jugando a GhostWare Store · /panel".

## Cómo actualizar
1. Extraé este zip **sobre la carpeta de tu bot** (reemplaza `main.py`, `views.py`, `database.py`, `requirements.txt` y agrega `imagenes/`).
2. **No se pisa** tu `config.json`, `productos.json`, `cupones.json` ni `data/`.
3. `pip install -U -r requirements.txt`
4. Iniciá el bot y, como admin, corré **`/admin_imagen_local`**: vacía los links viejos de `config.json` para que usen los archivos de `imagenes/`.
5. Borrá los paneles viejos y publicá de nuevo `/panel` y `/ticket_panel`.

## Carpeta `imagenes/`
| Archivo | Dónde se ve |
|---|---|
| `ghostware.jpg` | Banner general: panel, catálogo, carrito, pago, **inicio de ticket**, compra exitosa |
| `logo.png` | Miniatura al costado de casi todas las tarjetas |
| `cs2.jpg` · `gta-v-fivem.jpg` · `rob-run.jpg` · `rust.jpg` · `blood-strike.jpg` · `mta.jpg` | Banner de cada juego (catálogo y fichas) |

- Para cambiar una imagen, reemplazá el archivo con **el mismo nombre** (`.jpg`, `.png`, `.webp` o `.gif`) y reiniciá.
- Para una categoría nueva, guardá `imagenes/<nombre-en-minúsculas-con-guiones>.jpg` (ej. categoría "Valorant" → `valorant.jpg`).
- Imágenes de un producto, en `productos.json`: `"imagen": "nixware.jpg"` (archivo de `imagenes/`) o un link; `"galeria"` admite hasta 3 más. `thumbnail` es la miniatura lateral.
- Tamaño recomendado: banners 16:9 (1280×720 va perfecto), miniaturas cuadradas.
- Prioridad: link en `config.json`/`productos.json` > archivo de `imagenes/`. Con `/admin_imagen` podés fijar un link para cualquier lugar.

## Comandos (solo Staff)
`/panel` · `/ticket_panel` · `/stats` · `/admin_stock` · `/admin_cupon` · `/admin_imagen` · `/admin_imagen_local`

## Flujo
`/panel` → juego → producto → plan → carrito (cupón / quitar) → **Pagar** → ticket `🛒-compra-usuario` con banner GhostWare → método de pago (datos con botón Copiar) → Staff **Confirmar pago** → **Entregar producto**.

## Notas
- Los botones **Copiar** de un pago dejan de funcionar si reiniciás el bot; el resto sigue andando.
- Discord limita cada mensaje a 40 componentes: el catálogo muestra 5 productos por página y el carrito 6 líneas.
- Las imágenes locales se adjuntan al mensaje; por eso están optimizadas (~200 KB cada una).
