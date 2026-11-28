"""
views.py — Toda la interfaz del bot de GhostWare: embeds, botones, selects y modals.

Flujo de compra (todo con botones, sin comandos de texto):
  /panel  ->  Select de categorías  ->  botones de productos  ->  producto + select de plan
          ->  "Agregar al Carrito"  ->  Carrito (cupón / vaciar / seguir comprando)
          ->  "Pagar" crea el ticket privado  ->  método de pago  ->  Staff confirma pago

Las vistas del panel y del ticket son PERSISTENTES (timeout=None + custom_id fijo),
así siguen funcionando aunque reinicies el bot. Las vistas de navegación son efímeras
(solo las ve el usuario) y el carrito se guarda en data/carts.json.
"""
from __future__ import annotations

import asyncio
import io
import re
import time

import discord

import database as db

# --------------------------------------------------------------------------- #
# Estilo GhostWare
# --------------------------------------------------------------------------- #
VIOLETA = 0x8A2BE2
VERDE = 0x00FF00
ROJO = 0xFF3B3B
FOOTER = "GhostWare | Calidad Premium 24/7"

TIPOS = {
    "buy":     {"prefijo": "🛒-compra-",  "nombre": "Compra"},
    "support": {"prefijo": "🎫-soporte-", "nombre": "Soporte"},
    "hwid":    {"prefijo": "🔑-hwid-",    "nombre": "HWID Reset"},
}


def money(x) -> str:
    x = float(x)
    return f"${x:,.0f}" if x == int(x) else f"${x:,.2f}"


def _url_ok(u) -> bool:
    return isinstance(u, str) and u.startswith(("http://", "https://"))


LINEA = "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬"


def img(key: str):
    # Link de imagen en config.json -> "imagenes" (None si está vacío o no es un link)
    cfg = db.load_config()
    u = (cfg.get("imagenes") or {}).get(key)
    if not u and key == "logo":
        u = cfg.get("logo_url")
    return u if _url_ok(u) else None


def stock_txt(n: int) -> str:
    if n <= 0:
        return "🟥 **Agotado**"
    if n <= 3:
        return f"🟧 **¡Últimas {n} unidades!**"
    return f"🟩 **{n}** disponibles"


def thumb_de_lineas(lines):
    # Miniatura lateral del carrito/resumen: la del primer producto que tenga imagen
    for l in lines:
        p = db.get_producto(l["pid"])
        if p:
            u = p.get("thumbnail") or p.get("imagen")
            if _url_ok(u):
                return u
    return None


def make_embed(title, description=None, color=VIOLETA, image=None, thumbnail=None, author=True) -> discord.Embed:
    # Todos los embeds salen de acá: mismo color, autor, footer con icono y hora.
    e = discord.Embed(title=title, description=description, color=color, timestamp=discord.utils.utcnow())
    if author:
        e.set_author(name="👻 GhostWare Store", icon_url=img("logo"))
    e.set_footer(text=FOOTER, icon_url=img("footer_icon") or img("logo"))
    if _url_ok(image):
        e.set_image(url=image)
    if _url_ok(thumbnail):
        e.set_thumbnail(url=thumbnail)
    return e


def is_staff(member) -> bool:
    if not isinstance(member, discord.Member):
        return False
    if member.guild_permissions.administrator:
        return True
    rid = db.load_config().get("staff_role_id")
    return bool(rid) and any(r.id == rid for r in member.roles)


def staff_mention(guild: discord.Guild) -> str:
    role = guild.get_role(db.load_config().get("staff_role_id") or 0)
    return role.mention if role else ""


async def get_member(guild: discord.Guild, uid: int):
    m = guild.get_member(uid)
    if m:
        return m
    try:
        return await guild.fetch_member(uid)
    except discord.HTTPException:
        return None


async def log(guild, title, campos, color=VIOLETA, file=None):
    """Manda un embed al canal de logs (#logs-staff)."""
    ch = guild.get_channel(db.load_config().get("log_channel_id") or 0)
    if not ch:
        return
    e = make_embed(title, color=color)
    for nombre, valor in campos:
        e.add_field(name=nombre, value=str(valor)[:1024] or "—", inline=True)
    try:
        await ch.send(embed=e, file=file)
    except discord.HTTPException:
        pass


# --------------------------------------------------------------------------- #
# Embeds de navegación
# --------------------------------------------------------------------------- #
def panel_embed() -> discord.Embed:
    return make_embed(
        "🛒 CENTRO DE COMPRAS",
        "**Bienvenido a GhostWare.**\n"
        f"{LINEA}\n"
        "🎮 **1.** Elegí una categoría\n"
        "📦 **2.** Seleccioná tu producto y plan\n"
        "🎟️ **3.** Aplicá tu cupón y pagá\n"
        "✅ **4.** Recibí tu producto al instante\n"
        f"{LINEA}\n"
        "💳 Mercado Pago · Cripto · PayPal\n"
        "⚡ Entrega rápida · 🛡️ Atención del Staff · 🕒 24/7",
        VIOLETA, image=img("banner_panel"), thumbnail=img("logo"))


