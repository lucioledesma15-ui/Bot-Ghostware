"""
views.py — Interfaz de GhostWare (v4 · premium gamer).

Todo lo que ve el cliente son tarjetas (Components V2 de discord.py 2.6+):
barra de color, banner del juego arriba, título en negrita-sans, citas con ">",
tablas en bloques de código, medidores de stock ▰▰▰▱▱ y botones dentro de la tarjeta.

IMÁGENES — cada imagen se resuelve así (la primera que exista):
    1) un link https:// guardado en config.json / productos.json
    2) un archivo de la carpeta  imagenes/   (el bot lo adjunta solo, sin hosting)
Nombres que el bot busca solos en imagenes/:
    logo · ghostware (banner general) · <slug de cada categoría>: cs2, gta-v-fivem,
    rob-run, rust, blood-strike, mta · y por producto: el nombre que pongas en "imagen".

Reglas de Discord que respeta este archivo:
  • Un mensaje con tarjetas no lleva `content` ni `embeds` (los pings van en un texto aparte).
  • Máx. 40 componentes y 4000 caracteres de texto por mensaje.
  • Botones/selects persistentes con custom_id fijo (sobreviven a reinicios).
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import time
import unicodedata

import discord
from discord import ui

import database as db

# --------------------------------------------------------------------------- #
# Identidad GhostWare
# --------------------------------------------------------------------------- #
VIOLETA = 0x8A2BE2
VERDE = 0x00FF00
ROJO = 0xFF3B3B
AMARILLO = 0xFFC107
FOOTER = "GhostWare | Calidad Premium 24/7"

TIPOS = {
    "buy":     {"prefijo": "🛒-compra-",  "nombre": "Compra",     "emoji": "🛒"},
    "support": {"prefijo": "🎫-soporte-", "nombre": "Soporte",    "emoji": "🎧"},
    "hwid":    {"prefijo": "🔑-hwid-",    "nombre": "HWID Reset", "emoji": "🔑"},
    "license": {"prefijo": "🔑-licencia-", "nombre": "Licencia",  "emoji": "🪪"},
}

PAGE_SIZE = 5  # productos por página (límite de 40 componentes por mensaje)


def money(x) -> str:
    x = float(x)
    return f"${x:,.0f}" if x == int(x) else f"${x:,.2f}"


def ars(usd) -> str:
    """Equivalente en pesos argentinos (config.json -> "cotizacion_ars", por defecto 1200)."""
    try:
        r = float(db.load_config().get("cotizacion_ars") or 1200)
    except (TypeError, ValueError):
        r = 1200.0
    return "AR$ " + f"{float(usd) * r:,.0f}".replace(",", ".")


# --------------------------------------------------------------------------- #
# Tipografía gamer: negrita-sans (𝗔𝗕𝗖), versalitas (ᴀʙᴄ), medidores
# --------------------------------------------------------------------------- #
def _mapa(mayus: int, minus: int, digitos: int) -> dict:
    t = {}
    for i in range(26):
        t[ord("A") + i] = chr(mayus + i)
        t[ord("a") + i] = chr(minus + i)
    for i in range(10):
        t[ord("0") + i] = chr(digitos + i)
    return t


_NEGRITA = _mapa(0x1D5D4, 0x1D5EE, 0x1D7EC)
_VERSALITAS = dict(zip(map(ord, "abcdefghijklmnopqrstuvwxyz"), "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"))


def neg(s: str) -> str:
    """𝗡𝗲𝗴𝗿𝗶𝘁𝗮 𝘀𝗮𝗻𝘀 para títulos y etiquetas cortas (respeta las tildes)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", s).translate(_NEGRITA))


def sc(s: str) -> str:
    """ᴠᴇʀsᴀʟɪᴛᴀs para subtítulos."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", s.lower()).translate(_VERSALITAS))


def medidor(n: int, tope: int = 10) -> str:
    llenos = max(0, min(tope, int(n)))
    return "▰" * llenos + "▱" * (tope - llenos)


def stock_txt(n: int) -> str:
    if n <= 0:
        return "🟥 **Agotado**"
    if n <= 3:
        return f"🟧 {medidor(n)}  **¡Últimas {n}!**"
    return f"🟩 {medidor(n)}  **{n}** en stock"


def stock_corto(n: int) -> str:
    return "🟥 Agotado" if n <= 0 else (f"🟧 ¡Últimas {n}!" if n <= 3 else f"🟩 {n} en stock")


def cita(texto: str) -> str:
    """Bloque de cita con barra a la izquierda."""
    return "\n".join(f"> {l}" if l.strip() else ">" for l in texto.split("\n"))


# --------------------------------------------------------------------------- #
# Imágenes: link https:// o archivo local de imagenes/
# --------------------------------------------------------------------------- #
IMG_DIR = os.path.join(db.BASE_DIR, "imagenes")
_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
_pendientes: list = []  # (ruta, nombre) de los archivos locales que usa la pantalla que se está armando
GENERAL = "ghostware"   # imagenes/ghostware.* = banner general de la tienda


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _url_ok(u) -> bool:
    return isinstance(u, str) and u.startswith(("http://", "https://"))


def _media_ok(u) -> bool:
    return isinstance(u, str) and u.startswith(("http://", "https://", "attachment://"))


def _buscar_local(nombre: str):
    base = os.path.basename(str(nombre or ""))  # basename: nunca sale de la carpeta imagenes/
    if not base:
        return None
    cand = [base] if os.path.splitext(base)[1].lower() in _EXTS else [base + e for e in _EXTS]
    for c in cand:
        p = os.path.join(IMG_DIR, c)
        if os.path.isfile(p):
            return p
    return None


def media(*opciones):
    """Primera imagen usable: devuelve un https://... o un attachment://archivo (y lo anota para adjuntar)."""
    for v in opciones:
        if not v:
            continue
        if _url_ok(v):
            return v
        p = _buscar_local(v)
        if p:
            nombre = os.path.basename(p)
            if all(n != nombre for _, n in _pendientes):
                _pendientes.append((p, nombre))
            return f"attachment://{nombre}"
    return None


def img(key: str):
    """Imagen de config.json -> "imagenes" (o el archivo local por defecto)."""
    cfg = db.load_config()
    u = (cfg.get("imagenes") or {}).get(key)
    if key == "logo" and not u:
        u = cfg.get("logo_url")
    por_defecto = {"logo": "logo", "footer_icon": "logo", "banner_carrito": "carrito", "banner_catalogo": "catalogo",
                   "banner_pago": "compra-segura", "banner_exito": "exito", "banner_tickets": "soporte"}.get(key, GENERAL)
    return media(u, por_defecto)


def img_url(key: str):
    """Solo links http(s) (para embeds de logs y DMs, que no pueden usar archivos locales)."""
    cfg = db.load_config()
    u = (cfg.get("imagenes") or {}).get(key) or (cfg.get("logo_url") if key == "logo" else None)
    return u if _url_ok(u) else None


def img_cat(cat: str, campo: str = "imagen"):
    """Banner (o miniatura) de una categoría: su link/archivo, o imagenes/<slug>.jpg por defecto."""
    info = db.categorias().get(cat, {})
    return media(info.get(campo), slug(cat) if campo == "imagen" else None)


def thumb_de_lineas(lines):
    """Miniatura del primer producto del carrito que tenga imagen propia."""
    for l in lines:
        p = db.get_producto(l["pid"])
        if p:
            m = media(p.get("thumbnail"), p.get("imagen"))
            if m:
                return m
    return None


# --------------------------------------------------------------------------- #
# Ladrillos de diseño
# --------------------------------------------------------------------------- #
def T(texto: str) -> ui.TextDisplay:
    return ui.TextDisplay(texto)


def gap() -> ui.Separator:
    """Espacio en blanco grande (sin línea)."""
    return ui.Separator(visible=False, spacing=discord.SeparatorSpacing.large)


def line() -> ui.Separator:
    """Línea fina con aire arriba y abajo."""
    return ui.Separator(visible=True, spacing=discord.SeparatorSpacing.large)


def banner(*resueltos):
    """Galería de imágenes (máx. 4). Recibe valores ya resueltos con media()/img()."""
    ok = [u for u in resueltos if _media_ok(u)][:4]
    return ui.MediaGallery(*[discord.MediaGalleryItem(u) for u in ok]) if ok else None


def head(titulo: str, sub: str | None = None, thumb: str | None = None):
    """Título grande + subtítulo chico, con miniatura al costado si hay imagen."""
    partes = [T(f"# {titulo}")]
    if sub:
        partes.append(T(f"-# {sub}"))
    if _media_ok(thumb):
        return ui.Section(*partes, accessory=ui.Thumbnail(thumb))
    return partes


def footer() -> ui.TextDisplay:
    return T(f"-# 👻 {FOOTER}")


def card(*children, color: int = VIOLETA) -> ui.Container:
    """Tarjeta con barra de color. Aplana listas y descarta los None."""
    flat = []
    for c in children:
        if c is None:
            continue
        if isinstance(c, (list, tuple)):
            flat.extend(x for x in c if x is not None)
        else:
            flat.append(c)
    return ui.Container(*flat, accent_colour=color)


class Screen(ui.LayoutView):
    """Mensaje armado con tarjetas. Recuerda qué archivos locales necesita adjuntar."""

    def __init__(self, *items, timeout: float | None = 900):
        super().__init__(timeout=timeout)
        self._locales = list(_pendientes)
        _pendientes.clear()
        for it in items:
            if it is not None:
                self.add_item(it)

    def archivos(self) -> list:
        return [discord.File(p, filename=n) for p, n in self._locales]


def _files(view) -> list:
    return view.archivos() if hasattr(view, "archivos") else []


