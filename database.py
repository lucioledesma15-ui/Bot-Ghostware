"""
database.py — Persistencia en archivos JSON para el bot de GhostWare.

Archivos que maneja:
  config.json     -> IDs, token, datos de pago (lo editás vos a mano)
  productos.json  -> categorías, productos, planes, precios y stock
  cupones.json    -> cupones de descuento
  data/carts.json -> carritos + "estado" de navegación de cada usuario (persistente)
  data/tickets.json -> tickets abiertos/cerrados y ventas confirmadas

Las escrituras son atómicas (se escribe a un .tmp y se reemplaza) para que
un corte de luz o un crash no te deje el JSON a medias.
"""
import json
import os
import secrets
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# En Railway: montá un Volume y poné la variable DATA_DIR=/data. Así stock, cupones, tickets
# y config sobreviven a cada deploy. Sin esa variable todo funciona igual que en tu PC.
_EXT = os.getenv("DATA_DIR")
DATA_DIR = _EXT or os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
_RAIZ = DATA_DIR if _EXT else BASE_DIR

CONFIG_PATH = os.path.join(_RAIZ, "config.json")
PRODUCTOS_PATH = os.path.join(_RAIZ, "productos.json")
CUPONES_PATH = os.path.join(_RAIZ, "cupones.json")
if _EXT:  # primera vez en el volumen: copia los archivos base del proyecto
    for _n in ("productos.json", "cupones.json"):
        if not os.path.exists(os.path.join(_RAIZ, _n)) and os.path.exists(os.path.join(BASE_DIR, _n)):
            import shutil
            shutil.copyfile(os.path.join(BASE_DIR, _n), os.path.join(_RAIZ, _n))
CARTS_PATH = os.path.join(DATA_DIR, "carts.json")
TICKETS_PATH = os.path.join(DATA_DIR, "tickets.json")


