"""CEDIS metrics: fill rate to the branches and the top-20 input inflation."""

from datetime import date, datetime
from decimal import Decimal as D

from django.test import SimpleTestCase

from .motor import fill_rate as fr
from .motor import inflacion_insumos as ii
from .motor import reporte_cedis as rc
from .motor.comparativos import NARANJA, ROJO, VERDE
from .motor.periodo import Periodo, TipoPeriodo

AHORA = datetime(2026, 11, 10, 9, 0)


def _orden(nombre, lineas, cantidades=(), extras=(), sucursal="Acoxpa", proveedor=rc.BODEGON, comprometida=None,
           recibida_en=None):
    """lineas: (product, quantity now, delivered, unit[, price])."""
    o = rc.Orden(nombre, sucursal, proveedor, "purchase", AHORA, AHORA, D("0"))
    o.lineas = [rc.LineaPedido(p, D(q), D(e), rc.producto_base(p), u, "Cat " + u, D(resto[0]) if resto else None,
                               rc.RECIBIDO_SUCURSAL) for p, q, e, u, *resto in lineas]
    o.cantidades = [rc.CambioCantidad(AHORA, "u", p, D(a), D(n), None, quien) for p, a, n, quien in cantidades]
    o.extras = [rc.LineaExtra(AHORA, "u", p, None, None, None, quien) for p, quien in extras]
    o.comprometida, o.recibida_en = comprometida, recibida_en
    return o


class ProductoBaseTests(SimpleTestCase):
    def test_variantes_del_mismo_producto(self):
        base = rc.producto_base("Contenedor Kraft 45x33.5 cm")
        for variante in ("Contenedor Kraft 45x33.5 cm Ind", "[5100-1] Contenedor  kraft 45x33.5 cm",
                         "Contenedor Kraft 45x33.5 cm copia", "Contenedor Kraft 45x33.5 cm (copia)"):
            self.assertEqual(rc.producto_base(variante), base)
        self.assertNotEqual(rc.producto_base("Salsa Inglesa 2.2 Lt Ind"), rc.producto_base("Salsa Tipo Inglesa 3.9 Lt Ind"))


def _oc(orden, pid, nombre, qty, recibida, uom="Units", precio=10):
    return {"order_id": [orden, f"P{orden}"], "product_id": [pid, nombre], "name": "", "product_qty": qty,
            "qty_received": recibida, "price_unit": precio, "product_uom": [1, uom]}


def _so(orden, pid, nombre, qty, entregada, uom="Units", precio=10):
    return {"order_id": [orden, f"S{orden}"], "product_id": [pid, nombre], "name": "", "product_uom_qty": qty,
            "qty_delivered": entregada, "price_unit": precio, "product_uom": [1, uom]}


class LineasPedidoTests(SimpleTestCase):
    def test_recibido_por_la_sucursal_o_entregado_por_el_cedis(self):
        oc = [_oc(1, 7705, "Contenedor Kraft 45x33.5 cm Ind", 200, 150), _oc(2, 7705, "Contenedor Kraft 45x33.5 cm Ind", 100, 0),
              _oc(2, 60, "Queso Gouda", 5, 0, "kg")]
        so = [_so(9, 7705, "Contenedor Kraft 45x33.5 cm Ind", 200, 200), _so(10, 4810, "Contenedor Kraft 45x33.5 cm", 100, 90),
              _so(10, 60, "Queso Gouda", 5, 4.5, "kg"),
              _so(8, 5, "Chorizo", 4.7, 4.7, "kg"), _so(8, 5, "Chorizo", 1, 0, "kg")]
        salida = rc.lineas_pedido(oc, so, {1: 9, 2: 10}, recibidas={1}, categorias={5: "Embutidos"})
        # validated receipt: what the branch received
        self.assertEqual([(l.entregada, l.fuente) for l in salida[("oc", 1)]], [(D("150"), rc.RECIBIDO_SUCURSAL)])
        # no validated receipt: what the CEDIS delivered, by product base and unit ("X Ind" = "X")
        self.assertEqual([(l.producto, l.unidad, l.entregada, l.fuente) for l in salida[("oc", 2)]],
                         [("Contenedor Kraft 45x33.5 cm Ind", "Units", D("90"), rc.ENTREGADO_CEDIS),
                          ("Queso Gouda", "kg", D("4.5"), rc.ENTREGADO_CEDIS)])
        chorizo = salida[("so", 8)]
        self.assertEqual([(l.pedida, l.entregada, l.unidad, l.categoria, l.precio) for l in chorizo],
                         [(D("5.7"), D("4.7"), "kg", "Embutidos", D("10"))])
        self.assertEqual(salida[("oc", 2)][1].categoria, rc.SIN_CATEGORIA)
        self.assertNotIn(("so", 9), salida)  # read through its purchase order


