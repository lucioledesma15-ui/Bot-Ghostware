# 👻 GhostWare Store — Bot de ventas y tickets para Discord

Bot premium (discord.py ≥ 2.7, Components V2) para vender software y cuentas de juegos: catálogo por juego, carrito, cupones, tickets de compra, pago por **Mercado Pago** y **PayPal**, entrega del producto, anuncio de cada compra, reseñas por estrellas y stats.

## ✨ Funciones
- **Panel `/panel`** con menú de 13 categorías (CUENTAS, COUNTER STRIKE, GTA / FIVEM, ROB RUN, RUST, BLOOD STRIKE, MTA, RAINBOW SIX, CALL OF DUTY, FORTNITE, TARKOV, WARDOS, OTROS), 58 productos y banner propio por juego.
- **Precios en USD y ARS** (cotización editable en `config.json`).
- **Carrito persistente**, cupones (`cupones.json`), stock con "Agotado" y productos "Próximamente" si el precio es 0.
- **Ticket privado** `🛒-compra-usuario` con banner GhostWare, métodos de pago con botón *Copiar*, **Confirmar pago** / **Entregar producto** (la key va por spoiler + DM y no queda en logs ni transcript).
- **Herramientas de ticket:** reclamar, cerrar (transcript a logs), agregar usuario, DM al cliente.
- **📨 Comprobante:** cuando el cliente sube su comprobante (imagen o PDF) en el ticket, el bot lo marca con 📨, renombra el canal a `🟡-pendiente-usuario`, le muestra una tarjeta tranquilizadora y avisa al rol staff. Al confirmar pasa a `✅-pagado-…` y al entregar a `📦-entregado-…` (Discord limita los renombres: si no entra, se omite). Requiere el intent **Message Content** activado en el Developer Portal.
- **⏳ Cierre automático:** al entregar, el ticket avisa que se cierra en 1 hora. Al cerrarse (solo o a mano) el cliente recibe su acceso por DM y la key se borra de `data/tickets.json`. Los cierres pendientes sobreviven a reinicios.
- **🔑 Ticket de licencia:** nueva opción "Licencias" en el panel de tickets: el cliente manda una captura (selfie con un papel o foto de su escritorio), el bot la reenvía al canal privado del Staff (`verificacion_channel_id`) y el Staff le entrega la key desde el ticket.
- **🔑 Keys:** `/entregar_key` genera (o toma del stock) una key `GW-XXXX-XXXX-XXXX`, la guarda con vencimiento en `data/licenses.json` y la manda por el ticket y por DM. `/agregar_stock` y `/stock` para administrarlas. Se sincronizan con el servidor de licencias de Railway.
- **🔎 `/buscar`** (autocompletado, para todos) y **💲 `/admin_precio`** (cambia el precio de un plan sin tocar el JSON).
- **⭐ Prueba social** en el catálogo (promedio de reseñas y ventas), **rol Cliente automático** (`cliente_role_id` en config) y **recordatorio al staff** si un comprobante lleva 10 min sin verificar.
- **🛒 Canal de compras:** al confirmar el pago se publica quién compró, qué producto, foto y staff.
- **⭐ Reseñas:** el cliente recibe un DM para calificar de 1 a 5 estrellas y luego puede escribir una reseña detallada que el bot publica en el canal de reseñas.
- `/stats` (tickets, ventas, ingresos, promedio de reseñas), `/admin_stock`, `/admin_cupon`, `/admin_imagen`, `/admin_imagen_local`.

## 📁 Estructura
```
bot.py                código principal y comandos
views.py              pantallas, botones y flujos
database.py           persistencia JSON
license_api.py        cliente del servidor de licencias (Flask en Railway)
productos.json        categorías, productos, planes, stock
cupones.json          cupones
config.example.json   plantilla de configuración (copiala a config.json)
imagenes/             banners y logo (viajan con el bot, sin hosting)
Procfile              worker para Railway
requirements.txt
```

## 🚀 Instalación local
1. Python 3.11+ (recomendado 3.12).
2. `pip install -r requirements.txt`
3. Copiá `config.example.json` → `config.json` y completá token e IDs.
4. `python bot.py`
5. En Discord, como admin: `/panel` y `/ticket_panel` en los canales que quieras.

### Bot en el Developer Portal
- Creá la app en https://discord.com/developers/applications → *Bot* → copiá el token.
- Intents: **Server Members Intent** activado.
- Invitación con scopes `bot` y `applications.commands`, permisos: Administrar canales, Ver canales, Enviar mensajes, Adjuntar archivos, Leer historial, Administrar roles/permisos de canal.

## ⚙️ config.json
| Clave | Qué es |
|---|---|
| `token` | Token del bot (o variable `DISCORD_TOKEN`) |
| `guild_id` | ID del servidor |
| `staff_role_id` | Rol que atiende tickets y usa los comandos admin |
| `ticket_category_id` | Categoría donde se crean los tickets |
| `log_channel_id` | Canal de logs del staff |
| `proofs_channel_id` | **Canal donde se publican los proofs de compra** (tarjeta con comprador, producto, precio, estrellas y foto) |
| `ventas_channel_id` | Canal de respaldo para los proofs si no está configurado `proofs_channel_id` |
| `resenas_channel_id` | **Canal donde se publican las reseñas** |
| `tutorials_channel_id` | Canal de tutoriales (opcional) |
| `verificacion_channel_id` | **Canal privado del Staff** que recibe las capturas del ticket de licencia |
| `licencias.api_url` / `licencias.api_key` | URL de tu servidor de licencias en Railway y la API key compartida |
| `cotizacion_ars` | Pesos por dólar para mostrar el ≈ en ARS |
| `imagenes` | Links opcionales que pisan los archivos de `imagenes/` |
| `pagos.mp` / `pagos.paypal` | Nombre, titular y lista `datos` (alias, CVU, link de pago…) |

