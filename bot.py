"""
bot.py — Bot de ventas y tickets de GhostWare.

Ejecutar:  python bot.py
"""
import logging
import os
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import database as db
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

    async def on_ready(self):
        logging.info("Conectado como %s (%s)", self.user, self.user.id)
        await self.change_presence(status=discord.Status.online,
                                   activity=discord.Game(name="GhostWare Store · /panel"))
        views.reprogramar_cierres(self)  # cierres automáticos pendientes tras un reinicio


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