class FillRateTests(SimpleTestCase):
    def test_lo_pedido_es_lo_de_la_confirmacion(self):
        o = _orden("P1", [("Queso Gouda", "8", "8", "kg"), ("Chorizo", "5", "5", "kg"), ("Pan", "10", "10", "Units"),
                          ("Sal", "0", "0", "kg")],
                   cantidades=[("Queso Gouda", "10", "8", rc.CEDIS),  # cut by the CEDIS: 10 requested
                               ("Chorizo", "3", "5", rc.SUCURSAL),  # raised by the branch: 3 requested
                               ("Sal", "2", "0", rc.SUCURSAL)],  # cut by the branch: 2 requested, none delivered
                   extras=[("Pan", rc.CEDIS)])  # added after confirming: not in the original order
        self.assertEqual([(l.producto, l.pedida, l.entregada) for l in fr.lineas_originales(o)],
                         [("Queso Gouda", D("10"), D("8")), ("Chorizo", D("3"), D("5")), ("Sal", D("2"), D("0"))])

    def test_por_unidad_sin_tope_y_productos(self):
        ordenes = [_orden("P1", [("Queso Gouda Ind", "10", "8", "kg", "150"), ("Chorizo", "5", "6", "kg"),
                                 ("Servilleta", "1000", "500", "Units", "2")]),
                   _orden("P2", [("Queso Gouda", "10", "10", "kg", "150")], sucursal="Tepeyac"),
                   _orden("S3", [("Empanada de Carne", "100", "90", "Units", "29")], proveedor=rc.EMPANADAS)]
        r = fr.resumen(rc.DatosCedis(date(2026, 11, 9), date(2026, 11, 15), ordenes, ["Acoxpa", "Tepeyac"], {}, 0))
        # within each unit; a surplus (Chorizo 6 of 5) is not capped
        self.assertEqual([(f.unidad, f.fill) for f in r.total.fill], [("Units", D("590") / D("1100")), ("kg", D("24") / D("25"))])
        self.assertEqual([(f.unidad, f.fill) for f in r.por_sucursal[1].fill], [("kg", D("1"))])
        gouda = next(p for p in r.productos if p.base == "queso gouda")
        self.assertEqual((gouda.pedida, gouda.entregada, gouda.faltante, gouda.valor_faltante, gouda.pedidos),
                         (D("20"), D("18"), D("2"), D("300"), 2))
        self.assertEqual([p.producto for p in fr.faltantes(r.productos)], ["Servilleta", "Queso Gouda Ind", "Empanada de Carne"])
        self.assertEqual([(f.grupo, f.unidad) for f in r.por_categoria], [("Cat Units", "Units"), ("Cat kg", "kg")])
        self.assertEqual(r.lineas_por_fuente, {rc.RECIBIDO_SUCURSAL: 5})
        # complete orders: only Tepeyac's (a partly delivered order never counts)
        self.assertEqual((r.total.completos.cumplen, r.total.completos.total), (1, 3))

    def test_a_tiempo(self):
        dia = lambda d: datetime(2026, 11, d, 10, 0)  # noqa: E731
        ordenes = [_orden("P1", [("A", "1", "1", "kg")], comprometida=dia(10), recibida_en=dia(10)),  # on time
                   _orden("P2", [("A", "1", "1", "kg")], comprometida=dia(10), recibida_en=dia(11)),  # late
                   _orden("P3", [("A", "1", "0", "kg")], comprometida=dia(10)),  # not received, day passed: late
                   _orden("P4", [("A", "1", "0", "kg")], comprometida=dia(20)),  # not received yet: pending
                   _orden("S5", [("A", "1", "1", "kg")])]  # CEDIS capture: no committed date
        i = fr.a_tiempo("Total", ordenes, leido_en=dia(15))
        self.assertEqual((i.cumplen, i.total, i.sin_fecha, i.pendientes, i.valor), (1, 3, 1, 1, D(1) / D(3)))
        self.assertEqual(i.estado, ROJO)

    def test_reglas_documentadas(self):
        """Every indicator carries its rule text, with the thresholds of the code."""
        self.assertEqual(set(fr.REGLAS), {"pedidos", "fill_rate", "completos", "a_tiempo", "faltantes", "categoria"})
        for clave in ("fill_rate", "completos", "a_tiempo"):
            self.assertIn("verde desde 98%, amarillo desde 95%", fr.REGLAS[clave])
        self.assertIn("qty_received", fr.REGLAS["fill_rate"])
        self.assertIn("date_planned", fr.REGLAS["a_tiempo"])

    def test_semaforo(self):
        self.assertEqual([fr.estado(D(v)) for v in ("1.02", "0.98", "0.979", "0.95", "0.9499")],
                         [VERDE, VERDE, NARANJA, NARANJA, ROJO])
        self.assertIsNone(fr.estado(None))
        self.assertIsNone(fr.pedidos_completos("Vacío", []).valor)