def menu_embed() -> discord.Embed:
    return make_embed("🛒 CATÁLOGO", f"Elegí una categoría para ver los productos.\n{LINEA}",
                      VIOLETA, image=img("banner_catalogo"), thumbnail=img("logo"))


def catalog_embed(cat: str) -> discord.Embed:
    info = db.categorias().get(cat, {})
    lines = []
    for p in db.productos_de(cat):
        et = f"  {p['etiqueta']}" if p.get("etiqueta") else ""
        if p["stock"] <= 0:
            lines.append(f"🔴 ~~{p['nombre']}~~ ・ **Agotado**")
        else:
            lines.append(f"🟢 **{p['nombre']}** ・ desde `{money(db.precio_minimo(p))}`{et}")
    cuerpo = "\n".join(lines) or "Todavía no hay productos en esta categoría."
    desc = f"{info.get('descripcion', '')}\n{LINEA}\n{cuerpo}\n{LINEA}\n*Elegí un producto con los botones.*"
    return make_embed(f"{info.get('emoji', '🎮')} {cat.upper()}", desc, VIOLETA,
                      image=info.get("imagen") or img("banner_catalogo"),
                      thumbnail=info.get("thumbnail") or img("logo"))


def product_embeds(p: dict) -> list:
    # Embed principal + hasta 3 imágenes extra. Los embeds que comparten la misma "url"
    # se muestran juntos como una GALERÍA en cuadrícula (imagen + galeria, máx. 4).
    et = f"  ・  {p['etiqueta']}" if p.get("etiqueta") else ""
    desc = p.get("descripcion", "")
    feats = [f for f in (p.get("caracteristicas") or []) if f]
    if feats:
        desc += "\n\n" + "\n".join(f"✦ {f}" for f in feats)
    imgs = [u for u in ([p.get("imagen")] + list(p.get("galeria") or [])) if _url_ok(u)][:4]

    e = make_embed(f"📦 {p['nombre']}{et}", desc, VIOLETA,
                   image=imgs[0] if imgs else None, thumbnail=p.get("thumbnail"))
    planes = "\n".join(f"`{pl['nombre']:<10}` **{money(pl['precio'])}**" for pl in p["planes"])
    e.add_field(name="💎 Planes", value=planes, inline=True)
    e.add_field(name="📊 Stock", value=stock_txt(p["stock"]), inline=True)
    e.add_field(name="📂 Categoría", value=p["categoria"], inline=True)

    embeds = [e]
    if len(imgs) > 1:
        web = db.load_config().get("web_url") or "https://discord.com"
        e.url = web
        for u in imgs[1:]:
            x = discord.Embed(url=web)
            x.set_image(url=u)
            embeds.append(x)
    return embeds


def cart_embed(uid: int) -> discord.Embed:
    c = db.calcular(uid)
    if not c["lines"]:
        return make_embed("🛒 CARRITO DE COMPRAS", f"Tu carrito está vacío.\n{LINEA}", VERDE,
                          image=img("banner_carrito"), thumbnail=img("logo"))
    lines = [
        f"▫️ **{l['cantidad']}x** {l['nombre']} · {l['plan']} — `{money(l['precio'])}` c/u"
        for l in c["lines"]
    ]
    e = make_embed("🛒 CARRITO DE COMPRAS", "\n".join(lines) + f"\n{LINEA}", VERDE,
                   image=img("banner_carrito"), thumbnail=thumb_de_lineas(c["lines"]) or img("logo"))
    e.add_field(name="Subtotal", value=money(c["subtotal"]), inline=True)
    if c["cupon"]:
        e.add_field(name=f"🎟️ Cupón {c['cupon']}", value=f"-{c['porcentaje']}% (-{money(c['descuento'])})", inline=True)
    e.add_field(name="💰 VALOR TOTAL", value=f"## {money(c['total'])}", inline=False)
    return e


# --------------------------------------------------------------------------- #
# Navegación: categorías -> productos -> producto -> carrito
# --------------------------------------------------------------------------- #
class CategorySelect(discord.ui.Select):
    """Select de categorías. persistent=True es el del panel público (/panel)."""

    def __init__(self, persistent: bool = False):
        options = [
            discord.SelectOption(label=name, emoji=info.get("emoji"),
                                 description=info.get("descripcion", "")[:100] or None)
            for name, info in db.categorias().items()
        ][:25]
        kwargs = {"custom_id": "gw:panel:cat"} if persistent else {}
        super().__init__(placeholder="🎮 Elegí una categoría...", options=options, **kwargs)
        self.persistent = persistent

    async def callback(self, interaction: discord.Interaction):
        cat = self.values[0]
        db.set_estado(interaction.user.id, "menu")
        emb, view = catalog_embed(cat), CatalogView(interaction.user.id, cat)
        if self.persistent:
            # Panel público: la navegación se abre en un mensaje privado (efímero)
            await interaction.response.send_message(embed=emb, view=view, ephemeral=True)
            try:  # resetea el select del panel para poder elegir la misma categoría otra vez
                await interaction.message.edit(view=PanelView())
            except discord.HTTPException:
                pass
        else:
            await interaction.response.edit_message(embed=emb, view=view)