# --------------------------------------------------------------------------- #
# Helpers de bajo nivel
# --------------------------------------------------------------------------- #
def _read(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def load_config():
    """Se lee en cada uso, así podés editar config.json sin reiniciar el bot."""
    try:  # base: variable CONFIG_JSON (Railway); encima, lo que guardó el bot en config.json
        cfg = json.loads(os.getenv("CONFIG_JSON") or "{}")
    except json.JSONDecodeError:
        cfg = {}
    cfg.update(_read(CONFIG_PATH, {}))
    return cfg


# --------------------------------------------------------------------------- #
# Productos y stock
# --------------------------------------------------------------------------- #
def cargar_productos():
    return _read(PRODUCTOS_PATH, {"categorias": {}, "productos": []})


def categorias():
    return cargar_productos().get("categorias", {})


def todos_los_productos():
    return cargar_productos().get("productos", [])


def productos_de(categoria):
    return [p for p in todos_los_productos() if p["categoria"] == categoria]


def get_producto(pid):
    return next((p for p in todos_los_productos() if p["id"] == pid), None)


def get_plan(producto, nombre_plan):
    return next((pl for pl in producto["planes"] if pl["nombre"] == nombre_plan), None)


def precio_minimo(producto):
    return min(pl["precio"] for pl in producto["planes"])


def set_precio(pid, plan, precio):
    """Cambia el precio (USD) de un plan. Devuelve el precio anterior o None si no existe."""
    data = cargar_productos()
    for p in data["productos"]:
        if p["id"] == pid:
            for pl in p["planes"]:
                if pl["nombre"] == plan:
                    antes = pl["precio"]
                    pl["precio"] = float(precio)
                    pl.pop("precio_ars", None)
                    _write(PRODUCTOS_PATH, data)
                    return antes
    return None


def set_stock(pid, cantidad):
    data = cargar_productos()
    for p in data["productos"]:
        if p["id"] == pid:
            p["stock"] = max(0, int(cantidad))
            _write(PRODUCTOS_PATH, data)
            return True
    return False


def restar_stock(pid, cantidad=1):
    p = get_producto(pid)
    if p:
        set_stock(pid, p["stock"] - cantidad)


# --------------------------------------------------------------------------- #
# Cupones
# --------------------------------------------------------------------------- #
def listar_cupones():
    return _read(CUPONES_PATH, {})


def get_cupon(codigo):
    return listar_cupones().get(codigo.strip().upper())


def crear_cupon(codigo, porcentaje):
    cupones = listar_cupones()
    cupones[codigo.strip().upper()] = {"porcentaje": int(porcentaje)}
    _write(CUPONES_PATH, cupones)


def borrar_cupon(codigo):
    cupones = listar_cupones()
    if codigo.strip().upper() in cupones:
        del cupones[codigo.strip().upper()]
        _write(CUPONES_PATH, cupones)
        return True
    return False


# --------------------------------------------------------------------------- #
# Carritos y estado de navegación
# --------------------------------------------------------------------------- #
# estado ∈ {"menu", "producto", "carrito", "pago"}
def _cart_vacio():
    return {"items": [], "cupon": None, "estado": "menu"}


def get_cart(uid):
    return _read(CARTS_PATH, {}).get(str(uid), _cart_vacio())


def _save_cart(uid, cart):
    carts = _read(CARTS_PATH, {})
    carts[str(uid)] = cart
    _write(CARTS_PATH, carts)


def set_estado(uid, estado):
    cart = get_cart(uid)
    cart["estado"] = estado
    _save_cart(uid, cart)


def add_to_cart(uid, pid, plan_nombre):
    cart = get_cart(uid)
    for it in cart["items"]:
        if it["pid"] == pid and it["plan"] == plan_nombre:
            it["cantidad"] += 1
            break
    else:
        cart["items"].append({"pid": pid, "plan": plan_nombre, "cantidad": 1})
    cart["estado"] = "carrito"
    _save_cart(uid, cart)


def remove_from_cart(uid, pid, plan_nombre):
    """Quita 1 unidad de ese producto/plan (si queda en 0 se elimina la línea)."""
    cart = get_cart(uid)
    for it in cart["items"]:
        if it["pid"] == pid and it["plan"] == plan_nombre:
            it["cantidad"] -= 1
            if it["cantidad"] <= 0:
                cart["items"].remove(it)
            break
    if not cart["items"]:
        cart["cupon"] = None
    _save_cart(uid, cart)


def set_cupon(uid, codigo):
    cart = get_cart(uid)
    cart["cupon"] = codigo.strip().upper() if codigo else None
    _save_cart(uid, cart)


def clear_cart(uid):
    _save_cart(uid, _cart_vacio())


def calcular(uid):
    """Devuelve las líneas del carrito con precios ACTUALES y los totales."""
    cart = get_cart(uid)
    lines = []
    for it in cart["items"]:
        p = get_producto(it["pid"])
        if not p:
            continue
        pl = get_plan(p, it["plan"])
        if not pl:
            continue
        lines.append({
            "pid": p["id"], "nombre": p["nombre"], "plan": pl["nombre"],
            "cantidad": it["cantidad"], "precio": pl["precio"],
        })
    subtotal = sum(l["precio"] * l["cantidad"] for l in lines)

    codigo, pct = cart.get("cupon"), 0
    if codigo:
        cup = get_cupon(codigo)
        if cup:
            pct = cup["porcentaje"]
        else:
            codigo = None  # el cupón fue borrado por un admin
    descuento = round(subtotal * pct / 100, 2)
    return {
        "lines": lines, "subtotal": subtotal, "cupon": codigo,
        "porcentaje": pct, "descuento": descuento,
        "total": round(subtotal - descuento, 2),
    }


# --------------------------------------------------------------------------- #
# Tickets
# --------------------------------------------------------------------------- #
def _tdata():
    return _read(TICKETS_PATH, {"counter": 0, "tickets": {}})


def crear_ticket(channel_id, user_id, tipo):
    d = _tdata()
    d["counter"] += 1
    t = {
        "numero": d["counter"], "channel_id": channel_id, "user_id": user_id,
        "tipo": tipo, "estado": "open", "creado": int(time.time()),
        "reclamado_por": None, "metodo": None, "pagado": False,
        "items": [], "total": 0,
    }
    d["tickets"][str(channel_id)] = t
    _write(TICKETS_PATH, d)
    return t


def todos_los_tickets():
    return list(_tdata()["tickets"].values())


def get_ticket(channel_id):
    return _tdata()["tickets"].get(str(channel_id))


def update_ticket(channel_id, **campos):
    d = _tdata()
    t = d["tickets"].get(str(channel_id))
    if t:
        t.update(campos)
        _write(TICKETS_PATH, d)
    return t


def ticket_abierto_de(user_id, tipo):
    for t in _tdata()["tickets"].values():
        if t["user_id"] == user_id and t["tipo"] == tipo and t["estado"] == "open":
            return t
    return None


def ticket_abierto_de_usuario(user_id):
    """Cualquier ticket abierto del usuario, sin importar el tipo (el más nuevo)."""
    abiertos = [t for t in _tdata()["tickets"].values()
                if t["user_id"] == user_id and t["estado"] == "open"]
    return max(abiertos, key=lambda t: t["creado"], default=None)


def compras_de(user_id, limite=5):
    """Compras confirmadas de un usuario, las más nuevas primero."""
    ts = [t for t in _tdata()["tickets"].values() if t["user_id"] == user_id and t.get("pagado")]
    ts.sort(key=lambda t: t.get("confirmado_en") or t["creado"], reverse=True)
    return ts[:limite]


def ticket_por_resena_msg(msg_id):
    """Compra a la que pertenece un mensaje de reseña enviado por DM."""
    for t in _tdata()["tickets"].values():
        if t.get("resena_msg_id") == msg_id:
            return t
    return None


def stats():
    ts = list(_tdata()["tickets"].values())
    ventas = [t for t in ts if t.get("pagado")]
    cal = [t["estrellas"] for t in ts if t.get("estrellas")]
    return {
        "resenas": len(cal),
        "promedio": round(sum(cal) / len(cal), 1) if cal else 0,
        "total": len(ts),
        "abiertos": sum(1 for t in ts if t["estado"] == "open"),
        "cerrados": sum(1 for t in ts if t["estado"] == "closed"),
        "buy": sum(1 for t in ts if t["tipo"] == "buy"),
        "support": sum(1 for t in ts if t["tipo"] == "support"),
        "hwid": sum(1 for t in ts if t["tipo"] == "hwid"),
        "license": sum(1 for t in ts if t["tipo"] == "license"),
        "ventas": len(ventas),
        "ingresos": round(sum(t.get("total", 0) for t in ventas), 2),
    }


# --------------------------------------------------------------------------- #
# Imágenes (se cargan con /admin_imagen, sin tocar los JSON a mano)
# --------------------------------------------------------------------------- #
def set_config_imagen(clave, url):
    cfg = load_config()
    cfg.setdefault("imagenes", {})[clave] = url
    _write(CONFIG_PATH, cfg)


def set_pago_imagen(metodo, url):
    cfg = load_config()
    if metodo not in cfg.get("pagos", {}):
        return False
    cfg["pagos"][metodo]["imagen"] = url
    _write(CONFIG_PATH, cfg)
    return True


def set_producto_campo(pid, campo, valor):
    data = cargar_productos()
    for p in data["productos"]:
        if p["id"] == pid:
            p[campo] = valor
            _write(PRODUCTOS_PATH, data)
            return True
    return False


def add_galeria(pid, url):
    data = cargar_productos()
    for p in data["productos"]:
        if p["id"] == pid:
            g = [u for u in p.get("galeria", []) if u]
            g.append(url)
            p["galeria"] = g[:3]  # imagen principal + 3 = cuadrícula de 4
            _write(PRODUCTOS_PATH, data)
            return True
    return False


def set_categoria_campo(cat, campo, valor):
    data = cargar_productos()
    if cat in data["categorias"]:
        data["categorias"][cat][campo] = valor
        _write(PRODUCTOS_PATH, data)
        return True
    return False


def limpiar_imagenes_config():
    """Vacía config.json -> "imagenes" para que el bot use los archivos de la carpeta imagenes/."""
    cfg = load_config()
    cfg["imagenes"] = {k: "" for k in (cfg.get("imagenes") or {})}
    _write(CONFIG_PATH, cfg)


# --------------------------------------------------------------------------- #
# Licencias / keys (data/licenses.json)
# --------------------------------------------------------------------------- #
LICENCIAS_PATH = os.path.join(DATA_DIR, "licencias.json")

# Sin O/0/I/1: las keys se dictan o se copian a mano sin ambigüedad.
_KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def nueva_key():
    return "GW-" + "-".join("".join(secrets.choice(_KEY_ALPHABET) for _ in range(4)) for _ in range(3))


def _licdata():
    return _read(LICENCIAS_PATH, {"keys": {}})


def _guardar_lic(data):
    _write(LICENCIAS_PATH, data)


def _key_unica(existentes):
    key = nueva_key()
    while key in existentes:
        key = nueva_key()
    return key


def agregar_stock(producto, cantidad):
    """Crea `cantidad` keys sin dueño. Devuelve la lista de keys creadas."""
    d = _licdata()
    creadas = []
    for _ in range(int(cantidad)):
        key = _key_unica(d["keys"])
        d["keys"][key] = {
            "producto": producto, "user_id": None, "duracion": None, "expira": None,
            "creada": int(time.time()), "entregada": None, "staff": None,
            "ticket": None, "sincronizada": False,
        }
        creadas.append(key)
    _guardar_lic(d)
    return creadas


def entregar_licencia(producto, user_id, duracion, expira, staff_id, ticket_id=None):
    """Usa una key en stock del producto o genera una nueva, y la marca como entregada."""
    d = _licdata()
    key = next((k for k, v in d["keys"].items() if v["producto"] == producto and not v["user_id"]), None)
    if key is None:
        key = _key_unica(d["keys"])
        d["keys"][key] = {"producto": producto, "creada": int(time.time())}
    d["keys"][key].update({
        "user_id": user_id, "duracion": duracion, "expira": expira,
        "entregada": int(time.time()), "staff": staff_id, "ticket": ticket_id,
        "sincronizada": False,
    })
    _guardar_lic(d)
    return key


def resumen_licencias():
    """(por_producto, últimas entregas) para /stock."""
    d = _licdata()
    por_producto = {}
    for v in d["keys"].values():
        fila = por_producto.setdefault(v["producto"], {"disponibles": 0, "entregadas": 0, "total": 0})
        fila["total"] += 1
        if v.get("user_id"):
            fila["entregadas"] += 1
        else:
            fila["disponibles"] += 1
    entregadas = [{"key": k, **v} for k, v in d["keys"].items() if v.get("user_id")]
    entregadas.sort(key=lambda x: x.get("entregada") or 0, reverse=True)
    return por_producto, entregadas[:10]


def licencias_sin_sincronizar():
    return [{"key": k, **v} for k, v in _licdata()["keys"].items()
            if v.get("user_id") and not v.get("sincronizada")]


def marcar_sincronizada(key):
    d = _licdata()
    if key in d["keys"]:
        d["keys"][key]["sincronizada"] = True
        _guardar_lic(d)


def get_licencia(key):
    return _licdata()["keys"].get(key)
