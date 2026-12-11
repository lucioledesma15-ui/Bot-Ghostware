"""
bot.py — Bot de ventas y tickets de GhostWare.

Ejecutar:  python bot.py
"""
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

import database as db
import license_api
import views

logging.basicConfig(level=logging.INFO)


class GhostBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # necesario para que el transcript incluya el texto
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)

    async def on_message(self, message: discord.Message):
        await views.procesar_mensaje(message)  # comprobantes de pago en tickets

    async def setup_hook(self):
        # Registrar vistas persistentes: los botones siguen funcionando tras reiniciar
        self.add_view(views.PanelView())
        self.add_view(views.TicketPanelView())
        self.add_view(views.TicketControlView())
        self.add_view(views.PaymentView())
        self.add_view(views.StaffConfirmView())
        self.add_view(views.ResenaDMView())
        self.add_view(views.ResenaGraciasView())

        gid = db.load_config().get("guild_id")
        if gid:  # sync por servidor = los comandos aparecen al instante
            guild = discord.Object(id=int(gid))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

        self.sync_licencias.start()

    async def on_ready(self):
        logging.info("Conectado como %s (%s)", self.user, self.user.id)
        await self.change_presence(status=discord.Status.online,
                                   activity=discord.Game(name="GhostWare Store · /panel"))
        views.reprogramar_cierres(self)  # cierres automáticos pendientes tras un reinicio

    async def close(self):
        self.sync_licencias.cancel()
        await super().close()

    # Reintenta las keys que no se pudieron registrar en el servidor de licencias.
    @tasks.loop(minutes=5)
    async def sync_licencias(self):
        if not license_api.configurado():
            return
        for lic in db.licencias_sin_sincronizar():
            try:
                await license_api.registrar(key=lic["key"], producto=lic["producto"],
                                            user_id=lic["user_id"], expira=lic["expira"])
            except license_api.LicenseAPIError as exc:
                logging.warning("Sincronización de licencias pendiente (%s): %s", lic["key"], exc)
                return  # el servidor está caído: se reintenta en la próxima vuelta
            db.marcar_sincronizada(lic["key"])

    @sync_licencias.before_loop
    async def before_sync_licencias(self):
        await self.wait_until_ready()


bot = GhostBot()


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        msg = "⛔ Solo el staff puede usar este comando."
    else:
        logging.exception("Error en comando", exc_info=error)
        msg = "❌ Ocurrió un error. Revisá la consola del bot."
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        return views.is_staff(interaction.user)
    return app_commands.check(predicate)


# --------------------------------------------------------------------------- #
# Paneles
# --------------------------------------------------------------------------- #
@bot.tree.command(name="panel", description="Publica el panel de compras de GhostWare en este canal")
@app_commands.guild_only()
@staff_only()
async def panel(interaction: discord.Interaction):
    await interaction.response.send_message("✅ Panel publicado.", ephemeral=True)
    await views.send(interaction.channel, views.PanelView())


@bot.tree.command(name="ticket_panel", description="Publica el panel de tickets (Comprar / Soporte / HWID)")
@app_commands.guild_only()
@staff_only()
async def ticket_panel(interaction: discord.Interaction):
    await interaction.response.send_message("✅ Panel de tickets publicado.", ephemeral=True)
    await views.send(interaction.channel, views.TicketPanelView())


# --------------------------------------------------------------------------- #
# Estadísticas
# --------------------------------------------------------------------------- #
@bot.tree.command(name="stats", description="Estadísticas de tickets y ventas")
@app_commands.guild_only()
@staff_only()
async def stats(interaction: discord.Interaction):
    await views.reply(interaction, views.stats_screen(db.stats()))


# --------------------------------------------------------------------------- #
# Admin: stock
# --------------------------------------------------------------------------- #
async def producto_autocomplete(interaction: discord.Interaction, current: str):
    out = []
    for p in db.todos_los_productos():
        if current.lower() in p["nombre"].lower():
            out.append(app_commands.Choice(
                name=f"{p['nombre']} ({p['categoria']}) — stock {p['stock']}"[:100], value=p["id"]))
    return out[:25]


@bot.tree.command(name="buscar", description="Buscá un producto por nombre")
@app_commands.describe(producto="Nombre del producto")
@app_commands.autocomplete(producto=producto_autocomplete)
@app_commands.guild_only()
async def buscar(interaction: discord.Interaction, producto: str):
    if not db.get_producto(producto):
        await interaction.response.send_message(view=views.aviso("No encontré ese producto."), ephemeral=True)
        return
    await views.reply(interaction, views.product_screen(producto))