class CategoryMenuView(discord.ui.View):
    def __init__(self, uid: int):
        super().__init__(timeout=900)
        self.add_item(CategorySelect(persistent=False))

    @discord.ui.button(label="Ver carrito", emoji="🛒", style=discord.ButtonStyle.secondary, row=1)
    async def ver_carrito(self, interaction: discord.Interaction, button: discord.ui.Button):
        await mostrar_carrito(interaction)


async def mostrar_carrito(interaction: discord.Interaction, nuevo: bool = False):
    uid = interaction.user.id
    db.set_estado(uid, "carrito")
    emb, view = cart_embed(uid), CartView(uid)
    if nuevo:
        await interaction.response.send_message(embed=emb, view=view, ephemeral=True)
    else:
        await interaction.response.edit_message(embed=emb, view=view)


class ProductButton(discord.ui.Button):
    def __init__(self, p: dict):
        agotado = p["stock"] <= 0
        label = f"{p['nombre']} - Agotado" if agotado else f"{p['nombre']} - {money(db.precio_minimo(p))}"
        super().__init__(label=label[:80],
                         style=discord.ButtonStyle.secondary if agotado else discord.ButtonStyle.primary,
                         disabled=agotado)
        self.pid = p["id"]

    async def callback(self, interaction: discord.Interaction):
        p = db.get_producto(self.pid)
        if not p or p["stock"] <= 0:
            await interaction.response.send_message("❌ Producto agotado.", ephemeral=True)
            return
        db.set_estado(interaction.user.id, "producto")
        await interaction.response.edit_message(embeds=product_embeds(p),
                                                view=ProductView(interaction.user.id, p["id"]))


class CatalogView(discord.ui.View):
    """Un botón por producto (máx. 20). Agotados: gris y deshabilitado."""

    def __init__(self, uid: int, cat: str):
        super().__init__(timeout=900)
        for p in db.productos_de(cat)[:20]:
            self.add_item(ProductButton(p))

    @discord.ui.button(label="Volver", emoji="⬅️", style=discord.ButtonStyle.secondary, row=4)
    async def volver(self, interaction: discord.Interaction, button: discord.ui.Button):
        db.set_estado(interaction.user.id, "menu")
        await interaction.response.edit_message(embed=menu_embed(), view=CategoryMenuView(interaction.user.id))

    @discord.ui.button(label="Ver carrito", emoji="🛒", style=discord.ButtonStyle.secondary, row=4)
    async def ver_carrito(self, interaction: discord.Interaction, button: discord.ui.Button):
        await mostrar_carrito(interaction)


class PlanSelect(discord.ui.Select):
    def __init__(self, p: dict):
        options = [
            discord.SelectOption(label=f"{pl['nombre']} - {money(pl['precio'])}", value=str(i), default=(i == 0))
            for i, pl in enumerate(p["planes"][:25])
        ]
        super().__init__(placeholder="⏱️ Elegí tu plan...", options=options)

    async def callback(self, interaction: discord.Interaction):
        self.view.plan_idx = int(self.values[0])
        for opt in self.options:
            opt.default = opt.value == self.values[0]
        await interaction.response.edit_message(view=self.view)


class ProductView(discord.ui.View):
    def __init__(self, uid: int, pid: str):
        super().__init__(timeout=900)
        self.pid, self.plan_idx = pid, 0
        self.add_item(PlanSelect(db.get_producto(pid)))

    @discord.ui.button(label="Agregar al Carrito", emoji="🛒", style=discord.ButtonStyle.success, row=1)
    async def agregar(self, interaction: discord.Interaction, button: discord.ui.Button):
        p = db.get_producto(self.pid)
        if not p or p["stock"] <= 0:
            await interaction.response.send_message("❌ Producto agotado.", ephemeral=True)
            return
        plan = p["planes"][self.plan_idx]
        db.add_to_cart(interaction.user.id, p["id"], plan["nombre"])
        emb = make_embed("✅ Producto añadido al carrito",
                         f"**{p['nombre']} · {plan['nombre']}** ({money(plan['precio'])}) se agregó.\n\n"
                         "¿Querés agregar otro o finalizar?", VERDE)
        await interaction.response.edit_message(embed=emb, view=AfterAddView())

    @discord.ui.button(label="Volver al Catálogo", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def volver(self, interaction: discord.Interaction, button: discord.ui.Button):
        p = db.get_producto(self.pid)
        db.set_estado(interaction.user.id, "menu")
        await interaction.response.edit_message(embed=catalog_embed(p["categoria"]),
                                                view=CatalogView(interaction.user.id, p["categoria"]))


class AfterAddView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=900)

    @discord.ui.button(label="Finalizar compra", emoji="🛒", style=discord.ButtonStyle.success)
    async def finalizar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await mostrar_carrito(interaction)

    @discord.ui.button(label="Agregar otro", emoji="➕", style=discord.ButtonStyle.primary)
    async def otro(self, interaction: discord.Interaction, button: discord.ui.Button):
        db.set_estado(interaction.user.id, "menu")
        await interaction.response.edit_message(embed=menu_embed(), view=CategoryMenuView(interaction.user.id))