# ---- Envío: cuando hay imágenes locales se "difiere" primero (la subida puede pasar los 3 s) ---- #
async def reply(interaction: discord.Interaction, view, ephemeral: bool = True):
    """Mensaje nuevo (privado por defecto)."""
    fs = _files(view)
    if fs and not interaction.response.is_done():
        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
    if interaction.response.is_done():
        await interaction.followup.send(view=view, files=fs, ephemeral=ephemeral) if fs else \
            await interaction.followup.send(view=view, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(view=view, ephemeral=ephemeral)


async def edit(interaction: discord.Interaction, view, keep: bool = False):
    """Edita el mensaje actual. keep=True conserva sus archivos (mismo banner, solo cambia el estado)."""
    kw = {}
    if not keep:
        kw["attachments"] = _files(view)
        if kw["attachments"] and not interaction.response.is_done():
            await interaction.response.defer()
    if interaction.response.is_done():
        await interaction.edit_original_response(view=view, **kw)
    else:
        await interaction.response.edit_message(view=view, **kw)


async def send(destino, view, **kw):
    """Envía a un canal/usuario adjuntando las imágenes locales de la pantalla."""
    fs = _files(view)
    return await destino.send(view=view, files=fs, **kw) if fs else await destino.send(view=view, **kw)


class Btn(ui.Button):
    """Botón con su función: Btn(funcion, label=..., style=...). funcion(interaction)."""

    def __init__(self, handler, **kw):
        super().__init__(**kw)
        self._handler = handler

    async def callback(self, interaction: discord.Interaction):
        await self._handler(interaction)


class Sel(ui.Select):
    def __init__(self, handler, **kw):
        super().__init__(**kw)
        self._handler = handler

    async def callback(self, interaction: discord.Interaction):
        await self._handler(interaction, self.values)


class USel(ui.UserSelect):
    def __init__(self, handler, **kw):
        super().__init__(**kw)
        self._handler = handler

    async def callback(self, interaction: discord.Interaction):
        await self._handler(interaction, self.values)


def link_btn(url: str, label: str, emoji: str | None = None) -> ui.Button:
    return ui.Button(label=label, emoji=emoji, style=discord.ButtonStyle.link, url=url)


def aviso(texto: str, ok: bool = False) -> ui.LayoutView:
    """Mini tarjeta para avisos privados."""
    return Screen(card(T(texto), footer(), color=VERDE if ok else ROJO))


# --------------------------------------------------------------------------- #
# Permisos y utilidades
# --------------------------------------------------------------------------- #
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


def make_embed(title, description=None, color=VIOLETA) -> discord.Embed:
    """Embed simple: solo para logs del staff y DMs."""
    e = discord.Embed(title=title, description=description, color=color, timestamp=discord.utils.utcnow())
    e.set_footer(text=FOOTER, icon_url=img_url("footer_icon") or img_url("logo"))
    return e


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


# =========================================================================== #
#  TIENDA: panel → juego → producto → ficha → carrito
# =========================================================================== #
def PanelView() -> ui.LayoutView:
    """Panel público que publica /panel (persistente)."""
    cats = db.categorias()
    juegos = "  ".join(f"`{i.get('emoji', '🎮')} {n}`" for n, i in cats.items())
    en_stock = sum(1 for p in db.todos_los_productos() if p["stock"] > 0)
    return Screen(card(
        banner(img("banner_panel")),
        head(f"🛒 {neg('CENTRO DE COMPRAS')}", f"⌁ {sc('tienda oficial de ghostware')}  ·  🟢 online", img("logo")),
        gap(),
        T(cita("**GhostWare Store**\nSoftware, cuentas y herramientas para todos tus juegos.\n"
               "Soporte especializado y actualizaciones constantes.")),
        line(),
        T(f"### ⚡ {neg('CÓMO COMPRAR')}\n\n"
          "`01` ❯ Elegí tu juego\n\n"
          "`02` ❯ Seleccioná producto y plan\n\n"
          "`03` ❯ Aplicá tu cupón y pagá\n\n"
          "`04` ❯ Recibí tu entrega por el ticket"),
        line(),
        T(f"### 🎮 {neg('JUEGOS')}\n{juegos}\n\n-# 📦 {en_stock} productos disponibles ahora"),
        line(),
        T(f"### 💳 {neg('PAGOS')}\n`Mercado Pago`  `PayPal`"),
        gap(),
        ui.ActionRow(cat_select(persistent=True)),
        ui.ActionRow(
            Btn(_carrito_publico, label="Mi carrito", emoji="🛒", style=discord.ButtonStyle.primary,
                custom_id="gw:panel:cart"),
            Btn(_mis_pedidos, label="Mis pedidos", emoji="📦", style=discord.ButtonStyle.secondary,
                custom_id="gw:panel:orders"),
        ),
        footer(),
    ), timeout=None)


async def _carrito_publico(interaction: discord.Interaction):
    db.set_estado(interaction.user.id, "carrito")
    await reply(interaction, cart_screen(interaction.user.id))


async def _mis_pedidos(interaction: discord.Interaction):
    compras = db.compras_de(interaction.user.id, 5)
    if not compras:
        cuerpo = T("Todavía no tenés compras confirmadas.\nCuando compres, tu historial aparece acá.")
    else:
        filas = []
        for t in compras:
            prods = ", ".join(f"{l['cantidad']}x {l['nombre']} ({l['plan']})" for l in t.get("items", []))
            filas.append(f"**#{t['numero']:04d}**  ·  <t:{t.get('confirmado_en') or t['creado']}:d>\n"
                         f"> {prods}\n> **{money(t.get('total', 0))}**  ·  {t.get('metodo') or '—'}")
        cuerpo = T("\n\n".join(filas))
    await reply(interaction, Screen(card(
        head(f"📦 {neg('MIS PEDIDOS')}", "Tus últimas compras", img("logo")),
        gap(), cuerpo, footer(), color=VERDE)))


def cat_select(persistent: bool = False) -> Sel:
    opts = [
        discord.SelectOption(label=n, value=n, emoji=i.get("emoji"),
                             description=(i.get("descripcion") or "")[:100] or None)
        for n, i in db.categorias().items()
    ][:25]
    kw = {"custom_id": "gw:panel:cat"} if persistent else {}

    async def h(interaction: discord.Interaction, values):
        db.set_estado(interaction.user.id, "menu")
        vista = catalog_screen(values[0])
        if persistent:  # panel público: la navegación es privada
            await reply(interaction, vista)
            try:  # resetea el select para poder elegir la misma categoría otra vez
                await interaction.message.edit(view=PanelView())
            except discord.HTTPException:
                pass
        else:
            await edit(interaction, vista)

    return Sel(h, placeholder="🎮 Elegí tu juego...", options=opts, **kw)


async def _ir_menu(interaction: discord.Interaction):
    db.set_estado(interaction.user.id, "menu")
    await edit(interaction, menu_screen())


async def _ir_carrito(interaction: discord.Interaction):
    db.set_estado(interaction.user.id, "carrito")
    await edit(interaction, cart_screen(interaction.user.id))


def _prueba_social() -> str | None:
    """'⭐ 4.9/5 · 🏆 120 ventas' si ya hay ventas (confianza para el cliente nuevo)."""
    st = db.stats()
    if not st["ventas"]:
        return None
    partes = [f"🏆 **{st['ventas']}** ventas"]
    if st.get("resenas"):
        partes.insert(0, f"⭐ **{st['promedio']}/5** ({st['resenas']} reseñas)")
    return "  ·  ".join(partes)


def menu_screen() -> ui.LayoutView:
    cats = db.categorias()
    return Screen(card(
        banner(img("banner_catalogo")),
        head(f"🛒 {neg('CATÁLOGO')}", f"⌁ {sc('elegí tu juego')}", img("logo")),
        gap(),
        T(cita("Elegí un juego para ver sus productos, planes y precios.")),
        T(f"-# {_prueba_social()}") if _prueba_social() else None,
        T("  ".join(f"`{i.get('emoji', '🎮')} {n}`" for n, i in cats.items())),
        gap(),
        ui.ActionRow(cat_select()),
        ui.ActionRow(Btn(_ir_carrito, label="Ver carrito", emoji="🛒", style=discord.ButtonStyle.secondary)),
        footer(),
    ))


# ---- Juego: banner del videojuego + una fila por producto -------------------- #
def catalog_screen(cat: str, page: int = 0) -> ui.LayoutView:
    info = db.categorias().get(cat, {})
    prods = db.productos_de(cat)
    pages = max(1, -(-len(prods) // PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    visibles = prods[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    cuerpo = []
    for n, p in enumerate(visibles):
        cuerpo.append(_fila_producto(p))
        if n < len(visibles) - 1:
            cuerpo.append(line())
    if not visibles:
        cuerpo.append(T("Todavía no hay productos en esta categoría."))

    async def ir(interaction, nueva):
        await edit(interaction, catalog_screen(cat, nueva))

    async def prev(i): await ir(i, page - 1)
    async def nxt(i): await ir(i, page + 1)

    pager = None
    if pages > 1:
        pager = ui.ActionRow(
            Btn(prev, emoji="◀️", style=discord.ButtonStyle.secondary, disabled=page == 0),
            Btn(_noop, label=f"{page + 1} / {pages}", style=discord.ButtonStyle.secondary, disabled=True),
            Btn(nxt, emoji="▶️", style=discord.ButtonStyle.secondary, disabled=page >= pages - 1),
        )

    disponibles = [p for p in prods if p["stock"] > 0 and not _sin_precio(p)]
    desde = f"  ·  desde **{money(min(_desde(p) for p in disponibles))}**" if disponibles else ""
    sub = f"⌁ {len(prods)} producto{'s' if len(prods) != 1 else ''}{desde}"

    return Screen(card(
        banner(img_cat(cat) or img("banner_catalogo")),
        head(f"{info.get('emoji', '🎮')} {neg(cat.upper())}", sub, img_cat(cat, "thumbnail") or img("logo")),
        gap(),
        T(cita(info.get("descripcion") or f"Productos para {cat}")),
        line(),
        cuerpo,
        gap(),
        pager,
        ui.ActionRow(
            Btn(_ir_menu, label="Volver", emoji="⬅️", style=discord.ButtonStyle.secondary),
            Btn(_ir_carrito, label="Ver carrito", emoji="🛒", style=discord.ButtonStyle.secondary),
        ),
        footer(),
    ))


async def _noop(interaction: discord.Interaction):
    await interaction.response.defer()


def _planes_validos(p: dict) -> list:
    return [pl for pl in p["planes"] if pl["precio"] > 0]


def _sin_precio(p: dict) -> bool:
    """Producto cargado pero con el precio todavía en 0: se muestra, pero no se puede comprar."""
    return not _planes_validos(p)


def _desde(p: dict):
    return min(pl["precio"] for pl in _planes_validos(p))


def _precio_txt(precio) -> str:
    return money(precio) if precio > 0 else "a definir"


def _fila_producto(p: dict) -> ui.Section:
    pid = p["id"]
    agotado = p["stock"] <= 0
    sin_precio = _sin_precio(p)

    async def abrir(interaction: discord.Interaction):
        prod = db.get_producto(pid)
        if not prod or prod["stock"] <= 0:
            await interaction.response.send_message(view=aviso("❌ Este producto se agotó."), ephemeral=True)
            return
        db.set_estado(interaction.user.id, "producto")
        await edit(interaction, product_screen(pid))

    if agotado:
        txt = f"### ~~{p['nombre']}~~\n-# 🟥 Agotado por ahora"
    elif sin_precio:
        txt = f"### ▸ {p['nombre']}\n-# 🕒 Próximamente  ·  precio a definir"
    else:
        et = f"  ·  {p['etiqueta']}" if p.get("etiqueta") else ""
        txt = (f"### ▸ {p['nombre']}{et}\n"
               f"-# 💎 desde **{money(_desde(p))}**   ·   {stock_corto(p['stock'])}")
    bloqueado = agotado or sin_precio
    btn = Btn(abrir, label="Agotado" if agotado else ("Próximamente" if sin_precio else "Ver producto"),
              style=discord.ButtonStyle.secondary if bloqueado else discord.ButtonStyle.primary,
              disabled=bloqueado)
    return ui.Section(T(txt), accessory=btn)


# ---- Ficha de producto: galería + tabla de planes + stock ------------------- #
def product_screen(pid: str, idx: int = 0) -> ui.LayoutView:
    p = db.get_producto(pid)
    if not p:
        return aviso("❌ Ese producto ya no existe.")
    idx = max(0, min(idx, len(p["planes"]) - 1))
    plan = p["planes"][idx]
    agotado = p["stock"] <= 0

    sub = "  ·  ".join(x for x in (p.get("etiqueta"), p["categoria"]) if x)
    feats = [f for f in (p.get("caracteristicas") or []) if f]
    descripcion = cita(p.get("descripcion") or "Sin descripción todavía.")
    if feats:
        descripcion += "\n\n" + "\n\n".join(f"✦ {f}" for f in feats)

    ancho = max(len(pl["nombre"]) for pl in p["planes"])
    tabla = "\n".join(f"{'▸' if i == idx else ' '} {pl['nombre']:<{ancho}}   {_precio_txt(pl['precio']):>8}  {(ars(pl['precio']) if pl['precio'] > 0 else ''):>13}"
                      for i, pl in enumerate(p["planes"]))

    # Banner: imágenes propias del producto o, si no tiene, la foto del videojuego
    propias = [m for m in (media(x) for x in [p.get("imagen"), *(p.get("galeria") or [])]) if m]
    fotos = propias or [img_cat(p["categoria"]) or img("banner_catalogo")]

    async def cambiar(interaction, values):
        await edit(interaction, product_screen(pid, int(values[0])), keep=True)

    async def agregar(interaction):
        prod = db.get_producto(pid)
        if not prod or prod["stock"] <= 0:
            await interaction.response.send_message(view=aviso("❌ Este producto se agotó."), ephemeral=True)
            return
        pl = prod["planes"][min(idx, len(prod["planes"]) - 1)]
        if pl["precio"] <= 0:
            await interaction.response.send_message(view=aviso("🕒 Este plan todavía no tiene precio."), ephemeral=True)
            return
        db.add_to_cart(interaction.user.id, pid, pl["nombre"])
        await edit(interaction, after_add_screen(interaction.user.id, prod, pl))

    async def volver(interaction):
        db.set_estado(interaction.user.id, "menu")
        await edit(interaction, catalog_screen(p["categoria"]))

    select = Sel(cambiar, placeholder="⏱️ Elegí tu plan...", options=[
        discord.SelectOption(label=f"{pl['nombre']}  ·  {_precio_txt(pl['precio'])}", value=str(i), default=(i == idx))
        for i, pl in enumerate(p["planes"][:25])])

    return Screen(card(
        banner(*fotos),
        head(f"📦 {neg(p['nombre'].upper())}", sub, media(p.get("thumbnail")) or img("logo")),
        gap(),
        T(descripcion),
        line(),
        T(f"### 💎 {neg('PLANES')}\n```\n{tabla}\n```"),
        T(f"### 📊 {neg('STOCK')}\n{stock_txt(p['stock'])}"),
        gap(),
        ui.ActionRow(select),
        ui.ActionRow(
            Btn(agregar, label=(f"Agregar al carrito  ·  {money(plan['precio'])}" if plan["precio"] > 0
                                else "Precio a definir"), emoji="🛒",
                style=discord.ButtonStyle.success, disabled=agotado or plan["precio"] <= 0),
            Btn(volver, label="Volver", emoji="⬅️", style=discord.ButtonStyle.secondary),
        ),
        footer(),
    ))


def after_add_screen(uid: int, p: dict, plan: dict) -> ui.LayoutView:
    c = db.calcular(uid)
    n = sum(l["cantidad"] for l in c["lines"])
    return Screen(card(
        head("✅ " + neg("AÑADIDO"), f"{p['nombre']}  ·  {plan['nombre']}  ·  {money(plan['precio'])}",
             media(p.get("thumbnail")) or img("logo")),
        gap(),
        T(cita("Producto añadido al carrito. ¿Querés agregar otro o finalizar?")),
        T(f"-# 🛒 {n} en tu carrito  ·  total {money(c['total'])}"),
        gap(),
        ui.ActionRow(
            Btn(_ir_carrito, label="Finalizar compra", emoji="💳", style=discord.ButtonStyle.success),
            Btn(_ir_menu, label="Agregar otro", emoji="➕", style=discord.ButtonStyle.primary),
        ),
        footer(), color=VERDE))


# ---- Carrito ---------------------------------------------------------------- #
def _caja_totales(c: dict) -> str:
    filas = [("SUBTOTAL", money(c["subtotal"]))]
    if c["cupon"]:
        filas.append((f"CUPÓN {c['cupon']} −{c['porcentaje']}%", "−" + money(c["descuento"])))
    filas.append(("TOTAL", money(c["total"])))
    filas.append(("≈ EN PESOS", ars(c["total"])))
    w = max(len(a) for a, _ in filas)
    v = max(len(b) for _, b in filas)
    sep = "─" * (w + v + 3)
    cuerpo = "\n".join(f"{sep}\n{a:<{w}}   {b:>{v}}" if a == "TOTAL" else f"{a:<{w}}   {b:>{v}}" for a, b in filas)
    return f"```\n{cuerpo}\n```"


def cart_screen(uid: int) -> ui.LayoutView:
    c = db.calcular(uid)
    if not c["lines"]:
        return Screen(card(
            banner(img("banner_carrito")),
            head(f"🛒 {neg('TU CARRITO')}", "Todavía no agregaste nada", img("logo")),
            gap(),
            T(cita("Tu carrito está vacío.\nExplorá el catálogo y sumá tus productos.")),
            gap(),
            ui.ActionRow(Btn(_ir_menu, label="Explorar catálogo", emoji="🛍️", style=discord.ButtonStyle.primary)),
            footer(), color=VERDE))

    MAX = 6  # límite de componentes del mensaje (deja margen bajo el tope de 40)
    filas = []
    for l in c["lines"][:MAX]:
        async def quitar(interaction, pid=l["pid"], plan=l["plan"]):
            db.remove_from_cart(interaction.user.id, pid, plan)
            await edit(interaction, cart_screen(interaction.user.id))
        filas.append(ui.Section(
            T(f"### ▸ {l['nombre']}  ·  {l['plan']}\n"
              f"-# {l['cantidad']}x  ·  {money(l['precio'])} c/u  ·  **{money(l['precio'] * l['cantidad'])}**"),
            accessory=Btn(quitar, label="Quitar", emoji="➖", style=discord.ButtonStyle.secondary)))
    extra = len(c["lines"]) - MAX
    n_items = sum(l["cantidad"] for l in c["lines"])

    return Screen(card(
        banner(img("banner_carrito")),
        head(f"🛒 {neg('TU CARRITO')}", f"⌁ {n_items} producto{'s' if n_items != 1 else ''}",
             thumb_de_lineas(c["lines"]) or img("logo")),
        gap(),
        filas,
        T(f"-# … y {extra} más") if extra > 0 else None,
        line(),
        T(_caja_totales(c)),
        T(f"## 💰 {money(c['total'])}"),
        gap(),
        ui.ActionRow(
            Btn(_pagar, label="Pagar", emoji="💳", style=discord.ButtonStyle.success),
            Btn(_ir_menu, label="Seguir comprando", emoji="🛍️", style=discord.ButtonStyle.primary),
        ),
        ui.ActionRow(
            Btn(_abrir_cupon, label="Cambiar cupón" if c["cupon"] else "Ingresar cupón", emoji="🎟️",
                style=discord.ButtonStyle.secondary),
            Btn(_vaciar, label="Vaciar carrito", emoji="🗑️", style=discord.ButtonStyle.danger),
        ),
        footer(), color=VERDE))


async def _vaciar(interaction: discord.Interaction):
    db.clear_cart(interaction.user.id)
    await edit(interaction, cart_screen(interaction.user.id))


async def _abrir_cupon(interaction: discord.Interaction):
    await interaction.response.send_modal(CouponModal())


class CouponModal(ui.Modal, title="🎟️ Ingresar cupón"):
    codigo = ui.Label(text="Código de cupón", description="Ej: GHOST10",
                      component=ui.TextInput(placeholder="Escribí tu cupón", max_length=32))

    async def on_submit(self, interaction: discord.Interaction):
        code = self.codigo.component.value.strip().upper()
        if not db.get_cupon(code):
            await interaction.response.send_message(
                view=aviso("❌ Ese cupón no existe o ya no es válido."), ephemeral=True)
            return
        db.set_cupon(interaction.user.id, code)
        await edit(interaction, cart_screen(interaction.user.id))


async def _pagar(interaction: discord.Interaction):
    uid = interaction.user.id
    c = db.calcular(uid)
    if not c["lines"]:
        await interaction.response.send_message(view=aviso("Tu carrito está vacío."), ephemeral=True)
        return
    for l in c["lines"]:  # verificar stock antes de abrir ticket
        p = db.get_producto(l["pid"])
        if not p or p["stock"] < l["cantidad"] or l["precio"] <= 0:
            await interaction.response.send_message(
                view=aviso(f"❌ **{l['nombre']}** no está disponible para comprar ahora. Ajustá tu carrito."),
                ephemeral=True)
            return

    await interaction.response.defer()
    res = await _crear(interaction, "buy")
    if res is None:
        return
    canal, ticket, creado = res
    db.update_ticket(canal.id, items=c["lines"], subtotal=c["subtotal"], cupon=c["cupon"],
                     porcentaje=c["porcentaje"], total=c["total"])
    db.set_estado(uid, "pago")
    if creado:
        await enviar_intro(canal, interaction.user, db.get_ticket(canal.id))
    await enviar_resumen_compra(canal, c, actualizado=not creado)

    await edit(interaction, Screen(card(
        head("✅ " + neg("TICKET LISTO") if creado else "🎫 " + neg("YA TENÉS UN TICKET"),
             "Seguí el pago desde tu ticket", img("logo")),
        gap(),
        T(cita(f"Tu ticket es {canal.mention}\nAhí elegís el método de pago y un Staff te atiende.")),
        gap(),
        ui.ActionRow(link_btn(canal.jump_url, "Ir a mi ticket", "🎫")),
        footer(), color=VERDE)))


# =========================================================================== #
#  PANEL DE TICKETS (Comprar / Soporte / HWID) — persistente
# =========================================================================== #
def TicketPanelView() -> ui.LayoutView:
    def fila(titulo, desc, emoji, estilo, cid, fn):
        return ui.Section(T(f"### {titulo}\n-# {desc}"),
                          accessory=Btn(fn, label="Abrir", emoji=emoji, style=estilo, custom_id=cid))

    return Screen(card(
        banner(img("banner_tickets")),
        head(f"🎫 {neg('CENTRO DE TICKETS')}", f"⌁ {sc('elegí la opción que necesitás')}", img("logo")),
        gap(),
        T(f"### 📋 {neg('ANTES DE ABRIR UN TICKET')}\n\n"
          "`▸` Asegurate de tener la última versión antes de reportar un error\n\n"
          "`▸` Elegí la categoría correcta para tu consulta\n\n"
          "`▸` Describí tu problema en detalle\n\n"
          "`▸` Tené paciencia mientras nuestro equipo revisa tu ticket"),
        line(),
        fila("🛒 Comprar | Buy", "Comprá un producto, consultá precios, stock o métodos de pago.",
             "🛒", discord.ButtonStyle.success, "gw:tp:buy", _tp_comprar),
        line(),
        fila("🎧 Soporte | Support", "Ayuda con la instalación o cualquier consulta general.",
             "🎧", discord.ButtonStyle.primary, "gw:tp:support", _tp_soporte),
        line(),
        fila("🔑 HWID Reset", "Problemas con tu hardware o necesitás un reseteo.",
             "🔑", discord.ButtonStyle.secondary, "gw:tp:hwid", _tp_hwid),
        line(),
        fila("🪪 Licencias | Keys", "Verificá tu identidad y recibí la key de tu producto.",
             "🪪", discord.ButtonStyle.primary, "gw:tp:license", _tp_licencia),
        gap(),
        T("-# 🕒 Tiempo promedio de respuesta: menos de 24 horas"),
        footer(),
    ), timeout=None)


async def _tp_comprar(interaction: discord.Interaction):
    db.set_estado(interaction.user.id, "menu")
    await reply(interaction, menu_screen())


async def _tp_soporte(interaction: discord.Interaction):
    tut = db.load_config().get("tutorials_channel_id")
    canal = f"<#{tut}>" if tut else "el canal de tutoriales"

    async def abrir(i):
        await i.response.send_modal(SupportModal())

    await reply(interaction, Screen(card(
        head(f"📘 {neg('CENTRO DE SOPORTE')}", "Antes de abrir tu ticket", img("logo")),
        gap(),
        T(cita(f"Revisá primero {canal}:\n**la mayoría de los problemas ya tienen solución documentada.**")),
        gap(),
        T("`▸` Configuración inicial y activación\n\n`▸` Errores frecuentes de HWID / inyección / VAC\n\n"
          "`▸` Compatibilidad con Windows, drivers y antivirus"),
        line(),
        T("Si ya lo revisaste y igual necesitás ayuda, tocá el botón:"),
        ui.ActionRow(Btn(abrir, label="Abrir ticket igualmente", emoji="🎫", style=discord.ButtonStyle.success)),
        footer()), timeout=300))


async def _tp_hwid(interaction: discord.Interaction):
    await interaction.response.send_modal(HwidModal())


async def _tp_licencia(interaction: discord.Interaction):
    """Ticket de licencia: el cliente verifica con una captura y el staff le entrega la key."""
    await interaction.response.defer(ephemeral=True)
    res = await _crear(interaction, "license")
    if res is None:
        return
    canal, ticket, creado = res
    if not creado:
        await interaction.followup.send(view=aviso(f"Ya tenés un ticket abierto: {canal.mention}"), ephemeral=True)
        return
    await enviar_intro(canal, interaction.user, ticket)
    await send(canal, Screen(card(
        head(f"🪪 {neg('VERIFICACIÓN')}", "Paso 1 · Captura de pantalla", img("logo")),
        gap(),
        T(cita("Para confirmar que sos una persona real, mandá una captura en este canal:\n"
               "una selfie con un papel donde se lea tu usuario, o una foto de tu escritorio.")),
        T("-# La captura se reenvía al canal privado del Staff. Después te entregan tu key."),
        footer(), color=AMARILLO), timeout=None))
    await interaction.followup.send(
        view=Screen(card(T(f"✅ Ticket creado: {canal.mention}"), footer(), color=VERDE)), ephemeral=True)


AVISO_MODAL = "⚠️ Este formulario se envía al staff de GhostWare. **No compartas contraseñas** ni información confidencial."


class SupportModal(ui.Modal, title="Nuevo Ticket de Soporte"):
    aviso = ui.TextDisplay(AVISO_MODAL)
    producto = ui.Label(text="Producto afectado", description="¿Qué producto o servicio tuyo tiene el problema?",
                        component=ui.TextInput(placeholder="Ej: Nixware", max_length=100))
    descripcion = ui.Label(text="Descripción del problema", description="Detallá lo más posible: qué hiciste, qué esperabas, qué pasó.",
                           component=ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000,
                                                  placeholder="Contá qué problema tenés (error, no funciona, etc.)"))
    evidencia = ui.Label(text="Evidencia (opcional)", description="Capturas o videos del problema. Hasta 10 archivos.",
                         component=ui.FileUpload(required=False, max_values=10))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await _abrir_simple(
            interaction, "support",
            [("📦 Producto", self.producto.component.value), ("📝 Descripción", self.descripcion.component.value)],
            "Si tenés más capturas o videos, subilos en este canal.",
            list(self.evidencia.component.values))


class HwidModal(ui.Modal, title="Solicitud de HWID Reset"):
    aviso = ui.TextDisplay(AVISO_MODAL)
    usuario = ui.Label(text="Usuario o Key del producto", description="Tu usuario de Discord o la key del producto afectado.",
                       component=ui.TextInput(placeholder="Ej: user#1234 o ABCD-1234-KEY", max_length=100))
    motivo = ui.Label(text="Motivo del reset", description="Contá qué pasó: formateo, cambio de hardware, error de HWID, etc.",
                      component=ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000,
                                             placeholder="Explicá por qué necesitás el reset (fecha del formateo, motivo, etc.)"))
    comprobante = ui.Label(text="Comprobante de pago", description="Subí una foto del comprobante (transferencia, ticket de compra, etc.).",
                           component=ui.FileUpload(required=True, max_values=5))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await _abrir_simple(
            interaction, "hwid",
            [("👤 Usuario / Key", self.usuario.component.value), ("📝 Motivo", self.motivo.component.value)],
            "Un Staff va a revisar tu comprobante y tu solicitud.",
            list(self.comprobante.component.values))


async def _abrir_simple(interaction, tipo, campos, nota, adjuntos):
    res = await _crear(interaction, tipo)
    if res is None:
        return
    canal, ticket, creado = res
    if not creado:
        await interaction.followup.send(view=aviso(f"Ya tenés un ticket abierto: {canal.mention}"), ephemeral=True)
        return
    await enviar_intro(canal, interaction.user, ticket)

    bloques = []
    for n, v in campos:
        bloques += [T(f"**{n}**\n{cita(v)}"), gap()]
    await send(canal, Screen(card(
        head(f"📋 {neg('DATOS DE TU SOLICITUD')}", f"{TIPOS[tipo]['emoji']} {TIPOS[tipo]['nombre']}"),
        gap(), bloques, T(f"-# {nota}"), footer()), timeout=None))

    if adjuntos:  # reenviar los archivos del formulario al canal del ticket
        titulo = "📎 **Evidencia adjunta**" if tipo == "support" else "📎 **Comprobante de pago**"
        try:
            await canal.send(titulo, files=[await a.to_file() for a in adjuntos])
        except discord.HTTPException:
            await canal.send(titulo + "\n" + "\n".join(a.url for a in adjuntos))
    await interaction.followup.send(
        view=Screen(card(T(f"✅ Ticket creado: {canal.mention}"), footer(), color=VERDE)), ephemeral=True)


# =========================================================================== #
#  CREACIÓN DE TICKETS
# =========================================================================== #
def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "", name.lower()) or "usuario"