async def plan_autocomplete(interaction: discord.Interaction, current: str):
    p = db.get_producto(getattr(interaction.namespace, "producto", None))
    return [app_commands.Choice(name=f"{pl['nombre']} — ${pl['precio']}"[:100], value=pl["nombre"])
            for pl in (p["planes"] if p else []) if current.lower() in pl["nombre"].lower()][:25]


@bot.tree.command(name="admin_precio", description="Cambiar el precio (USD) de un plan")
@app_commands.describe(producto="Producto", plan="Plan", precio="Nuevo precio en USD")
@app_commands.autocomplete(producto=producto_autocomplete, plan=plan_autocomplete)
@app_commands.guild_only()
@staff_only()
async def admin_precio(interaction: discord.Interaction, producto: str, plan: str,
                       precio: app_commands.Range[float, 0, 100000]):
    antes = db.set_precio(producto, plan, precio)
    if antes is None:
        await interaction.response.send_message(view=views.aviso("Producto o plan no encontrado."), ephemeral=True)
        return
    await interaction.response.send_message(view=views.aviso(
        f"✅ {producto} · {plan}: ${antes} → **${precio}** ({views.ars(precio)})", ok=True), ephemeral=True)
    await views.log(interaction.guild, "💲 Precio editado", [
        ("Producto", producto), ("Plan", plan), ("Antes", f"${antes}"), ("Ahora", f"${precio}"),
        ("Staff", interaction.user.mention)])


@bot.tree.command(name="admin_stock", description="Ver o editar el stock de los productos")
@app_commands.describe(producto="Producto (vacío = ver todo)", cantidad="Nuevo stock (vacío = solo ver)")
@app_commands.autocomplete(producto=producto_autocomplete)
@app_commands.guild_only()
@staff_only()
async def admin_stock(interaction: discord.Interaction, producto: Optional[str] = None,
                      cantidad: Optional[app_commands.Range[int, 0, 100000]] = None):
    if producto and cantidad is not None:
        p = db.get_producto(producto)
        if not p:
            await interaction.response.send_message("❌ Producto no encontrado.", ephemeral=True)
            return
        anterior = p["stock"]
        db.set_stock(producto, cantidad)
        await interaction.response.send_message(
            f"✅ **{p['nombre']}**: stock {anterior} → **{cantidad}**", ephemeral=True)
        await views.log(interaction.guild, "📦 Stock editado", [
            ("Producto", p["nombre"]), ("Antes", anterior), ("Ahora", cantidad), ("Staff", interaction.user.mention)])
        return

    prods = [db.get_producto(producto)] if producto else db.todos_los_productos()
    prods = [p for p in prods if p]
    lines = [f"{'🟢' if p['stock'] > 0 else '🔴'} **{p['nombre']}** ({p['categoria']}) — `{p['stock']}`"
             for p in prods]
    await interaction.response.send_message(
        view=views.texto_screen("📦 Stock", "\n\n".join(lines) or "Sin productos."), ephemeral=True)


# --------------------------------------------------------------------------- #
# Admin: licencias / keys
# --------------------------------------------------------------------------- #
DURACIONES = {"1 día": 1, "1 semana": 7, "1 mes": 30, "3 meses": 90, "1 año": 365}


@bot.tree.command(name="entregar_key", description="Genera y entrega una key de licencia a un cliente")
@app_commands.describe(usuario="Cliente que recibe la key", producto="Producto licenciado",
                       duracion="Duración de la licencia",
                       ticket="Canal del ticket (opcional si el comando se usa dentro del ticket)")