class CouponModal(discord.ui.Modal, title="🎟️ Ingresar cupón"):
    codigo = discord.ui.TextInput(label="Código de cupón", placeholder="Ej: GHOST10", max_length=32)

    async def on_submit(self, interaction: discord.Interaction):
        code = self.codigo.value.strip().upper()
        if not db.get_cupon(code):
            await interaction.response.send_message("❌ Ese cupón no existe o ya no es válido.", ephemeral=True)
            return
        db.set_cupon(interaction.user.id, code)
        await interaction.response.edit_message(embed=cart_embed(interaction.user.id),
                                                view=CartView(interaction.user.id))


class CartView(discord.ui.View):
    def __init__(self, uid: int):
        super().__init__(timeout=900)
        vacio = not db.get_cart(uid)["items"]
        self.pagar.disabled = vacio
        self.cupon.disabled = vacio
        self.vaciar.disabled = vacio

    @discord.ui.button(label="Pagar", emoji="💳", style=discord.ButtonStyle.success, row=0)
    async def pagar(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        c = db.calcular(uid)
        if not c["lines"]:
            await interaction.response.send_message("Tu carrito está vacío.", ephemeral=True)
            return
        # Verificar stock antes de abrir ticket
        for l in c["lines"]:
            p = db.get_producto(l["pid"])
            if not p or p["stock"] < l["cantidad"]:
                await interaction.response.send_message(
                    f"❌ **{l['nombre']}** no tiene stock suficiente. Ajustá tu carrito.", ephemeral=True)
                return

        await interaction.response.defer()
        res = await _crear(interaction, "buy")
        if res is None:
            return
        canal, ticket, creado = res
        if creado:
            db.update_ticket(canal.id, items=c["lines"], subtotal=c["subtotal"], cupon=c["cupon"],
                             porcentaje=c["porcentaje"], total=c["total"])
            db.set_estado(uid, "pago")
            await enviar_intro(canal, interaction.user, db.get_ticket(canal.id))
            await enviar_resumen_compra(canal, c)
        await interaction.edit_original_response(
            embed=make_embed("✅ Ticket de compra listo" if creado else "🎫 Ya tenés un ticket de compra abierto",
                             f"Seguí el pago desde {canal.mention}.", VERDE),
            view=link_view(canal.jump_url, "Ir a mi ticket"))

    @discord.ui.button(label="Seguir Comprando", emoji="🛍️", style=discord.ButtonStyle.primary, row=0)
    async def seguir(self, interaction: discord.Interaction, button: discord.ui.Button):
        db.set_estado(interaction.user.id, "menu")
        await interaction.response.edit_message(embed=menu_embed(), view=CategoryMenuView(interaction.user.id))

    @discord.ui.button(label="Ingresar Cupón", emoji="🎟️", style=discord.ButtonStyle.secondary, row=1)
    async def cupon(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CouponModal())

    @discord.ui.button(label="Vaciar Carrito", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def vaciar(self, interaction: discord.Interaction, button: discord.ui.Button):
        db.clear_cart(interaction.user.id)
        await interaction.response.edit_message(embed=cart_embed(interaction.user.id),
                                                view=CartView(interaction.user.id))


def link_view(url: str, label: str) -> discord.ui.View:
    v = discord.ui.View()
    v.add_item(discord.ui.Button(label=label, style=discord.ButtonStyle.link, url=url))
    return v


# --------------------------------------------------------------------------- #
# Panel público (persistente)
# --------------------------------------------------------------------------- #
class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(CategorySelect(persistent=True))

    @discord.ui.button(label="Mi carrito", emoji="🛒", style=discord.ButtonStyle.primary,
                       custom_id="gw:panel:cart")
    async def carrito(self, interaction: discord.Interaction, button: discord.ui.Button):
        await mostrar_carrito(interaction, nuevo=True)


# --------------------------------------------------------------------------- #
# Panel de tickets (Comprar / Soporte / HWID Reset) — persistente
# --------------------------------------------------------------------------- #
def ticket_panel_embed() -> discord.Embed:
    return make_embed(
        "🎫 CENTRO DE TICKETS",
        "**Antes de abrir un ticket**\n"
        "• Asegurate de tener la última versión antes de reportar un error\n"
        "• Elegí la categoría correcta para tu consulta\n"
        "• Describí tu problema en detalle\n"
        "• Tené paciencia mientras nuestro equipo revisa tu ticket\n"
        f"{LINEA}\n"
        "🛒 **Comprar** — Productos, precios, stock o métodos de pago.\n"
        "🎧 **Soporte** — Instalación o cualquier consulta general.\n"
        "🔑 **HWID Reset** — Problemas con tu hardware o reseteo.\n"
        f"{LINEA}\n"
        "🕒 Tiempo promedio de respuesta: menos de 24 horas.",
        VIOLETA, image=img("banner_tickets") or img("banner_panel"), thumbnail=img("logo"))


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Comprar | Buy", emoji="🛒", style=discord.ButtonStyle.success, custom_id="gw:tp:buy")
    async def comprar(self, interaction: discord.Interaction, button: discord.ui.Button):
        db.set_estado(interaction.user.id, "menu")
        await interaction.response.send_message(embed=menu_embed(),
                                                view=CategoryMenuView(interaction.user.id), ephemeral=True)

    @discord.ui.button(label="Soporte | Support", emoji="🎧", style=discord.ButtonStyle.primary, custom_id="gw:tp:support")
    async def soporte(self, interaction: discord.Interaction, button: discord.ui.Button):
        tut = db.load_config().get("tutorials_channel_id")
        canal = f"<#{tut}>" if tut else "el canal de tutoriales"
        emb = make_embed("📘 Centro de Soporte — Antes de abrir tu ticket",
                         f"Revisá primero {canal}: la mayoría de los problemas ya tienen solución documentada.\n\n"
                         "Si ya lo revisaste y igual necesitás ayuda, hacé clic en **Abrir Ticket Igualmente**.")
        await interaction.response.send_message(embed=emb, view=SupportConfirmView(), ephemeral=True)

    @discord.ui.button(label="HWID Reset", emoji="🔑", style=discord.ButtonStyle.secondary, custom_id="gw:tp:hwid")
    async def hwid(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(HwidModal())


class SupportConfirmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    @discord.ui.button(label="Abrir Ticket Igualmente", emoji="🎫", style=discord.ButtonStyle.success)
    async def abrir(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SupportModal())


class SupportModal(discord.ui.Modal, title="Nuevo Ticket de Soporte"):
    producto = discord.ui.TextInput(label="Producto afectado", placeholder="Ej: Nixware", max_length=100)
    descripcion = discord.ui.TextInput(label="Descripción del problema", style=discord.TextStyle.paragraph,
                                       placeholder="Qué hiciste, qué esperabas, qué pasó.", max_length=1000)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await _abrir_simple(interaction, "support",
                            [("📦 Producto", self.producto.value), ("📝 Descripción", self.descripcion.value)],
                            "Adjuntá capturas o videos del problema en este canal.")


class HwidModal(discord.ui.Modal, title="Solicitud de HWID Reset"):
    usuario = discord.ui.TextInput(label="Usuario o Key del producto", placeholder="Ej: user#1234 o tu key", max_length=100)
    motivo = discord.ui.TextInput(label="Motivo del reset", style=discord.TextStyle.paragraph,
                                  placeholder="Formateo, cambio de hardware, error de HWID...", max_length=1000)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await _abrir_simple(interaction, "hwid",
                            [("👤 Usuario / Key", self.usuario.value), ("📝 Motivo", self.motivo.value)],
                            "📎 **Subí acá una foto del comprobante de pago** (transferencia, ticket de compra, etc.).")


async def _abrir_simple(interaction, tipo, campos, nota):
    res = await _crear(interaction, tipo)
    if res is None:
        return
    canal, ticket, creado = res
    if not creado:
        await interaction.followup.send(f"Ya tenés un ticket abierto: {canal.mention}", ephemeral=True)
        return
    await enviar_intro(canal, interaction.user, ticket)
    e = make_embed(f"📋 Datos de tu solicitud ({TIPOS[tipo]['nombre']})", nota, VIOLETA)
    for n, v in campos:
        e.add_field(name=n, value=v, inline=False)
    await canal.send(embed=e)
    await interaction.followup.send(f"✅ Ticket creado: {canal.mention}", ephemeral=True)


# --------------------------------------------------------------------------- #
# Creación de tickets
# --------------------------------------------------------------------------- #
def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "", name.lower()) or "usuario"


async def crear_canal_ticket(guild: discord.Guild, user: discord.Member, tipo: str):
    """Devuelve (canal, ticket, creado). Un ticket abierto por tipo y usuario."""
    existente = db.ticket_abierto_de(user.id, tipo)
    if existente:
        ch = guild.get_channel(existente["channel_id"])
        if ch:
            return ch, existente, False
        db.update_ticket(existente["channel_id"], estado="closed")  # canal borrado a mano

    cfg = db.load_config()
    perm_user = discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True,
                                            read_message_history=True, embed_links=True)
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user: perm_user,
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True,
                                              manage_messages=True, embed_links=True, attach_files=True,
                                              read_message_history=True),
    }
    staff_role = guild.get_role(cfg.get("staff_role_id") or 0)
    if staff_role:
        overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                             attach_files=True, read_message_history=True,
                                                             manage_messages=True)
    category = guild.get_channel(cfg.get("ticket_category_id") or 0)
    canal = await guild.create_text_channel(
        name=f"{TIPOS[tipo]['prefijo']}{_slug(user.name)}",
        category=category if isinstance(category, discord.CategoryChannel) else None,
        overwrites=overwrites, topic=f"Ticket de {user} ({user.id})",
        reason=f"Ticket {tipo} de {user}")
    return canal, db.crear_ticket(canal.id, user.id, tipo), True