async def crear_canal_ticket(guild: discord.Guild, user: discord.Member, tipo: str):
    """Devuelve (canal, ticket, creado). Un ticket abierto por tipo y usuario."""
    existente = db.ticket_abierto_de(user.id, tipo)
    if existente and not existente.get("pagado"):  # una compra ya pagada no bloquea una nueva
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
            view=aviso("❌ No pude crear el ticket. Avisale a un admin (revisar permisos del bot y la categoría)."),
            ephemeral=True)
        return None


# =========================================================================== #
#  TARJETA DEL TICKET (persistente): Reclamar / Cerrar / Transcript / Añadir
# =========================================================================== #
def TicketControlView(ticket: dict | None = None, guild: discord.Guild | None = None) -> ui.LayoutView:
    """Con `ticket` arma la tarjeta completa (banner GhostWare arriba); sin parámetros solo registra los botones."""
    reclamado = bool(ticket and ticket.get("reclamado_por"))
    items = []
    if ticket:
        ping = f"<@{ticket['user_id']}>"
        if guild:
            ping += f" {staff_mention(guild)}"
        items.append(T(ping))

    tipo = TIPOS.get((ticket or {}).get("tipo", "buy"), TIPOS["buy"])
    numero = f"{ticket['numero']:04d}" if ticket else "----"
    atiende = f"<@{ticket['reclamado_por']}>" if reclamado else "`Sin reclamar todavía`"

    items.append(card(
        banner(img("banner_ticket")),
        head(f"🎫 {neg('TICKET')} #{numero}", f"「 {tipo['emoji']} {tipo['nombre']} 」", img("logo")),
        gap(),
        T(cita(f"Bienvenido/a <@{ticket['user_id']}> 👋\n"
               "Nuestro equipo te atenderá lo antes posible.\n"
               "Describí tu consulta con el mayor detalle posible para agilizar el proceso.")) if ticket else None,
        line() if ticket else None,
        T(f"**👤 Cliente** ❯ <@{ticket['user_id']}>\n\n"
          f"**🕒 Abierto** ❯ <t:{ticket['creado']}:R>\n\n"
          f"**🙋 Atiende** ❯ {atiende}") if ticket else None,
        gap(),
        ui.ActionRow(
            Btn(_t_reclamar, label="Reclamado" if reclamado else "Reclamar", emoji="🙋",
                style=discord.ButtonStyle.success, custom_id="gw:t:claim", disabled=reclamado),
            Btn(_t_cerrar, label="Cerrar ticket", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="gw:t:close"),
            Btn(_t_transcript, label="Transcript", emoji="📄", style=discord.ButtonStyle.secondary, custom_id="gw:t:transcript"),
            Btn(_t_anadir, label="Añadir usuario", emoji="➕", style=discord.ButtonStyle.secondary, custom_id="gw:t:adduser"),
        ),
        footer(),
    ))
    return Screen(*items, timeout=None)