@app_commands.choices(duracion=[app_commands.Choice(name=n, value=n) for n in DURACIONES])
@app_commands.guild_only()
@staff_only()
async def entregar_key(interaction: discord.Interaction, usuario: discord.User, producto: str,
                       duracion: app_commands.Choice[str], ticket: Optional[discord.TextChannel] = None):
    producto = producto.strip()
    if not producto:
        await interaction.response.send_message("❌ El producto no puede estar vacío.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    # Ticket donde publicar la key: el indicado, el actual (si es del cliente) o el abierto del cliente.
    canal = ticket
    if canal is None and isinstance(interaction.channel, discord.TextChannel):
        t_actual = db.get_ticket(interaction.channel.id)
        if t_actual and t_actual["user_id"] == usuario.id and t_actual["estado"] == "open":
            canal = interaction.channel
    if canal is None:
        t_usuario = db.ticket_abierto_de_usuario(usuario.id)
        encontrado = interaction.guild.get_channel(t_usuario["channel_id"]) if t_usuario else None
        canal = encontrado if isinstance(encontrado, discord.TextChannel) else None

    expira = datetime.now(timezone.utc) + timedelta(days=DURACIONES[duracion.value])
    expira_iso = expira.isoformat(timespec="seconds")
    key = db.entregar_licencia(producto=producto, user_id=usuario.id, duracion=duracion.value,
                               expira=expira_iso, staff_id=interaction.user.id,
                               ticket_id=canal.id if canal else None)

    tarjeta = views.card(
        views.head(f"🔑 {views.neg('TU LICENCIA')}", f"{producto}  ·  {duracion.value}", views.img("logo")),
        views.gap(),
        views.T(f"### 🔑 {views.neg('KEY')}\n||{key}||"),
        views.T(f"**Producto** ❯ {producto}\n**Duración** ❯ {duracion.value}\n"
                f"**Vence** ❯ <t:{int(expira.timestamp())}:F>"),
        views.footer(), color=views.VERDE)

    entrega_ticket = False
    if canal is not None:
        try:
            await views.send(canal, views.Screen(views.T(usuario.mention), tarjeta, timeout=None))
            entrega_ticket = True
            db.update_ticket(canal.id, entregado=True, entregado_por=interaction.user.id,
                             entregado_en=int(time.time()))
        except discord.HTTPException:
            logging.warning("No pude publicar la key en el ticket %s", canal.id)

    dm_ok = True
    try:
        await usuario.send(embed=views.make_embed(
            "🔑 Tu key de GhostWare",
            f"**Producto:** {producto}\n**Duración:** {duracion.value}\n"
            f"**Vence:** <t:{int(expira.timestamp())}:F>\n\n||{key}||", views.VERDE))
    except (discord.Forbidden, discord.HTTPException):
        dm_ok = False

    if not license_api.configurado():
        sync = "⚠️ Servidor de licencias sin configurar (`licencias.api_url` en config.json)."
    else:
        try:
            await license_api.registrar(key=key, producto=producto, user_id=usuario.id, expira=expira_iso)
        except license_api.LicenseAPIError as exc:
            sync = (f"⚠️ No se pudo registrar en el servidor de licencias: {exc}\n"
                    "Queda en cola y se reintenta cada 5 minutos.")
        else:
            db.marcar_sincronizada(key)
            sync = "✅ Registrada en el servidor de licencias."

    resumen = [
        f"🔑 Key `{key}` entregada a {usuario.mention} · **{producto}** · {duracion.value}.",
        sync,
        "📩 DM enviado." if dm_ok else "⚠️ No se pudo enviar el DM (DMs cerrados).",
        f"🎫 Publicada en {canal.mention}." if entrega_ticket else "⚠️ No se publicó en un ticket.",
    ]
    await interaction.followup.send("\n".join(resumen), ephemeral=True)


@bot.tree.command(name="hwid_reset", description="Libera el HWID de una key para que el cliente pueda reactivarla")
@app_commands.describe(key="Key del cliente", usuario="Opcional: resetea todas las keys de ese usuario")
@app_commands.guild_only()
@staff_only()
async def hwid_reset(interaction: discord.Interaction, key: Optional[str] = None,
                     usuario: Optional[discord.User] = None):
    if not key and usuario is None:
        await interaction.response.send_message("❌ Indicá una key o un usuario.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    try:
        cantidad = await license_api.reset_hwid(
            key=(key or "").strip().upper() or None,
            user_id=usuario.id if usuario else None,
        )
    except license_api.LicenseAPIError as exc:
        await interaction.followup.send(f"⚠️ No se pudo resetear el HWID: {exc}", ephemeral=True)
        return

    await interaction.followup.send(f"✅ HWID reseteado en {cantidad} key(s).", ephemeral=True)


@bot.tree.command(name="stock", description="Keys disponibles y entregadas por producto")
@app_commands.guild_only()
@staff_only()
async def stock(interaction: discord.Interaction):
    por_producto, ultimas = db.resumen_licencias()
    lineas = [f"**{prod}** · disponibles: `{r['disponibles']}` · entregadas: `{r['entregadas']}` · total: `{r['total']}`"
              for prod, r in por_producto.items()]
    cuerpo = "\n\n".join(lineas) or "Todavía no hay keys cargadas. Usá `/agregar_stock` para precargar."
    if ultimas:
        cuerpo += "\n\n### Últimas entregas\n" + "\n".join(
            f"`{u['key']}` · <@{u['user_id']}> · vence {(u.get('expira') or '—')[:10]}" for u in ultimas)
    await interaction.response.send_message(
        view=views.texto_screen("🔑 Stock de licencias", cuerpo), ephemeral=True)


@bot.tree.command(name="agregar_stock", description="Precarga keys en stock para un producto")
@app_commands.describe(producto="Producto", cantidad="Cuántas keys generar (1-50)")
@app_commands.guild_only()
@staff_only()
async def agregar_stock(interaction: discord.Interaction, producto: str,
                        cantidad: app_commands.Range[int, 1, 50]):
    producto = producto.strip()
    if not producto:
        await interaction.response.send_message("❌ El producto no puede estar vacío.", ephemeral=True)
        return
    keys = db.agregar_stock(producto, cantidad)
    await interaction.response.send_message(view=views.texto_screen(
        "🔑 Stock agregado", f"{len(keys)} keys para **{producto}**:\n```\n" + "\n".join(keys) + "\n```"),
        ephemeral=True)
    await views.log(interaction.guild, "🔑 Stock de keys agregado", [
        ("Producto", producto), ("Cantidad", len(keys)), ("Staff", interaction.user.mention)])


# --------------------------------------------------------------------------- #
# Admin: cupones
# --------------------------------------------------------------------------- #
@bot.tree.command(name="admin_cupon", description="Crear, borrar o listar cupones")
@app_commands.describe(accion="Qué querés hacer", codigo="Código del cupón (ej: GHOST10)",
                       porcentaje="Descuento en % (solo para crear)")
@app_commands.choices(accion=[
    app_commands.Choice(name="crear", value="crear"),
    app_commands.Choice(name="borrar", value="borrar"),
    app_commands.Choice(name="listar", value="listar"),
])
@app_commands.guild_only()
@staff_only()
async def admin_cupon(interaction: discord.Interaction, accion: app_commands.Choice[str],
                      codigo: Optional[str] = None,
                      porcentaje: Optional[app_commands.Range[int, 1, 100]] = None):
    a = accion.value
    if a == "listar":
        cup = db.listar_cupones()
        txt = "\n\n".join(f"🎟️ `{c}` — **{d['porcentaje']}%**" for c, d in cup.items()) or "No hay cupones."
        await interaction.response.send_message(view=views.texto_screen("🎟️ Cupones", txt), ephemeral=True)
    elif a == "crear":
        if not codigo or porcentaje is None:
            await interaction.response.send_message("Para crear necesito `codigo` y `porcentaje`.", ephemeral=True)
            return
        db.crear_cupon(codigo, porcentaje)
        await interaction.response.send_message(f"✅ Cupón `{codigo.upper()}` creado ({porcentaje}%).", ephemeral=True)
        await views.log(interaction.guild, "🎟️ Cupón creado", [
            ("Código", codigo.upper()), ("Descuento", f"{porcentaje}%"), ("Staff", interaction.user.mention)])
    else:
        if not codigo:
            await interaction.response.send_message("Indicá el `codigo` a borrar.", ephemeral=True)
            return
        ok = db.borrar_cupon(codigo)
        await interaction.response.send_message(
            f"🗑️ Cupón `{codigo.upper()}` borrado." if ok else "❌ Ese cupón no existe.", ephemeral=True)
        if ok:
            await views.log(interaction.guild, "🎟️ Cupón borrado", [
                ("Código", codigo.upper()), ("Staff", interaction.user.mention)])


# --------------------------------------------------------------------------- #
# Admin: imágenes (links)
# --------------------------------------------------------------------------- #
DESTINOS = [
    ("Logo (miniatura lateral)", "logo"),
    ("Icono del footer", "footer_icon"),
    ("Banner del panel de compras", "banner_panel"),
    ("Banner del catálogo", "banner_catalogo"),
    ("Banner del carrito", "banner_carrito"),
    ("Banner del pago", "banner_pago"),
    ("Banner del ticket", "banner_ticket"),
    ("Banner del panel de tickets", "banner_tickets"),
    ("Banner de compra exitosa", "banner_exito"),
    ("Producto · banner", "p_imagen"),
    ("Producto · miniatura lateral", "p_thumbnail"),
    ("Producto · agregar a galería", "p_galeria_add"),
    ("Producto · vaciar galería", "p_galeria_clear"),
    ("Categoría · banner", "c_imagen"),
    ("Categoría · miniatura lateral", "c_thumbnail"),
    ("Método de pago · imagen lateral", "pago_imagen"),
]


async def categoria_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=c, value=c) for c in db.categorias()
            if current.lower() in c.lower()][:25]