async def _crear(interaction: discord.Interaction, tipo: str):
    try:
        return await crear_canal_ticket(interaction.guild, interaction.user, tipo)
    except discord.HTTPException:
        await interaction.followup.send(
            "❌ No pude crear el ticket. Avisale a un admin (revisar permisos del bot y la categoría).",
            ephemeral=True)
        return None


async def enviar_intro(canal: discord.TextChannel, user: discord.Member, ticket: dict):
    """Mensaje de bienvenida + botones de control + DM + log."""
    guild = canal.guild
    e = make_embed(f"🎫 Ticket #{ticket['numero']:04d}",
                   f"Bienvenido/a {user.mention} 👋\n\nNuestro equipo te atenderá lo antes posible. "
                   "Describí tu consulta con el mayor detalle posible.", VIOLETA,
                   image=img("banner_ticket"), thumbnail=img("logo"))
    e.add_field(name="📂 Categoría", value=TIPOS[ticket["tipo"]]["nombre"])
    e.add_field(name="🕒 Abierto", value=f"<t:{ticket['creado']}:R>")
    e.add_field(name="👤 Usuario", value=user.mention)
    await canal.send(content=f"{user.mention} {staff_mention(guild)}", embed=e, view=TicketControlView())

    # DM con el link al ticket
    try:
        await user.send(embed=make_embed("🎫 Tu ticket fue creado",
                                         f"Podés ir a tu ticket desde acá: {canal.jump_url}", VERDE),
                        view=link_view(canal.jump_url, "Abrir ticket"))
    except (discord.Forbidden, discord.HTTPException):
        pass  # tiene los DMs cerrados

    await log(guild, "🎫 Ticket abierto", [
        ("Usuario", user.mention), ("Tipo", TIPOS[ticket["tipo"]]["nombre"]),
        ("Canal", canal.mention), ("Número", f"#{ticket['numero']:04d}")], VERDE)


