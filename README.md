# GhostWare — Bot de ventas y tickets (v2 visual)

## 1. Instalación
```bash
python -m venv venv
venv\Scripts\activate          # Windows  (Linux/Mac: source venv/bin/activate)
pip install -U -r requirements.txt   # Python 3.10+
```

## 2. Token y permisos
1. https://discord.com/developers/applications → New Application → **Bot** → Reset Token.
2. Activá **MESSAGE CONTENT INTENT** (para que el transcript guarde el texto).
3. Invitalo con scopes `bot` + `applications.commands` y permiso **Administrator** (o Manage Channels, Manage Roles, View/Send/Embed/Attach/Read History).
4. Token en `config.json` → `"token"` o variable de entorno `DISCORD_TOKEN`. Nunca lo compartas.

## 3. IDs (`config.json`)
Modo desarrollador de Discord → clic derecho → Copiar ID: `guild_id`, `staff_role_id`, `ticket_category_id`, `log_channel_id`, `tutorials_channel_id`.

## 4. Imágenes: dónde van los links

Los links tienen que ser **directos** (terminan en .png/.jpg/.gif o son de cdn.discordapp.com). Truco: subí la imagen a un canal privado de Discord, clic derecho → *Copiar enlace*.

### Opción A — con comandos (recomendado, sin reiniciar)
`/admin_imagen destino:<dónde> url:<link>` (+ `producto`, `categoria` o `metodo` si el destino lo pide).

| Destino | Se ve en |
|---|---|
| Logo (miniatura lateral) | Al costado de los embeds principales y como icono de autor |
| Icono del footer | Footer de todos los embeds |
| Banner panel / catálogo / carrito / pago / ticket / panel de tickets / compra exitosa | Imagen grande de cada pantalla |
| Producto · banner | Imagen grande de la ficha del producto |
| Producto · miniatura lateral | Imagen chica al costado de la ficha |
| Producto · agregar a galería | Hasta 3 imágenes extra → **galería en cuadrícula** (banner + 3 = 4) |
| Categoría · banner / miniatura | Pantalla de cada categoría |
| Método de pago · imagen lateral | Logo de Mercado Pago/PayPal/cripto al pagar |

### Opción B — editando los JSON
- `config.json` → `"imagenes"` (logo, footer_icon, banner_*) y `pagos.<método>.imagen`.
- `productos.json` → por categoría: `imagen`, `thumbnail`; por producto: `imagen`, `thumbnail`, `galeria` (lista de hasta 3 links), `etiqueta` (ej. "🔥 Más vendido") y `caracteristicas` (lista de textos).

Los campos vacíos simplemente no muestran nada.

## 5. Ejecutar
`python main.py` → en tu servidor: `/panel` (catálogo) y `/ticket_panel` (Comprar / Soporte / HWID).

## Comandos (solo Staff)
`/panel` · `/ticket_panel` · `/stats` · `/admin_stock` · `/admin_cupon` · `/admin_imagen`

## Flujo de compra
`/panel` → categoría → producto (galería + plan) → Agregar al Carrito → Carrito (cupón/vaciar/seguir) → Pagar → ticket `🛒-compra-usuario` → método de pago → datos con botón Copiar → ping al Staff → Staff confirma (descuenta stock, log).

## Notas
- Si cambiás el logo o banners, se ve en los **próximos** mensajes; los paneles ya publicados no se actualizan solos (volvé a correr `/panel` / `/ticket_panel`).
- La galería usa un truco de Discord: embeds con la misma URL se agrupan en cuadrícula. `web_url` en `config.json` es esa URL (puede ser tu invitación al server).
- Botones de Discord: solo 4 colores (azul, gris, verde, rojo).
