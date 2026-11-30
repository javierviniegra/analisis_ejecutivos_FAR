"""Fill rate of the CEDIS (El Bodegón, Las Empanadas) to the branches (pure).

Definition: El Bodegón director's ("of everything the branches asked for, how
much did we actually deliver"), with the owner's decisions of 2026-11-30:

- **Requested = the original order:** each product's quantity when the order
  was confirmed. No change after confirming moves it (neither the CEDIS's nor
  the branch's): the order's current quantity minus every change recorded in
  its history (`reporte_cedis` reads them). Lines added after confirming
  (extra lines) are not part of the original order.
- **Delivered = what the branch received and validated** (purchase line
  `qty_received`) for a branch purchase order with a validated receipt;
  otherwise (receipt not validated yet, orders captured by the CEDIS) what the
  CEDIS delivered (sales line `qty_delivered`). Each line says which
  (`LineaPedido.fuente`).
- **Fill rate = sum(delivered) / sum(requested) within each unit of measure**
  (kg, pieces, litres...): different units are never added, so a group (total,
  provider, branch, category) has one figure per unit; a product, its own
  ratio. Lines are NOT capped: more delivered than requested counts as such
  (owner), so the fill rate can pass 100%.
- **Complete orders:** orders whose every original line was delivered in full
  (a partly delivered order never counts as fulfilled).
- **On time:** branch purchase orders whose first validated receipt is on or
  before the committed arrival day (`date_planned`, "Llegada esperada"); orders
  captured by the CEDIS have no committed date and are counted apart; an order
  not received yet is late once its day has passed (pending before).
- **Shortfalls** per product and unit: requested - delivered of each line that
  fell short, and its value at the line's unit price.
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