Activá el modo desarrollador de Discord (Ajustes → Avanzado) y click derecho → *Copiar ID* para obtener cada ID.

## 🛍️ productos.json
```json
{ "id": "nixware", "nombre": "Nixware", "categoria": "COUNTER STRIKE", "etiqueta": "UNDETECTED",
  "descripcion": "…", "caracteristicas": ["Aimbot", "ESP"], "stock": 30,
  "planes": [ { "nombre": "1 Día", "precio": 5 }, { "nombre": "1 Semana", "precio": 10 } ] }
```
`precio` está en USD; el ARS se calcula con `cotizacion_ars`. Precio `0` = "Próximamente". Para una imagen propia de un producto: `"imagen": "nixware.jpg"` (archivo de `imagenes/`) o un link; `"galeria"` admite hasta 3 más.

## 🖼️ Imágenes (`imagenes/`)
`ghostware.jpg` (panel, inicio de ticket) · `logo.png` · `catalogo.jpg` · `carrito.jpg` · `compra-segura.jpg` (pago) · `exito.jpg` · `soporte.jpg` · un banner por juego (`cs2`, `gta-v-fivem`, `rob-run`, `rust`, `blood-strike`, `mta`, `rainbow-six`, `call-of-duty`, `fortnite`, `cuentas`). Reemplazá el archivo con el mismo nombre para cambiarlo. Para una categoría nueva usá `imagenes/<nombre-en-minusculas-con-guiones>.jpg`. Los links de `config.json` tienen prioridad sobre los archivos.

## 🔑 Licencias y verificación
El panel **/ticket_panel** tiene la opción **Licencias**: abre un ticket privado, el cliente manda una captura (selfie con un papel donde se lea su usuario, o foto de su escritorio) y el bot la reenvía a `verificacion_channel_id` con un ping al Staff.

Comandos del Staff:
- `/entregar_key usuario producto duracion [ticket]` → genera (o usa una del stock) una key, la guarda con vencimiento y la publica en el ticket + DM.
- `/agregar_stock producto cantidad` → precarga keys disponibles.
- `/stock` → disponibles / entregadas / total por producto y las últimas entregas.
- `/hwid_reset [key] [usuario]` → libera el HWID de una key (o de todas las de un usuario) para que el cliente pueda reactivarla en otra PC.

Todo se guarda en `data/licenses.json`. Si el servidor de licencias no responde, la key queda marcada como no sincronizada y el bot la reintenta cada 5 minutos.

**Contrato con tu Flask:**
```
POST {licencias.api_url}/api/licenses
X-API-Key: {licencias.api_key}

{"key": "GW-...", "product": "...", "discord_user_id": 123, "expires_at": "2026-01-10T12:00:00+00:00"}
→ 200/201
```
Si tu Flask usa otra ruta o campos, se ajusta en `registrar()` de `license_api.py`.

## 🔁 Flujo
`/panel` → juego → producto → plan → carrito (cupón) → **Pagar** → ticket → método de pago → Staff **Confirmar pago** →
  ① anuncio en el canal de compras ② DM al cliente con estrellas ③ reseña detallada en el canal de reseñas → Staff **Entregar producto**.

## ☁️ Deploy en Railway (paso a paso)
1. Subí el proyecto a GitHub (**sin** `config.json`: ya está en `.gitignore`).
2. En https://railway.app → *New Project* → *Deploy from GitHub repo* → elegí el repo. Railway detecta el `Procfile` (`worker: python bot.py`).
3. Pestaña **Variables** y agregá:
   - `DISCORD_TOKEN` = token del bot
   - `CONFIG_JSON` = el contenido de tu config **sin el token**, en una sola línea (copiá `config.example.json`, completá IDs, pagos, `verificacion_channel_id` y `licencias`, quitá la clave `token` y pegalo)
   - `DATA_DIR` = `/data`
4. Pestaña **Volumes** → *New Volume* → *Mount path* `/data`. Ahí se guardan stock, cupones, tickets, carritos, reseñas y licencias para que no se pierdan en cada deploy.
5. *Deploy*. En *Logs* debe aparecer "Conectado como …".
6. Si cambiás `productos.json` en GitHub después del primer deploy, borrá `productos.json` del volumen (o editá stock con `/admin_stock`): el volumen conserva la copia original.

## 🔒 Seguridad
- **Nunca** subas `config.json` ni el token a GitHub. Si el token se filtró, regeneralo en el Developer Portal.
- El bot solo vende por Mercado Pago y PayPal. Para sumar cripto hay que agregar su botón en `_pay_row` de `views.py` y agregar el método a `METODOS_ACTIVOS`.

## 📝 Notas
- Discord limita cada mensaje a 40 componentes: el catálogo muestra 5 productos por página y el carrito 6 líneas.
- Los botones *Copiar* dejan de funcionar al reiniciar el bot; el resto es persistente.
- Si el cliente tiene los DMs cerrados, no recibe la encuesta y el log del staff lo avisa.