async def enviar_resumen_compra(canal: discord.TextChannel, c: dict):
    lines = [f"**{l['cantidad']}x** {l['nombre']} · {l['plan']} — {money(l['precio'])} c/u" for l in c["lines"]]
    e = make_embed("🧾 RESUMEN DE TU COMPRA", "\n".join(lines) + f"\n{LINEA}", VERDE,
                   thumbnail=thumb_de_lineas(c["lines"]))
    e.add_field(name="Subtotal", value=money(c["subtotal"]))
    if c["cupon"]:
        e.add_field(name=f"🎟️ Cupón {c['cupon']}", value=f"-{c['porcentaje']}%")
    e.add_field(name="💰 Total a pagar", value=f"**{money(c['total'])}**", inline=False)
    await canal.send(embed=e)
    await canal.send(embed=make_embed("💳 Método de pago",
                                      "Elegí cómo querés pagar. Te voy a mostrar los datos para transferir."),
                     view=PaymentView())


# --------------------------------------------------------------------------- #
# Pagos (persistente)
# --------------------------------------------------------------------------- #
class CopyButton(discord.ui.Button):
    def __init__(self, label: str, valor: str):
        super().__init__(label=f"Copiar {label}"[:80], emoji="📋", style=discord.ButtonStyle.primary)
        self.valor = valor

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(self.valor, ephemeral=True)  # texto plano: fácil de copiar


class CopyView(discord.ui.View):
    def __init__(self, datos: list):
        super().__init__(timeout=None)
        for d in datos[:5]:
            self.add_item(CopyButton(d["label"], d["valor"]))