class InflacionInsumosTests(SimpleTestCase):
    def test_top_por_gasto_y_laspeyres(self):
        en_ventana = {k: ii.Compra(k, n, D(g), D("1")) for k, n, g in
                      (("a", "Rib Eye", "300"), ("b", "Arrachera", "200"), ("c", "Sal", "1"), ("d", "Lomo", "100"))}
        actual = {"a": ii.Compra("a", "Rib Eye", D("1100"), D("10")), "b": ii.Compra("b", "Arrachera", D("400"), D("2")),
                  "d": ii.Compra("d", "Lomo", D("50"), D("1"))}
        anterior = {"a": ii.Compra("a", "Rib Eye", D("2000"), D("20")), "b": ii.Compra("b", "Arrachera", D("800"), D("5"))}
        p = Periodo.bloque(TipoPeriodo.MES, 2026, 10)
        self.assertEqual(ii.top(en_ventana, 3), ["a", "b", "d"])
        r = ii.construir(p, p.mismo_periodo_anio_anterior(), ii.ventana(p.desde), en_ventana, actual, anterior)
        # Laspeyres over the inputs with both prices: (110x20 + 200x5) / (100x20 + 160x5) - 1
        self.assertEqual(r.inflacion, D(110 * 20 + 200 * 5) / D(100 * 20 + 160 * 5) - 1)
        self.assertEqual(r.sin_comparar, ["Lomo", "Sal"])
        self.assertEqual(r.filas[0].variacion, D("0.1"))

    def test_ventana_de_12_meses(self):
        self.assertEqual(ii.ventana(date(2026, 10, 1)), (date(2025, 10, 1), date(2026, 9, 30)))
        self.assertEqual(ii.ventana(date(2026, 11, 9)), (date(2025, 11, 9), date(2026, 11, 8)))

    def test_semaforo_contra_el_inpc(self):
        inpc = D("0.0345")
        self.assertEqual([ii.estado(D(v), inpc) for v in ("-0.03", "0.0345", "0.0545", "0.0546")],
                         [VERDE, VERDE, NARANJA, ROJO])
        self.assertIsNone(ii.estado(None, inpc))
        self.assertIsNone(ii.estado(D("0.01"), None))

    def test_inpc_del_mes_o_el_ultimo_publicado(self):
        serie = {date(2025, 9, 1): D("100"), date(2026, 9, 1): D("103.45")}
        self.assertEqual(ii.inpc_referencia(serie, date(2026, 10, 31)), (date(2026, 9, 1), D("103.45") / D("100") - 1))
        self.assertIsNone(ii.inpc_referencia(serie, date(2027, 3, 31)))  # more than 3 months back