@bot.tree.command(name="admin_imagen", description="Cargar links de imágenes (logo, banners, productos, galería)")
@app_commands.describe(destino="Dónde va la imagen", url="Link directo a la imagen (https://...)",
                       producto="Solo para destinos de producto", categoria="Solo para destinos de categoría",
                       metodo="Solo para imagen de método de pago")
@app_commands.choices(
    destino=[app_commands.Choice(name=n, value=v) for n, v in DESTINOS],
    metodo=[app_commands.Choice(name="Mercado Pago", value="mp"),
            app_commands.Choice(name="Criptomonedas", value="crypto"),
            app_commands.Choice(name="PayPal", value="paypal")])
@app_commands.autocomplete(producto=producto_autocomplete, categoria=categoria_autocomplete)
@app_commands.guild_only()
@staff_only()
async def admin_imagen(interaction: discord.Interaction, destino: app_commands.Choice[str],
                       url: Optional[str] = None, producto: Optional[str] = None,
                       categoria: Optional[str] = None,
                       metodo: Optional[app_commands.Choice[str]] = None):
    d = destino.value
    limpiar = d == "p_galeria_clear"
    if not limpiar and not (url and url.startswith(("http://", "https://"))):
        await interaction.response.send_message("❌ Pasame un link directo que empiece con https://", ephemeral=True)
        return

    ok = False
    if d.startswith("p_"):
        if not producto:
            await interaction.response.send_message("❌ Elegí el `producto`.", ephemeral=True)
            return
        if d == "p_imagen":
            ok = db.set_producto_campo(producto, "imagen", url)
        elif d == "p_thumbnail":
            ok = db.set_producto_campo(producto, "thumbnail", url)
        elif d == "p_galeria_add":
            ok = db.add_galeria(producto, url)
        else:
            ok = db.set_producto_campo(producto, "galeria", [])
    elif d.startswith("c_"):
        if not categoria:
            await interaction.response.send_message("❌ Elegí la `categoria`.", ephemeral=True)
            return
        ok = db.set_categoria_campo(categoria, "imagen" if d == "c_imagen" else "thumbnail", url)
    elif d == "pago_imagen":
        if not metodo:
            await interaction.response.send_message("❌ Elegí el `metodo`.", ephemeral=True)
            return
        ok = db.set_pago_imagen(metodo.value, url)
    else:
        db.set_config_imagen(d, url)
        ok = True

    if not ok:
        await interaction.response.send_message("❌ No encontré ese producto/categoría/método.", ephemeral=True)
        return
    await interaction.response.send_message(
        view=views.texto_screen("🖼️ Imagen actualizada", f"**{destino.name}**",
                                imagen=None if limpiar else url), ephemeral=True)


@bot.tree.command(name="admin_imagen_local",
                  description="Usar las imágenes de la carpeta imagenes/ (borra los links de config.json)")
@app_commands.guild_only()
@staff_only()
async def admin_imagen_local(interaction: discord.Interaction):
    db.limpiar_imagenes_config()
    await interaction.response.send_message(
        view=views.texto_screen("🖼️ Imágenes locales activadas",
                                "Los links de `config.json` se vaciaron.\n"
                                "Ahora el bot usa los archivos de la carpeta `imagenes/`.\n"
                                "Volvé a publicar `/panel` y `/ticket_panel`."), ephemeral=True)


if __name__ == "__main__":
    try:  # .env opcional para correrlo en tu PC
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    token = os.getenv("DISCORD_TOKEN") or db.load_config().get("token", "")
    if not token or token.startswith("PONE_"):
        raise SystemExit("Falta el token: copiá config.example.json a config.json y completalo "
                         "(o usá la variable de entorno DISCORD_TOKEN).")
    bot.run(token)
