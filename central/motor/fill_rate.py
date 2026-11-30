"""Fill rate of the CEDIS (El Bodegón, Las Empanadas) to the branches (pure).

Definition: El Bodegón director's ("of everything the branches asked for, how
much did we actually deliver"), with the owner's decisions of 2026-11-30. The
same rules, in Spanish for the reports and dashboards, are `REGLAS`.

Which orders (`reporte_cedis.leer`, the CEDIS workbooks' reading, read-only
Odoo XML-RPC): the providers' confirmed sales orders (`sale.order`, state
sale/done, company El Bodegón / Las Empanadas) CREATED in the period (Mexico
City days). One generated from a branch purchase order
(`sale.order.auto_purchase_order_id`) is read from that `purchase.order`, each
branch from its Odoo purchases start (Wansoft `dim_company_analytical`); the
rest were captured by the CEDIS and go to a branch by delivery address or
customer (`ClienteCedis`). Orders Odoo generated from the provider side are
left out.

- **Requested = the original order:** each product's quantity when the order
  was confirmed = the line's current quantity (`purchase.order.line.product_qty`
  or `sale.order.line.product_uom_qty`) minus every quantity change recorded
  after confirming in the order's history (`mail.message` notes "Cantidad
  ordenada: old -> new", after `date_approve` / `date_order`), the CEDIS's and
  the branch's alike. Products added after confirming (notes "Línea extra con
  ...") are not part of the original order. No line is left out for being
  cut: a branch that lowers its own line after confirming still counts it.
- **Delivered:** for a branch purchase order with a validated receipt
  (`purchase.order.effective_date` set), what the branch received and
  validated: `purchase.order.line.qty_received`. Otherwise (receipt not
  validated yet, or an order captured by the CEDIS) what the CEDIS delivered:
  `sale.order.line.qty_delivered` (for a purchase order, of the sales order it
  generated, matched by product -- `reporte_cedis.producto_base`: "X Ind", the
  branch's indirect kit, is the CEDIS's "X"; codes "[...]" and "copia" ignored
  -- and unit). Each line says which (`LineaPedido.fuente`).
- **Unit and category:** the line's unit of measure (`product_uom`) and the
  product's category (`product.product.categ_id`).
- **Fill rate = sum(delivered) / sum(requested) x 100 within each unit of
  measure** (kg, Units, L...): different units are never added, so a group
  (total, provider, branch, category) has one figure per unit; a product (per
  provider and unit, its variants together), its own ratio. Lines are NOT
  capped: more delivered than requested counts as such (owner), so the fill
  rate can pass 100%.
- **Complete orders = orders whose every original line was delivered in full
  (delivered >= requested) / orders with an original line.** A partly
  delivered order never counts as fulfilled.
- **On time = branch purchase orders received on or before the committed day
  / branch purchase orders due.** Committed = `purchase.order.date_planned`
  ("Llegada esperada", which Odoo sets 0-1 day after approving); received =
  `purchase.order.effective_date` (the first validated receipt), compared by
  day (Mexico City). Not received and its day passed = late; its day not
  reached yet = pending (out). Orders captured by the CEDIS have no committed
  date and are counted apart (`Indicador.sin_fecha`).
- **Shortfalls** per product and unit: the sum over its lines of max(requested
  - delivered, 0), and its value = each line's shortfall x its unit price
  (`price_unit`, without IVA).
- **Traffic lights (owner):** green >= 98.0%, orange (amarillo) >= 95.0%, red
  below -- for the fill rate, complete orders and on time alike.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from . import semaforos
from .reporte_cedis import DatosCedis, Orden, producto_base

FILL_VERDE = Decimal("0.98")
FILL_NARANJA = Decimal("0.95")
CERO = Decimal("0")


def estado(valor) -> str | None:
    return semaforos.umbral(valor, FILL_VERDE, FILL_NARANJA, mayor_mejor=True)


def _pct(valor: Decimal) -> str:
    return f"{valor * 100:.0f}%"


_SEMAFORO = (f"Semáforo: verde desde {_pct(FILL_VERDE)}, amarillo desde {_pct(FILL_NARANJA)}, "
             f"rojo abajo de {_pct(FILL_NARANJA)}.")

# How each figure is computed and where it comes from, in Spanish, for the
# notes and help of every report or dashboard showing it (owner, 2026-11-30:
# every formula documented where it is used). Built from the constants above.
REGLAS = {
    "pedidos": "Pedidos considerados: los pedidos de venta confirmados de El Bodegón y Las Empanadas en Odoo "
               "creados en el periodo (días de CDMX). Los que vienen de una OC de sucursal se leen de esa OC (cada "
               "sucursal desde su inicio de compras en Odoo); los capturados por el CEDIS se asignan a la sucursal "
               "por dirección de entrega o cliente.",
    "fill_rate": "Fill rate = cantidad entregada / cantidad pedida x 100, sumando por unidad de medida (kg, "
                 "unidades, litros) sin mezclar unidades. Pedido = cantidad al confirmar el pedido (la línea actual "
                 "menos todos los cambios posteriores del historial de Odoo, del CEDIS o de la sucursal; las líneas "
                 "agregadas después no cuentan). Entregado = lo recibido y validado por la sucursal en su OC "
                 "(qty_received); si no hay recepción validada o el pedido lo capturó el CEDIS, lo entregado por el "
                 "CEDIS en su pedido de venta (qty_delivered). Sin tope por línea: puede pasar de 100%. "
                 + _SEMAFORO,
    "completos": "Pedidos completos = pedidos en que todas las líneas del pedido original se entregaron completas "
                 "(entregado >= pedido) / pedidos con alguna línea original x 100. Un pedido entregado en parte no "
                 "cuenta como cumplido. Pedido y entregado como en el fill rate. " + _SEMAFORO,
    "a_tiempo": "Entrega a tiempo = OC de sucursal recibidas a más tardar el día de su llegada esperada / OC de "
                "sucursal con fecha vencida x 100. Fecha comprometida = Llegada esperada de la OC (date_planned); "
                "fecha real = primera recepción validada por la sucursal (effective_date), por día. Sin recibir y "
                "con el día ya pasado cuenta como tarde; antes de su día queda pendiente. Los pedidos capturados "
                "por el CEDIS no tienen fecha comprometida y se cuentan aparte. " + _SEMAFORO,
    "faltantes": "Faltante = suma por línea de (pedido - entregado) cuando se entregó menos de lo pedido, por "
                 "producto y unidad de medida; valor = faltante x precio unitario de la línea (sin IVA). Pedido y "
                 "entregado como en el fill rate.",
    "categoria": "Fill rate por categoría: el mismo cálculo agrupado por la categoría del producto en Odoo "
                 "(categ_id), una cifra por unidad de medida.",
}


@dataclass(frozen=True)
class LineaOriginal:
    """One product and unit of the original order, with what was delivered."""
    proveedor: str
    sucursal: str
    producto: str
    base: str
    unidad: str
    categoria: str
    precio: Decimal | None
    pedida: Decimal  # at confirmation
    entregada: Decimal
    fuente: str

    @property
    def faltante(self) -> Decimal:
        return max(self.pedida - self.entregada, CERO)

    @property
    def completa(self) -> bool:
        return self.entregada >= self.pedida


def lineas_originales(orden: Orden) -> list[LineaOriginal]:
    """The original order's lines (pure): quantity now minus every change after
    confirming, per product (`producto_base`; when one product has lines in
    several units, its changes go to the first one); products added after
    confirming, and products not ordered at confirmation, are left out."""
    agregados = {producto_base(e.producto) for e in orden.extras}
    cambios = defaultdict(lambda: CERO)
    for c in orden.cantidades:
        cambios[producto_base(c.producto)] += c.diferencia
    salida, aplicados = [], set()
    for ln in orden.lineas:
        base = ln.base or producto_base(ln.producto)
        if base in agregados:
            continue
        pedida = ln.pedida - (cambios[base] if base not in aplicados else CERO)
        aplicados.add(base)
        if pedida > 0:
            salida.append(LineaOriginal(orden.proveedor, orden.sucursal, ln.producto, base, ln.unidad, ln.categoria,
                                        ln.precio, pedida, ln.entregada, ln.fuente))
    return salida


@dataclass(frozen=True)
class Fill:
    """Fill rate of a group in one unit of measure."""
    grupo: str
    unidad: str
    pedida: Decimal
    entregada: Decimal

    @property
    def fill(self) -> Decimal | None:
        return self.entregada / self.pedida if self.pedida > 0 else None

    @property
    def estado(self) -> str | None:
        return estado(self.fill)


def fill_por_unidad(grupo: str, lineas: list[LineaOriginal]) -> list[Fill]:
    pedida, entregada = defaultdict(lambda: CERO), defaultdict(lambda: CERO)
    for ln in lineas:
        pedida[ln.unidad] += ln.pedida
        entregada[ln.unidad] += ln.entregada
    return [Fill(grupo, u, pedida[u], entregada[u]) for u in sorted(pedida)]


@dataclass(frozen=True)
class Indicador:
    """Share of orders meeting a rule (complete, on time)."""
    grupo: str
    cumplen: int
    total: int  # orders the rule applies to
    sin_fecha: int = 0  # on time: orders without a committed date (CEDIS captures)
    pendientes: int = 0  # on time: not received yet, committed day not passed

    @property
    def valor(self) -> Decimal | None:
        return Decimal(self.cumplen) / Decimal(self.total) if self.total else None

    @property
    def estado(self) -> str | None:
        return estado(self.valor)


def pedidos_completos(grupo: str, ordenes: list[Orden]) -> Indicador:
    """Orders whose every original line was delivered in full."""
    lineas = [lineas_originales(o) for o in ordenes]
    con_pedido = [ls for ls in lineas if ls]
    return Indicador(grupo, sum(1 for ls in con_pedido if all(ln.completa for ln in ls)), len(con_pedido))


def a_tiempo(grupo: str, ordenes: list[Orden], leido_en: datetime | None = None) -> Indicador:
    """Branch purchase orders received (first validated receipt) on or before
    their committed arrival day."""
    cumplen = total = sin_fecha = pendientes = 0
    for o in ordenes:
        if not lineas_originales(o):
            continue
        if o.comprometida is None:
            sin_fecha += 1
        elif o.recibida_en is not None:
            total += 1
            cumplen += o.recibida_en.date() <= o.comprometida.date()
        elif leido_en is not None and leido_en.date() <= o.comprometida.date():
            pendientes += 1
        else:
            total += 1  # not received and its day has passed: late
    return Indicador(grupo, cumplen, total, sin_fecha, pendientes)


@dataclass(frozen=True)
class FillProducto:
    proveedor: str
    producto: str
    base: str
    unidad: str
    categoria: str
    pedida: Decimal
    entregada: Decimal
    faltante: Decimal  # sum of the lines' shortfalls
    valor_faltante: Decimal  # at each line's unit price
    pedidos: int  # orders with this product

    @property
    def fill(self) -> Decimal | None:
        return self.entregada / self.pedida if self.pedida > 0 else None


def por_producto(ordenes: list[Orden]) -> list[FillProducto]:
    """Every product (per provider and unit; variants together, "X Ind" = "X")
    over these orders, with its shortfall (pure)."""
    acum = {}
    for o in ordenes:
        for ln in lineas_originales(o):
            clave = (ln.proveedor, ln.base, ln.unidad)
            a = acum.setdefault(clave, dict(producto=ln.producto, categoria=ln.categoria, pedida=CERO, entregada=CERO,
                                            faltante=CERO, valor=CERO, pedidos=0))
            a["pedida"] += ln.pedida
            a["entregada"] += ln.entregada
            a["faltante"] += ln.faltante
            a["valor"] += ln.faltante * (ln.precio or CERO)
            a["pedidos"] += 1
    return sorted((FillProducto(k[0], a["producto"], k[1], k[2], a["categoria"], a["pedida"], a["entregada"],
                                a["faltante"], a["valor"], a["pedidos"]) for k, a in acum.items()),
                  key=lambda f: (f.proveedor, f.producto, f.unidad))


def faltantes(productos: list[FillProducto]) -> list[FillProducto]:
    """Products that fell short, largest value first."""
    return sorted((p for p in productos if p.faltante > 0), key=lambda p: (-p.valor_faltante, p.producto))


@dataclass(frozen=True)
class Grupo:
    nombre: str
    fill: list[Fill]  # one per unit of measure
    completos: Indicador
    a_tiempo: Indicador


def grupo(nombre: str, ordenes: list[Orden], leido_en: datetime | None = None) -> Grupo:
    lineas = [ln for o in ordenes for ln in lineas_originales(o)]
    return Grupo(nombre, fill_por_unidad(nombre, lineas), pedidos_completos(nombre, ordenes),
                 a_tiempo(nombre, ordenes, leido_en))


@dataclass(frozen=True)
class ResumenFill:
    total: Grupo
    por_proveedor: list[Grupo]
    por_sucursal: list[Grupo]
    por_categoria: list[Fill]  # grupo = category, one per unit
    productos: list[FillProducto]  # every product; `faltantes(productos)` the ones short
    sin_entrega: int  # orders with an original line and nothing delivered yet
    lineas_por_fuente: dict[str, int]  # original lines per delivered source (received / CEDIS)


def resumen(datos: DatosCedis) -> ResumenFill:
    """The fill rate of everything read: total, per provider, per branch, per
    category and per product (pure)."""
    ordenes, leido = datos.ordenes, datos.leido_en
    lineas = [ln for o in ordenes for ln in lineas_originales(o)]
    categorias = sorted({ln.categoria for ln in lineas})
    fuentes = defaultdict(int)
    for ln in lineas:
        fuentes[ln.fuente] += 1
    sin_entrega = sum(1 for o in ordenes if (ls := lineas_originales(o)) and not any(ln.entregada > 0 for ln in ls))
    return ResumenFill(
        grupo("Total", ordenes, leido),
        [grupo(p, [o for o in ordenes if o.proveedor == p], leido) for p in sorted({o.proveedor for o in ordenes})],
        [grupo(s, [o for o in ordenes if o.sucursal == s], leido) for s in datos.sucursales],
        [f for c in categorias for f in fill_por_unidad(c, [ln for ln in lineas if ln.categoria == c])],
        por_producto(ordenes),
        sin_entrega,
        dict(fuentes),
    )