async def _solo_staff(interaction: discord.Interaction) -> bool:
    if is_staff(interaction.user):
        return True
    await interaction.response.send_message(view=aviso("⛔ Solo el staff puede usar este botón."), ephemeral=True)
    return False


async def enviar_intro(canal: discord.TextChannel, user: discord.Member, ticket: dict):
    """Tarjeta de bienvenida (con el banner de GhostWare) + DM con el link + log."""
    guild = canal.guild
    await send(canal, TicketControlView(ticket, guild))

    try:  # DM con el link al ticket
        v = discord.ui.View()
        v.add_item(discord.ui.Button(label="Abrir ticket", style=discord.ButtonStyle.link, url=canal.jump_url))
        await user.send(embed=make_embed("🎫 Tu ticket fue creado",
                                         f"Podés ir a tu ticket desde acá: {canal.jump_url}", VERDE), view=v)
    except (discord.Forbidden, discord.HTTPException):
        pass  # tiene los DMs cerrados

    await log(guild, "🎫 Ticket abierto", [
        ("Usuario", user.mention), ("Tipo", TIPOS[ticket["tipo"]]["nombre"]),
        ("Canal", canal.mention), ("Número", f"#{ticket['numero']:04d}")], VERDE)


async def _t_reclamar(interaction: discord.Interaction):
    if not await _solo_staff(interaction):
        return
    t = db.get_ticket(interaction.channel.id)
    if not t:
        await interaction.response.send_message(view=aviso("No encontré este ticket."), ephemeral=True)
        return
    if t.get("reclamado_por"):
        await interaction.response.send_message(
            view=aviso(f"Ya lo reclamó <@{t['reclamado_por']}>."), ephemeral=True)
        return
    db.update_ticket(interaction.channel.id, reclamado_por=interaction.user.id)
    await edit(interaction, TicketControlView(db.get_ticket(interaction.channel.id), interaction.guild), keep=True)
    await send(interaction.channel, Screen(
        T(f"<@{t['user_id']}>"),
        card(head(f"🙋 {neg('TICKET RECLAMADO')}", "Atención personalizada", img("logo")),
             gap(),
             T(cita(f"{interaction.user.mention} se va a encargar personalmente de tu caso.")),
             gap(),
             T("**¿Qué significa esto?**\nVas a recibir atención prioritaria y seguimiento personalizado hasta que "
               "tu consulta esté completamente resuelta."),
             gap(),
             T("Por favor, mantenete atento a este canal. ¡Gracias por confiar en GhostWare!"),
             footer(), color=VERDE), timeout=None))
    await log(interaction.guild, "🙋 Ticket reclamado", [
        ("Staff", interaction.user.mention), ("Usuario", f"<@{t['user_id']}>"),
        ("Canal", interaction.channel.mention)], VERDE)