async def _elegir_pago(interaction: discord.Interaction, key: str):
    canal = interaction.channel
    t = db.get_ticket(canal.id)
    if not t or t["tipo"] != "buy":
        await interaction.response.send_message("Esto solo funciona en un ticket de compra.", ephemeral=True)
        return
    if interaction.user.id != t["user_id"] and not is_staff(interaction.user):
        await interaction.response.send_message("Este ticket no es tuyo.", ephemeral=True)
        return
    if t.get("pagado"):
        await interaction.response.send_message("Esta compra ya fue confirmada ✅", ephemeral=True)
        return
    pago = db.load_config().get("pagos", {}).get(key)
    if not pago:
        await interaction.response.send_message("Ese método no está configurado.", ephemeral=True)
        return

    primera_vez = not t.get("metodo")
    db.update_ticket(canal.id, metodo=pago["nombre"])
    db.set_estado(t["user_id"], "pago")

    e = make_embed(f"{pago.get('emoji', '💳')} {pago['nombre'].upper()}",
                   f"**Total a pagar: {money(t['total'])}**\n{LINEA}", VERDE,
                   image=img("banner_pago"), thumbnail=pago.get("imagen"))
    for d in pago.get("datos", []):
        e.add_field(name=d["label"], value=f"`{d['valor']}`", inline=False)
    if pago.get("titular"):
        e.add_field(name="Titular", value=f"```\n{pago['titular']}\n```", inline=False)
    e.add_field(name="📌 Siguiente paso",
                value="Transferí el total y enviá el comprobante por acá. "
                      "Un Staff te entregará el producto al instante.", inline=False)
    await interaction.response.send_message(embed=e, view=CopyView(pago.get("datos", [])))

    if primera_vez:
        await canal.send(
            embed=make_embed("⚠️ ¡ATENCIÓN!",
                             "Verificá que estés enviando a la cuenta que aparece arriba. "
                             "Si no enviás a la cuenta correcta, no se te entregará el producto.", ROJO))
        await canal.send(
            content=f"{staff_mention(interaction.guild)} 🔔 **Compra pendiente** de <@{t['user_id']}> — "
                    f"**{money(t['total'])}** por {pago['nombre']}",
            embed=make_embed("🧾 Pendiente de verificación",
                             "Staff: cuando verifiques el comprobante, tocá el botón para confirmar y descontar stock."),
            view=StaffConfirmView())
        await log(interaction.guild, "💳 Compra pendiente", [
            ("Usuario", f"<@{t['user_id']}>"), ("Total", money(t["total"])), ("Método", pago["nombre"]),
            ("Canal", canal.mention)])


class PaymentView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Mercado Pago", emoji="💙", style=discord.ButtonStyle.primary, custom_id="gw:pay:mp")
    async def mp(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _elegir_pago(interaction, "mp")

    @discord.ui.button(label="Criptomonedas", emoji="🟠", style=discord.ButtonStyle.secondary, custom_id="gw:pay:crypto")
    async def crypto(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _elegir_pago(interaction, "crypto")

    @discord.ui.button(label="PayPal", emoji="🅿️", style=discord.ButtonStyle.primary, custom_id="gw:pay:paypal")
    async def paypal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _elegir_pago(interaction, "paypal")


class StaffConfirmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Confirmar pago y entregar", emoji="✅", style=discord.ButtonStyle.success,
                       custom_id="gw:t:paid")
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            await interaction.response.send_message("⛔ Solo el staff puede confirmar pagos.", ephemeral=True)
            return
        t = db.get_ticket(interaction.channel.id)
        if not t or t.get("pagado"):
            await interaction.response.send_message("Esta compra ya fue confirmada.", ephemeral=True)
            return

        for l in t["items"]:                      # descontar stock
            db.restar_stock(l["pid"], l["cantidad"])
        db.update_ticket(interaction.channel.id, pagado=True, confirmado_por=interaction.user.id,
                         confirmado_en=int(time.time()))
        db.clear_cart(t["user_id"])               # recién ahora se vacía el carrito

        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.channel.send(
            content=f"<@{t['user_id']}>",
            embed=make_embed("✅ ¡Pago confirmado!",
                             f"Gracias por tu compra. {interaction.user.mention} te entrega el producto ahora.",
                             VERDE, image=img("banner_exito"), thumbnail=img("logo")))
        productos = ", ".join(f"{l['cantidad']}x {l['nombre']} ({l['plan']})" for l in t["items"])
        await log(interaction.guild, "💰 Compra confirmada", [
            ("Usuario", f"<@{t['user_id']}>"), ("Producto", productos), ("Total", money(t["total"])),
            ("Método", t.get("metodo") or "—"), ("Staff", interaction.user.mention)], VERDE)


# --------------------------------------------------------------------------- #
# Controles del ticket (persistente): Cerrar / Reclamar / Transcript / Añadir usuario
# --------------------------------------------------------------------------- #
async def generar_transcript(canal: discord.TextChannel, numero: int):
    lines = [f"Transcript del ticket #{numero:04d} — {canal.name}", "=" * 60]
    async for m in canal.history(limit=None, oldest_first=True):
        ts = m.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        lines.append(f"[{ts}] {m.author} ({m.author.id}): {m.content}")
        for e in m.embeds:
            if e.title:
                lines.append(f"    [Embed] {e.title}")
            if e.description:
                lines.append("    " + e.description.replace("\n", "\n    "))
            for f in e.fields:
                lines.append(f"    • {f.name}: {f.value}".replace("\n", " | "))
        for a in m.attachments:
            lines.append(f"    [Adjunto] {a.filename}: {a.url}")
    return "\n".join(lines).encode("utf-8"), f"transcript-{numero:04d}.txt"


async def cerrar_ticket(canal: discord.TextChannel, cerrador: discord.Member):
    t = db.get_ticket(canal.id)
    data, nombre = await generar_transcript(canal, t["numero"])
    db.update_ticket(canal.id, estado="closed", cerrado_por=cerrador.id, cerrado_en=int(time.time()))
    await canal.send(embed=make_embed("🔒 Ticket cerrado", "Este canal se eliminará en 5 segundos...", ROJO))
    await log(canal.guild, "🔒 Ticket cerrado", [
        ("Usuario", f"<@{t['user_id']}>"), ("Cerrado por", cerrador.mention),
        ("Staff a cargo", f"<@{t['reclamado_por']}>" if t.get("reclamado_por") else "Sin reclamar"),
        ("Número", f"#{t['numero']:04d}")], ROJO, file=discord.File(io.BytesIO(data), filename=nombre))
    await asyncio.sleep(5)
    try:
        await canal.delete(reason=f"Ticket cerrado por {cerrador}")
    except discord.HTTPException:
        pass


class ConfirmCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)

    @discord.ui.button(label="Sí, cerrar", emoji="🔒", style=discord.ButtonStyle.danger)
    async def si(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="Cerrando ticket...", embed=None, view=None)
        await cerrar_ticket(interaction.channel, interaction.user)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="Cancelado.", embed=None, view=None)