async def _t_cerrar(interaction: discord.Interaction):
    t = db.get_ticket(interaction.channel.id)
    if not t:
        await interaction.response.send_message(view=aviso("No encontré este ticket en la base de datos."), ephemeral=True)
        return
    if interaction.user.id != t["user_id"] and not is_staff(interaction.user):
        await interaction.response.send_message(view=aviso("⛔ No podés cerrar este ticket."), ephemeral=True)
        return

    async def si(i):
        await i.response.edit_message(view=Screen(card(T("🔒 Cerrando ticket..."), footer(), color=ROJO)))
        await cerrar_ticket(i.channel, i.user)

    async def no(i):
        await i.response.edit_message(view=Screen(card(T("Cancelado. El ticket sigue abierto."), footer())))

    await interaction.response.send_message(ephemeral=True, view=Screen(card(
        head("⚠️ " + neg("¿ESTÁS SEGURO?"), "Esta acción no se puede deshacer"),
        gap(),
        T(cita("Se guardará el transcript y el canal se borrará en **5 segundos**.")),
        gap(),
        ui.ActionRow(Btn(si, label="Sí, cerrar", emoji="🔒", style=discord.ButtonStyle.danger),
                     Btn(no, label="Cancelar", style=discord.ButtonStyle.secondary)),
        footer(), color=ROJO), timeout=60))


async def _t_transcript(interaction: discord.Interaction):
    if not await _solo_staff(interaction):
        return
    t = db.get_ticket(interaction.channel.id)
    if not t:
        await interaction.response.send_message(view=aviso("No encontré este ticket."), ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    data, nombre = await generar_transcript(interaction.channel, t["numero"])
    await interaction.followup.send("📄 Transcript generado:", ephemeral=True,
                                    file=discord.File(io.BytesIO(data), filename=nombre))


async def _t_anadir(interaction: discord.Interaction):
    if not await _solo_staff(interaction):
        return

    async def elegido(i, values):
        user = values[0]
        await i.channel.set_permissions(user, view_channel=True, send_messages=True,
                                        read_message_history=True, attach_files=True)
        await i.response.edit_message(view=Screen(card(T(f"✅ {user.mention} fue añadido al ticket."), footer(), color=VERDE)))
        await i.channel.send(view=Screen(card(
            T(f"### ➕ {neg('USUARIO AÑADIDO')}\n{user.mention} fue añadido al ticket por {i.user.mention}."), footer()),
            timeout=None))

    await interaction.response.send_message(ephemeral=True, view=Screen(card(
        head("➕ " + neg("AÑADIR USUARIO"), "Elegí a quién querés sumar a este ticket"),
        gap(),
        ui.ActionRow(USel(elegido, placeholder="Buscá un usuario...", min_values=1, max_values=1)),
        footer()), timeout=120))


_SPOILER = re.compile(r"\|\|.+?\|\|", re.DOTALL)


def _ocultar(s: str) -> str:
    """Las keys entregadas van con spoiler: no se guardan en el transcript."""
    return _SPOILER.sub("||[oculto]||", s or "")


async def generar_transcript(canal: discord.TextChannel, numero: int):
    lines = [f"Transcript del ticket #{numero:04d} — {canal.name}", "=" * 60]
    async for m in canal.history(limit=None, oldest_first=True):
        ts = m.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        lines.append(f"[{ts}] {m.author} ({m.author.id}): {_ocultar(m.content)}")
        for e in m.embeds:
            if e.title:
                lines.append(f"    [Embed] {e.title}")
            if e.description:
                lines.append("    " + _ocultar(e.description).replace("\n", "\n    "))
            for f in e.fields:
                lines.append(f"    • {f.name}: {f.value}".replace("\n", " | "))
        for tx in _textos_v2(m):  # texto de las tarjetas (Components V2)
            lines.append("    " + _ocultar(tx).replace("\n", "\n    "))
        for a in m.attachments:
            lines.append(f"    [Adjunto] {a.filename}: {a.url}")
    return "\n".join(lines).encode("utf-8"), f"transcript-{numero:04d}.txt"


def _textos_v2(m: discord.Message):
    """Saca el texto de los mensajes hechos con tarjetas para que aparezca en el transcript."""
    out = []

    def rec(c):
        content = getattr(c, "content", None)  # TextDisplay
        if isinstance(content, str) and content:
            out.append(content)
        for ch in getattr(c, "children", None) or []:  # Container / Section / ActionRow
            rec(ch)

    try:
        for c in m.components:
            rec(c)
    except Exception:
        pass
    return out


CIERRE_TRAS_ENTREGA = 3600  # 1 hora
_tareas_cierre: dict = {}


def programar_cierre(bot, channel_id: int, cuando: int):
    """Cierra el ticket solo a la hora indicada (sobrevive reinicios: ver reprogramar_cierres)."""
    async def correr():
        await asyncio.sleep(max(0, cuando - time.time()))
        t = db.get_ticket(channel_id)
        canal = bot.get_channel(channel_id)
        if t and t.get("estado") == "open" and canal:
            try:
                await cerrar_ticket(canal, canal.guild.me)
            except Exception:
                logging.exception("Cierre automático falló")
        _tareas_cierre.pop(channel_id, None)
    if channel_id not in _tareas_cierre:
        _tareas_cierre[channel_id] = asyncio.get_running_loop().create_task(correr())


def reprogramar_cierres(bot):
    for t in db.todos_los_tickets():
        if t.get("estado") == "open" and t.get("cierre_auto"):
            programar_cierre(bot, t["channel_id"], t["cierre_auto"])


async def cerrar_ticket(canal: discord.TextChannel, cerrador: discord.Member):
    t = db.get_ticket(canal.id)
    data, nombre = await generar_transcript(canal, t["numero"])
    db.update_ticket(canal.id, estado="closed", cerrado_por=cerrador.id, cerrado_en=int(time.time()))
    if t.get("entrega_clave"):  # al cerrar, el cliente se lleva su acceso por DM (evita reclamos)
        try:
            u = await get_member(canal.guild, t["user_id"])
            if u:
                await u.send(embed=make_embed(
                    "🔒 Tu ticket se cerró · acá tenés tu acceso",
                    f"**Compra #{t['numero']:04d}**\n\n**Tu acceso:**\n||{t['entrega_clave']}||"
                    + (f"\n\n{t['entrega_nota']}" if t.get("entrega_nota") else "")
                    + "\n\nGuardalo en un lugar seguro. ¡Gracias por confiar en GhostWare! 👻", VERDE))
        except (discord.Forbidden, discord.HTTPException):
            pass
        db.update_ticket(canal.id, entrega_clave=None, entrega_nota=None)  # ya no se guarda
    await canal.send(view=Screen(card(
        head("🔒 " + neg("TICKET CERRADO"), "Gracias por confiar en GhostWare"),
        gap(), T("Este canal se eliminará en **5 segundos**..."), footer(), color=ROJO), timeout=None))
    await log(canal.guild, "🔒 Ticket cerrado", [
        ("Usuario", f"<@{t['user_id']}>"), ("Cerrado por", cerrador.mention),
        ("Staff a cargo", f"<@{t['reclamado_por']}>" if t.get("reclamado_por") else "Sin reclamar"),
        ("Número", f"#{t['numero']:04d}")], ROJO, file=discord.File(io.BytesIO(data), filename=nombre))
    await asyncio.sleep(5)
    try:
        await canal.delete(reason=f"Ticket cerrado por {cerrador}")
    except discord.HTTPException:
        pass


# =========================================================================== #
#  PAGOS Y ENTREGA
# =========================================================================== #
def _pay_row() -> ui.ActionRow:
    """Solo Mercado Pago y PayPal. Para sumar cripto más adelante, agregá un botón acá y "crypto" a METODOS_ACTIVOS."""
    return ui.ActionRow(
        Btn(lambda i: _elegir_pago(i, "mp"), label="Mercado Pago", emoji="💙",
            style=discord.ButtonStyle.primary, custom_id="gw:pay:mp"),
        Btn(lambda i: _elegir_pago(i, "paypal"), label="PayPal", emoji="🅿️",
            style=discord.ButtonStyle.primary, custom_id="gw:pay:paypal"),
    )


METODOS_ACTIVOS = ("mp", "paypal")


def PaymentView() -> ui.LayoutView:
    """Solo para registrar los botones de pago al iniciar el bot."""
    return Screen(_pay_row(), timeout=None)


async def enviar_resumen_compra(canal: discord.TextChannel, c: dict, actualizado: bool = False):
    items = "\n\n".join(
        f"**{l['cantidad']}x  {l['nombre']}**  ·  {l['plan']}\n-# {money(l['precio'])} c/u" for l in c["lines"])
    await send(canal, Screen(card(
        head(f"🧾 {neg('RESUMEN DE COMPRA')}", "Actualizamos tu pedido" if actualizado else "Revisá que esté todo bien",
             thumb_de_lineas(c["lines"]) or img("logo")),
        gap(),
        T(items),
        line(),
        T(_caja_totales(c)),
        T(f"## 💰 {money(c['total'])}"),
        line(),
        T(f"### 💳 {neg('¿CÓMO QUERÉS PAGAR?')}\n-# Elegí un método para ver los datos de transferencia."),
        _pay_row(),
        footer(), color=VERDE), timeout=None))


async def _elegir_pago(interaction: discord.Interaction, key: str):
    canal = interaction.channel
    t = db.get_ticket(canal.id)
    if not t or t["tipo"] != "buy":
        await interaction.response.send_message(view=aviso("Esto solo funciona en un ticket de compra."), ephemeral=True)
        return
    if interaction.user.id != t["user_id"] and not is_staff(interaction.user):
        await interaction.response.send_message(view=aviso("Este ticket no es tuyo."), ephemeral=True)
        return
    if t.get("pagado"):
        await interaction.response.send_message(view=aviso("Esta compra ya fue confirmada ✅", ok=True), ephemeral=True)
        return
    pago = db.load_config().get("pagos", {}).get(key) if key in METODOS_ACTIVOS else None
    if not pago:
        await interaction.response.send_message(view=aviso("Ese método no está configurado."), ephemeral=True)
        return

    primera_vez = not t.get("metodo")
    db.update_ticket(canal.id, metodo=pago["nombre"])
    db.set_estado(t["user_id"], "pago")

    filas = []
    for d in pago.get("datos", [])[:5]:
        async def copiar(i, valor=d["valor"]):
            await i.response.send_message(valor, ephemeral=True)  # texto plano: fácil de copiar
        filas += [ui.Section(T(f"**{d['label']}**\n`{d['valor']}`"),
                             accessory=Btn(copiar, label="Copiar", emoji="📋", style=discord.ButtonStyle.primary)),
                  gap()]

    await reply(interaction, Screen(card(
        banner(img("banner_pago")),
        head(f"{pago.get('emoji', '💳')} {neg(pago['nombre'].upper())}", f"Total a pagar  ·  **{money(t['total'])}**",
             media(pago.get("imagen")) or img("logo")),
        gap(),
        filas,
        T(f"**Titular**\n```\n{pago['titular']}\n```") if pago.get("titular") else None,
        line(),
        T(f"### 📌 {neg('SIGUIENTE PASO')}\n" + cita("Transferí el total y enviá el comprobante por acá.\n"
                                                      "Un Staff te entregará el producto al instante.")),
        footer(), color=VERDE), timeout=None), ephemeral=False)

    if primera_vez:
        await canal.send(view=Screen(card(
            T(f"### ⚠️ {neg('¡ATENCIÓN!')}\n" + cita("Verificá que estés enviando a la cuenta que aparece arriba.\n"
                                                      "Si no enviás a la cuenta correcta, **no se te entregará el producto**.")),
            footer(), color=ROJO), timeout=None))
        await canal.send(view=StaffConfirmView(t, interaction.guild, pago["nombre"]))
        await log(interaction.guild, "💳 Compra pendiente", [
            ("Usuario", f"<@{t['user_id']}>"), ("Total", money(t["total"])), ("Método", pago["nombre"]),
            ("Canal", canal.mention)])


def StaffConfirmView(ticket: dict | None = None, guild: discord.Guild | None = None,
                     metodo: str | None = None, confirmado_por: int | None = None,
                     entregado: bool = False) -> ui.LayoutView:
    """Tarjeta para el staff: Confirmar pago → Entregar producto. Sin parámetros solo registra los botones."""
    items = []
    if ticket and guild and not confirmado_por:
        items.append(T(f"{staff_mention(guild)} 🔔 **Compra pendiente**"))
    hecho = bool(confirmado_por)
    if entregado:
        titulo, sub, color = "📦 " + neg("ENTREGADO"), "Pedido completo", VERDE
    elif hecho:
        titulo, sub, color = "✅ " + neg("PAGO CONFIRMADO"), "Falta entregar el producto", VERDE
    else:
        titulo, sub, color = "🔔 " + neg("PENDIENTE"), "Solo para el Staff", VIOLETA

    detalle = None
    if ticket:
        detalle = (f"**👤 Cliente** ❯ <@{ticket['user_id']}>\n\n**💰 Total** ❯ {money(ticket['total'])}\n\n"
                   f"**💳 Método** ❯ {metodo or ticket.get('metodo') or '—'}"
                   + (f"\n\n**🙋 Confirmó** ❯ <@{confirmado_por}>" if hecho else ""))
    ayuda = ("Cuando verifiques el comprobante, confirmá el pago. Se descuenta el stock y se vacía el carrito."
             if not hecho else ("El producto ya fue entregado." if entregado else
                                "Tocá **Entregar producto** para enviarle la key o los datos de acceso al cliente."))

    items.append(card(
        head(titulo, sub),
        gap(),
        T(detalle) if detalle else None,
        gap() if ticket else None,
        T(cita(ayuda)) if ticket else None,
        gap() if ticket else None,
        ui.ActionRow(
            Btn(_confirmar_pago, label="Pago confirmado" if hecho else "Confirmar pago", emoji="✅",
                style=discord.ButtonStyle.success, custom_id="gw:t:paid", disabled=hecho),
            Btn(_entregar, label="Entregado" if entregado else "Entregar producto", emoji="📦",
                style=discord.ButtonStyle.primary, custom_id="gw:t:deliver", disabled=(not hecho) or entregado),
        ),
        footer(), color=color))
    return Screen(*items, timeout=None)


async def _confirmar_pago(interaction: discord.Interaction):
    if not await _solo_staff(interaction):
        return
    t = db.get_ticket(interaction.channel.id)
    if not t or t.get("pagado"):
        await interaction.response.send_message(view=aviso("Esta compra ya fue confirmada."), ephemeral=True)
        return

    for l in t["items"]:  # descontar stock
        db.restar_stock(l["pid"], l["cantidad"])
    db.update_ticket(interaction.channel.id, pagado=True, confirmado_por=interaction.user.id,
                     confirmado_en=int(time.time()))
    db.clear_cart(t["user_id"])  # recién ahora se vacía el carrito

    t = db.get_ticket(interaction.channel.id)
    await edit(interaction, StaffConfirmView(t, interaction.guild, t.get("metodo"), interaction.user.id), keep=True)
    await renombrar_ticket(interaction.channel, "pagado", t["user_id"], interaction.guild)
    rid = db.load_config().get("cliente_role_id")  # rol "Cliente" automático
    rol = interaction.guild.get_role(int(rid)) if rid else None
    miembro = await get_member(interaction.guild, t["user_id"]) if rol else None
    if rol and miembro:
        try:
            await miembro.add_roles(rol, reason="Compra confirmada")
        except discord.HTTPException:
            pass
    await send(interaction.channel, Screen(
        T(f"<@{t['user_id']}>"),
        card(banner(img("banner_exito")),
             head("✅ " + neg("¡PAGO CONFIRMADO!"), "Gracias por tu compra", img("logo")),
             gap(),
             T(cita(f"{interaction.user.mention} te entrega el producto en breve.")),
             footer(), color=VERDE), timeout=None))
    productos = ", ".join(f"{l['cantidad']}x {l['nombre']} ({l['plan']})" for l in t["items"])
    anunciada = await anunciar_venta(interaction.guild, t, interaction.user)
    dm_ok = await enviar_dm_resena(interaction.guild, t)
    await log(interaction.guild, "💰 Compra confirmada", [
        ("Usuario", f"<@{t['user_id']}>"), ("Producto", productos), ("Total", money(t["total"])),
        ("Método", t.get("metodo") or "—"), ("Staff", interaction.user.mention),
        ("Anuncio de compra", "✅ publicado" if anunciada else "— (sin canal)"),
        ("DM de reseña", "✅ enviado" if dm_ok else "⚠️ DMs cerrados")], VERDE)


async def _entregar(interaction: discord.Interaction):
    if not await _solo_staff(interaction):
        return
    t = db.get_ticket(interaction.channel.id)
    if not t or not t.get("pagado"):
        await interaction.response.send_message(view=aviso("Primero confirmá el pago."), ephemeral=True)
        return
    await interaction.response.send_modal(EntregaModal())


class EntregaModal(ui.Modal, title="📦 Entrega del producto"):
    datos = ui.Label(text="Key / datos de acceso",
                     description="Le llega al cliente oculta con spoiler (ticket y DM). No queda en el transcript.",
                     component=ui.TextInput(style=discord.TextStyle.paragraph, max_length=1500,
                                            placeholder="Key, usuario/contraseña, link de descarga..."))
    nota = ui.Label(text="Nota para el cliente (opcional)",
                    component=ui.TextInput(required=False, max_length=300, placeholder="Ej: ejecutá como administrador"))

    async def on_submit(self, interaction: discord.Interaction):
        t = db.get_ticket(interaction.channel.id)
        if not is_staff(interaction.user) or not t or not t.get("pagado"):
            await interaction.response.send_message(view=aviso("⛔ No se pudo registrar la entrega."), ephemeral=True)
            return
        clave = self.datos.component.value.strip().replace("||", "| |")
        nota = (self.nota.component.value or "").strip()
        cierre = int(time.time()) + CIERRE_TRAS_ENTREGA
        db.update_ticket(interaction.channel.id, entregado=True, entregado_por=interaction.user.id,
                         entregado_en=int(time.time()), cierre_auto=cierre,
                         entrega_clave=clave, entrega_nota=nota)  # se borra al cerrar
        t = db.get_ticket(interaction.channel.id)
        await edit(interaction, StaffConfirmView(t, interaction.guild, t.get("metodo"),
                                                 t.get("confirmado_por"), entregado=True), keep=True)

        tut = db.load_config().get("tutorials_channel_id")
        productos_txt = "  ·  ".join(f"{l['nombre']} ({l['plan']})" for l in t["items"])
        await send(interaction.channel, Screen(
            T(f"<@{t['user_id']}>"),
            card(banner(img("banner_exito")),
                 head("📦 " + neg("¡PEDIDO ENTREGADO!"), f"{productos_txt}  ·  por {interaction.user.display_name}", img("logo")),
                 line(),
                 T(f"### 🔑 {neg('TU ACCESO')}\n||{clave}||" + (f"\n{cita(nota)}" if nota else "")),
                 T("-# 🔒 Tocá el recuadro para verlo · no compartas tus datos con nadie"
                   + (f"  ·  📚 Tutoriales: <#{tut}>" if tut else "")),
                 line(),
                 T(f"### ⏳ {neg('CIERRE DEL TICKET')}\n" + cita(
                     f"Este ticket se cerrará automáticamente <t:{cierre}:R>.\n"
                     "Probá tu producto con calma: si algo falla, escribinos acá antes del cierre.\n"
                     "**Tu acceso también te llega por DM al cerrar**, así no lo perdés.")),
                 footer(), color=VERDE), timeout=None))
        await renombrar_ticket(interaction.channel, "entregado", t["user_id"], interaction.guild)
        programar_cierre(interaction.client, interaction.channel.id, cierre)

        try:  # copia por DM
            v = discord.ui.View()
            v.add_item(discord.ui.Button(label="Ir al ticket", style=discord.ButtonStyle.link,
                                         url=interaction.channel.jump_url))
            user = await get_member(interaction.guild, t["user_id"])
            if user:
                await user.send(embed=make_embed("📦 Tu pedido está listo",
                                                 f"**Tu acceso:**\n||{clave}||" + (f"\n\n{nota}" if nota else ""), VERDE),
                                view=v)
        except (discord.Forbidden, discord.HTTPException):
            pass  # tiene los DMs cerrados

        productos = ", ".join(f"{l['cantidad']}x {l['nombre']} ({l['plan']})" for l in t["items"])
        await log(interaction.guild, "📦 Entrega realizada", [
            ("Usuario", f"<@{t['user_id']}>"), ("Producto", productos), ("Staff", interaction.user.mention),
            ("Canal", interaction.channel.mention)], VERDE)  # la key NO se loguea


# =========================================================================== #
#  COMPROBANTE DE PAGO + ESTADO DEL TICKET
# =========================================================================== #
ESTADOS = {"pendiente": "🟡-pendiente-", "pagado": "✅-pagado-", "entregado": "📦-entregado-"}


async def renombrar_ticket(canal, estado: str, user_id: int, guild):
    """Cambia el nombre del canal según el estado. Discord limita 2 renombres cada 10 min: si no entra, se omite."""
    u = await get_member(guild, user_id)
    nombre = f"{ESTADOS[estado]}{_slug(u.name if u else str(user_id))}"[:100]
    if canal.name == nombre:
        return
    try:
        await asyncio.wait_for(canal.edit(name=nombre, reason=f"Estado del ticket: {estado}"), timeout=6)
    except (asyncio.TimeoutError, discord.HTTPException):
        pass


def _es_comprobante(a: discord.Attachment) -> bool:
    ct = (a.content_type or "").lower()
    return ct.startswith("image/") or ct == "application/pdf" or a.filename.lower().endswith(
        (".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".heic"))


def _es_imagen(a: discord.Attachment) -> bool:
    ct = (a.content_type or "").lower()
    return ct.startswith("image/") or a.filename.lower().endswith(
        (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic"))


async def _reenviar_verificacion(message: discord.Message, t: dict, adjuntos):
    """Manda las capturas del ticket de licencia al canal privado del Staff."""
    cfg = db.load_config()
    ch = message.guild.get_channel(cfg.get("verificacion_channel_id") or 0)
    if not ch:
        await message.reply(view=aviso("El canal de verificación del Staff no está configurado "
                                       "(`verificacion_channel_id`)."))
        return

    files = []
    for a in adjuntos[:5]:
        try:
            files.append(await a.to_file())
        except discord.HTTPException:
            continue
    if not files:
        await message.reply(view=aviso("No pude descargar la captura. Probá mandarla de nuevo."))
        return

    rol = cfg.get("staff_role_id")
    e = make_embed("🪪 Verificación pendiente",
                   f"**Cliente:** {message.author.mention} (`{message.author.id}`)\n"
                   f"**Ticket:** {message.channel.mention}  ·  #{t['numero']:04d}", AMARILLO)
    e.add_field(name="Capturas", value="\n".join(f.filename for f in files)[:1024], inline=False)
    e.set_image(url=f"attachment://{files[0].filename}")
    try:
        await ch.send(content=(f"<@&{rol}> " if rol else "") + "nueva captura para revisar.",
                      embed=e, files=files,
                      allowed_mentions=discord.AllowedMentions(roles=True, users=False))
    except discord.HTTPException:
        await message.reply(view=aviso("No pude reenviar la captura al Staff. Avisale a un admin."))
        return

    db.update_ticket(message.channel.id, verificacion=True, verificacion_en=int(time.time()))
    await message.reply(view=aviso("✅ Captura recibida. El Staff la revisa y te entrega tu key por acá.", ok=True))
    await log(message.guild, "🪪 Captura de verificación", [
        ("Usuario", message.author.mention), ("Canal", message.channel.mention),
        ("Archivos", len(files))], AMARILLO)


async def procesar_mensaje(message: discord.Message):
    """Comprobantes de compra y capturas de verificación de los tickets de licencia."""
    if message.author.bot or not message.guild or not message.attachments:
        return
    t = db.get_ticket(message.channel.id)
    if not t or t.get("estado") != "open" or message.author.id != t["user_id"]:
        return
    if t.get("tipo") == "license":
        adjuntos = [a for a in message.attachments if _es_imagen(a)]
        if adjuntos:
            await _reenviar_verificacion(message, t, adjuntos)
        return
    if t.get("tipo") != "buy" or t.get("pagado") or t.get("comprobante"):
        return
    adj = next((a for a in message.attachments if _es_comprobante(a)), None)
    if not adj:
        return
    db.update_ticket(message.channel.id, comprobante=True, comprobante_en=int(time.time()), comprobante_msg=message.id)
    try:
        await message.add_reaction("📨")
    except discord.HTTPException:
        pass
    await renombrar_ticket(message.channel, "pendiente", t["user_id"], message.guild)

    rol = db.load_config().get("staff_role_id")
    await send(message.channel, Screen(
        card(head(f"📨 {neg('COMPROBANTE RECIBIDO')}", f"Ticket #{t['numero']:04d}  ·  Estado: 🟡 Pendiente de verificación",
                  img("logo")),
             gap(),
             T(cita("Recibimos tu comprobante correctamente. 🙌\n"
                    "Nuestro equipo ya lo está revisando: **no necesitás hacer nada más**.\n"
                    "Te avisamos en este mismo ticket apenas se confirme el pago.")),
             line(),
             T("```\n✔ Comprobante recibido\n◔ Verificación del pago   ← estás acá\n○ Entrega de tu producto\n```"),
             T("-# ⏱ Tiempo estimado: pocos minutos  ·  Atención 24/7"),
             footer(), color=AMARILLO), timeout=None))
    if rol:
        await send(message.channel, Screen(T(f"<@&{rol}> 🔔 **Nuevo comprobante** de {message.author.mention} para verificar.")),
                   allowed_mentions=discord.AllowedMentions(roles=True, users=False))
    async def recordatorio(canal=message.channel, cid=message.channel.id, rol=rol):
        await asyncio.sleep(600)  # 10 min
        t2 = db.get_ticket(cid)
        if t2 and t2.get("estado") == "open" and not t2.get("pagado"):
            try:
                await send(canal, Screen(T((f"<@&{rol}> " if rol else "") + "⏰ **Comprobante sin verificar hace 10 minutos.**")),
                           allowed_mentions=discord.AllowedMentions(roles=True))
            except discord.HTTPException:
                pass
    asyncio.get_running_loop().create_task(recordatorio())
    await log(message.guild, "📨 Comprobante recibido", [
        ("Usuario", message.author.mention), ("Canal", message.channel.mention),
        ("Total", money(t["total"])), ("Archivo", adj.filename)], VIOLETA)


# =========================================================================== #
#  ANUNCIO DE COMPRAS Y RESEÑAS
# =========================================================================== #
SIN_PINGS = discord.AllowedMentions.none()


def _estrellas(n: int) -> str:
    n = max(0, min(5, int(n or 0)))
    return "⭐" * n + "☆" * (5 - n)


def _foto_venta(t: dict):
    """Foto del producto comprado; si no tiene, el banner de su juego."""
    for l in t.get("items", []):
        p = db.get_producto(l["pid"])
        if p:
            return media(p.get("imagen"), p.get("thumbnail")) or img_cat(p["categoria"]) or img("banner_exito")
    return img("banner_exito")


def _vista_venta(t: dict) -> ui.LayoutView:
    """Tarjeta de 'Compra aprobada' para el canal de proofs. Se edita cuando el cliente califica."""
    prods = "\n".join(f"> **{l['nombre']}** ×{l['cantidad']}  ·  {l['plan']}" for l in t.get("items", []))
    desc = max(0.0, float(t.get("subtotal") or t["total"]) - float(t["total"]))
    est = t.get("estrellas")
    calif = f"{_estrellas(est)}  **{est}/5**" if est else "```\nEsperando la calificación del cliente…\n```"
    if t.get("resena_texto"):
        calif += "\n" + cita(t["resena_texto"][:300])
    return Screen(card(
        head(f"✅ {neg('COMPRA APROBADA')}", f"Nueva venta realizada  ·  #{t['numero']:04d}", img("logo")),
        gap(),
        T(f"### 👤 {neg('COMPRADOR')}\n<@{t['user_id']}>"),
        T(f"### 🛒 {neg('PRODUCTO(S)')}\n{prods}"),
        line(),
        T(f"**💸 Monto**\n`{money(t['total'])} USD`  ·  `{ars(t['total'])}`\n\n"
          f"**💳 Método**\n{t.get('metodo') or '—'}\n\n"
          f"**🎟️ Descuento**\n`{money(desc)} USD`"),
        line(),
        T(f"**📅 Fecha**\n<t:{t.get('confirmado_en') or int(time.time())}:F>  (<t:{t.get('confirmado_en') or int(time.time())}:R>)"),
        T(f"**⭐ Calificación**\n{calif}"),
        banner(_foto_venta(t)),
        footer(), color=VERDE), timeout=None)


async def anunciar_venta(guild: discord.Guild, t: dict, staff=None) -> bool:
    """Publica la compra en el canal de proofs (proofs_channel_id)."""
    cfg = db.load_config()
    ch = guild.get_channel(cfg.get("proofs_channel_id") or cfg.get("ventas_channel_id") or 0)
    if not ch:
        return False
    try:
        msg = await send(ch, _vista_venta(db.get_ticket(t["channel_id"]) or t), allowed_mentions=SIN_PINGS)
    except discord.HTTPException:
        return False
    db.update_ticket(t["channel_id"], ventas_msg_id=msg.id, ventas_ch_id=ch.id)
    return True


async def actualizar_anuncio(guild: discord.Guild, t: dict):
    """Refresca la tarjeta de proofs con las estrellas / reseña del cliente."""
    if not (guild and t.get("ventas_msg_id")):
        return
    try:
        ch = guild.get_channel(t["ventas_ch_id"])
        msg = await ch.fetch_message(t["ventas_msg_id"])
        v = _vista_venta(t)
        await msg.edit(view=v, attachments=_files(v), allowed_mentions=SIN_PINGS)
    except (discord.HTTPException, AttributeError):
        pass


def ResenaDMView(t: dict | None = None) -> ui.LayoutView:
    """DM post-compra: calificación de 1 a 5 estrellas. Sin parámetros solo registra los botones."""
    prods = ", ".join(l["nombre"] for l in (t or {}).get("items", []))
    botones = [Btn(lambda i, n=n: _calificar(i, n), label=str(n), emoji="⭐",
                   style=discord.ButtonStyle.success if n >= 4 else discord.ButtonStyle.secondary,
                   custom_id=f"gw:rate:{n}") for n in range(1, 6)]
    return Screen(card(
        head(f"⭐ {neg('¡GRACIAS POR TU COMPRA!')}", f"Compra #{t['numero']:04d}" if t else "GhostWare", img("logo")),
        gap(),
        T(cita((f"Compraste: **{prods}**\n" if prods else "") +
               "¿Cómo calificás tu experiencia con GhostWare?\nTocá una estrella (1 = mala · 5 = excelente).")),
        gap(),
        ui.ActionRow(*botones),
        footer(), color=VIOLETA), timeout=None)


def ResenaGraciasView(t: dict | None = None, estrellas: int = 0, publicada: bool = False) -> ui.LayoutView:
    """DM después de calificar: invita a una reseña más detallada en el canal de reseñas."""
    cfg = db.load_config()
    cid = cfg.get("resenas_channel_id")
    gid = (t or {}).get("guild_id") or cfg.get("guild_id")
    canal = f"<#{cid}>" if cid else "el canal de reseñas"
    if publicada:
        cuerpo = f"¡Tu reseña fue publicada en {canal}! 💜\nGracias por ayudar a la comunidad."
    else:
        cuerpo = (f"Gracias por tu calificación: {_estrellas(estrellas)}\n\n"
                  f"¿Querés dejar una **reseña más detallada**? Escribila en {canal}: "
                  "tocá el botón y la publicamos por vos.")
    botones = [Btn(_abrir_resena, label="Escribir reseña detallada", emoji="✍️",
                   style=discord.ButtonStyle.primary, custom_id="gw:rev:write", disabled=publicada)]
    if cid and gid:
        botones.append(link_btn(f"https://discord.com/channels/{gid}/{cid}", "Ir al canal de reseñas", "📣"))
    return Screen(card(
        head(f"💜 {neg('¡GRACIAS!')}", "Tu opinión nos ayuda a mejorar", img("logo")),
        gap(), T(cita(cuerpo)), gap(), ui.ActionRow(*botones), footer(), color=VERDE), timeout=None)


async def enviar_dm_resena(guild: discord.Guild, t: dict) -> bool:
    """Manda el DM de calificación. Devuelve False si el cliente tiene los DMs cerrados."""
    user = await get_member(guild, t["user_id"])
    if not user:
        return False
    try:
        msg = await send(user, ResenaDMView(t))
    except (discord.Forbidden, discord.HTTPException):
        return False
    db.update_ticket(t["channel_id"], resena_msg_id=msg.id, guild_id=guild.id)
    return True


async def _calificar(interaction: discord.Interaction, n: int):
    t = db.ticket_por_resena_msg(interaction.message.id) if interaction.message else None
    if not t:
        await interaction.response.send_message(view=aviso("Esta encuesta ya no está disponible."), ephemeral=True)
        return
    if t.get("estrellas"):
        await interaction.response.send_message(view=aviso("Ya calificaste esta compra. ¡Gracias! 💜", ok=True),
                                                ephemeral=True)
        return
    db.update_ticket(t["channel_id"], estrellas=n, calificado_en=int(time.time()))
    t = db.get_ticket(t["channel_id"])
    await edit(interaction, ResenaGraciasView(t, n), keep=True)
    guild = interaction.client.get_guild(t.get("guild_id") or 0)
    await actualizar_anuncio(guild, t)
    if guild:
        await log(guild, "⭐ Nueva calificación", [
            ("Usuario", f"<@{t['user_id']}>"), ("Estrellas", _estrellas(n)), ("Compra", f"#{t['numero']:04d}")], VERDE)


async def _abrir_resena(interaction: discord.Interaction):
    t = db.ticket_por_resena_msg(interaction.message.id) if interaction.message else None
    if not t:
        await interaction.response.send_message(view=aviso("Esta encuesta ya no está disponible."), ephemeral=True)
        return
    if t.get("resena_texto"):
        await interaction.response.send_message(view=aviso("Ya publicaste tu reseña. ¡Gracias! 💜", ok=True),
                                                ephemeral=True)
        return
    await interaction.response.send_modal(ResenaModal())


class ResenaModal(ui.Modal, title="✍️ Tu reseña"):
    texto = ui.Label(text="Contanos tu experiencia", description="Se publica en el canal de reseñas junto a tus estrellas.",
                     component=ui.TextInput(style=discord.TextStyle.paragraph, min_length=10, max_length=800,
                                            placeholder="¿Cómo fue la compra, la atención y el producto?"))

    async def on_submit(self, interaction: discord.Interaction):
        t = db.ticket_por_resena_msg(interaction.message.id) if interaction.message else None
        if not t or t.get("resena_texto"):
            await interaction.response.send_message(view=aviso("No se pudo registrar la reseña."), ephemeral=True)
            return
        cfg = db.load_config()
        guild = interaction.client.get_guild(t.get("guild_id") or 0)
        ch = guild.get_channel(cfg.get("resenas_channel_id") or 0) if guild else None
        if not ch:
            await interaction.response.send_message(
                view=aviso("El canal de reseñas todavía no está configurado. Avisale al staff."), ephemeral=True)
            return
        texto = self.texto.component.value.strip()
        db.update_ticket(t["channel_id"], resena_texto=texto, resena_en=int(time.time()))
        t = db.get_ticket(t["channel_id"])
        prods = ", ".join(l["nombre"] for l in t.get("items", []))
        vista = Screen(card(
            head(f"⭐ {neg('NUEVA RESEÑA')}", _estrellas(t.get("estrellas") or 0), img("logo")),
            gap(),
            T(cita(texto)),
            line(),
            T(f"**👤 Cliente** ❯ <@{t['user_id']}>\n\n**📦 Producto** ❯ {prods}\n\n**🧾 Compra** ❯ #{t['numero']:04d}"),
            footer(), color=VIOLETA), timeout=None)
        try:
            await send(ch, vista, allowed_mentions=SIN_PINGS)
        except discord.HTTPException:
            db.update_ticket(t["channel_id"], resena_texto=None)  # que pueda reintentar
            await interaction.response.send_message(view=aviso("No pude publicar tu reseña. Probá de nuevo más tarde."),
                                                    ephemeral=True)
            return
        await edit(interaction, ResenaGraciasView(t, t.get("estrellas") or 0, publicada=True), keep=True)
        await actualizar_anuncio(guild, t)
        await log(guild, "📝 Reseña publicada", [("Usuario", f"<@{t['user_id']}>"), ("Estrellas", _estrellas(t.get("estrellas") or 0)),
                                                  ("Compra", f"#{t['numero']:04d}"), ("Canal", ch.mention)], VIOLETA)


# =========================================================================== #
#  PANTALLAS DE ADMIN (las usa main.py)
# =========================================================================== #
def stats_screen(s: dict) -> ui.LayoutView:
    return Screen(card(
        head(f"📊 {neg('ESTADÍSTICAS')}", "Resumen de GhostWare", img("logo")),
        gap(),
        T(f"### 🎫 {neg('TICKETS')}\n```\nTotales    {s['total']}\nAbiertos   {s['abiertos']}\nCerrados   {s['cerrados']}\n```"),
        T(f"### 📂 {neg('POR TIPO')}\n```\nCompra     {s['buy']}\nSoporte    {s['support']}\nHWID       {s['hwid']}\nLicencia   {s.get('license', 0)}\n```"),
        T(f"### 💰 {neg('VENTAS')}\n```\nConfirmadas  {s['ventas']}\nIngresos     {money(s['ingresos'])}\n```"),
        T(f"### ⭐ {neg('RESEÑAS')}\n```\nCalificaciones  {s.get('resenas', 0)}\nPromedio        {s.get('promedio', 0)} / 5\n```"),
        footer()))


def texto_screen(titulo: str, cuerpo: str, ok: bool = True, imagen: str | None = None) -> ui.LayoutView:
    return Screen(card(banner(imagen), head(titulo), gap(), T(cuerpo[:3500]), footer(),
                       color=VERDE if ok else VIOLETA))