class AddUserView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Elegí el usuario a añadir", min_values=1, max_values=1)
    async def elegir(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        user = select.values[0]
        await interaction.channel.set_permissions(user, view_channel=True, send_messages=True,
                                                  read_message_history=True, attach_files=True)
        await interaction.response.edit_message(content=f"✅ {user.mention} fue añadido.", view=None)
        await interaction.channel.send(embed=make_embed(
            "➕ Usuario añadido", f"{user.mention} fue añadido al ticket por {interaction.user.mention}.", VIOLETA))


class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _solo_staff(self, interaction) -> bool:
        if is_staff(interaction.user):
            return True
        await interaction.response.send_message("⛔ Solo el staff puede usar este botón.", ephemeral=True)
        return False

    @discord.ui.button(label="Cerrar Ticket", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="gw:t:close")
    async def cerrar(self, interaction: discord.Interaction, button: discord.ui.Button):
        t = db.get_ticket(interaction.channel.id)
        if not t:
            await interaction.response.send_message("No encontré este ticket en la base de datos.", ephemeral=True)
            return
        if interaction.user.id != t["user_id"] and not is_staff(interaction.user):
            await interaction.response.send_message("⛔ No podés cerrar este ticket.", ephemeral=True)
            return
        await interaction.response.send_message(
            embed=make_embed("⚠️ ¿Estás seguro?", "Se guardará el transcript y el canal se borrará en 5 segundos."),
            view=ConfirmCloseView(), ephemeral=True)

    @discord.ui.button(label="Reclamar", emoji="🙋", style=discord.ButtonStyle.success, custom_id="gw:t:claim")
    async def reclamar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._solo_staff(interaction):
            return
        t = db.get_ticket(interaction.channel.id)
        if not t:
            await interaction.response.send_message("No encontré este ticket.", ephemeral=True)
            return
        if t.get("reclamado_por"):
            await interaction.response.send_message(f"Ya lo reclamó <@{t['reclamado_por']}>.", ephemeral=True)
            return
        db.update_ticket(interaction.channel.id, reclamado_por=interaction.user.id)
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.channel.send(
            content=f"<@{t['user_id']}>",
            embed=make_embed("🙋 ¡Tu ticket fue reclamado!",
                             f"{interaction.user.mention} se va a encargar personalmente de tu caso.\n\n"
                             "Vas a recibir atención prioritaria hasta que tu consulta esté resuelta. "
                             "Mantenete atento a este canal.", VERDE))
        await log(interaction.guild, "🙋 Ticket reclamado", [
            ("Staff", interaction.user.mention), ("Usuario", f"<@{t['user_id']}>"),
            ("Canal", interaction.channel.mention)], VERDE)

    @discord.ui.button(label="Transcript", emoji="📄", style=discord.ButtonStyle.secondary, custom_id="gw:t:transcript")
    async def transcript(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._solo_staff(interaction):
            return
        t = db.get_ticket(interaction.channel.id)
        if not t:
            await interaction.response.send_message("No encontré este ticket.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        data, nombre = await generar_transcript(interaction.channel, t["numero"])
        await interaction.followup.send("📄 Transcript generado:", ephemeral=True,
                                        file=discord.File(io.BytesIO(data), filename=nombre))

    @discord.ui.button(label="Añadir Usuario", emoji="➕", style=discord.ButtonStyle.secondary, custom_id="gw:t:adduser")
    async def anadir(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._solo_staff(interaction):
            return
        await interaction.response.send_message("¿A quién querés añadir al ticket?", view=AddUserView(), ephemeral=True)
