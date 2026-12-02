"""PD-06 · Cuotas, borradores por lotes, cobros y precios."""

import io
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from gestion import models as m
from gestion import services as sv

from .base import Escenario


class Cuotas(Escenario):
    def setUp(self):
        self.periodo = sv.primer_dia(timezone.localdate())
        self.clientes = [self.cliente(f"c{i}", modalidad=self.mod1 if i % 2 else self.mod2) for i in range(5)]
        m.Cliente.objects.create(nombre="Sin modalidad")
        m.Cliente.objects.create(nombre="Baja", modalidad=self.mod1, activo=False)

    def test_sin_duplicados_por_cliente_y_periodo(self):
        self.assertEqual(sv.generar_cuotas(self.periodo), (5, 0))
        self.assertEqual(sv.generar_cuotas(self.periodo), (0, 5))
        self.assertEqual(m.Cuota.objects.filter(periodo=self.periodo).count(), 5)
        self.assertEqual(m.Cuota.objects.filter(modalidad=self.mod2).first().importe, Decimal("80"))

    def test_lote_crea_un_borrador_por_cuota(self):
        sv.generar_cuotas(self.periodo)
        lote = sv.generar_borradores(self.periodo, self.u_adm)
        self.assertEqual(lote.num_borradores, 5)
        self.assertEqual(lote.total, Decimal("50") * 2 + Decimal("80") * 3)
        refs = list(m.FacturaBorrador.objects.values_list("referencia", flat=True))
        self.assertEqual(len(set(refs)), 5)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.generar_borradores(self.periodo)  # no hay cuotas sin borrador: no se duplica
        # Una cuota nueva genera un segundo lote con numeración correlativa
        nuevo = self.cliente("tarde")
        sv.generar_cuotas(self.periodo)
        lote2 = sv.generar_borradores(self.periodo)
        self.assertEqual(lote2.num_borradores, 1)
        self.assertTrue(lote2.borradores.first().referencia.endswith("0006"))

    def test_csv_marca_sin_validez_fiscal(self):
        sv.generar_cuotas(self.periodo)
        lote = sv.generar_borradores(self.periodo)
        buf = io.StringIO()
        sv.exportar_lote_csv(lote, buf)
        lineas = buf.getvalue().strip().splitlines()
        self.assertEqual(len(lineas), 6)
        self.assertTrue(all("SIN VALIDEZ FISCAL" in l for l in lineas[1:]))

    def test_programar_cobro(self):
        sv.generar_cuotas(self.periodo)
        cuotas = list(m.Cuota.objects.all())
        hoy = timezone.localdate()
        self.assertEqual(sv.programar_cobro(cuotas, hoy + timedelta(days=3)), 5)
        self.assertEqual(m.RegistroCambio.objects.filter(accion="Programar cobro").count(), 5)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.programar_cobro(cuotas, hoy - timedelta(days=1))
        sv.marcar_pagada(cuotas[0])
        cuotas[0].refresh_from_db()
        with self.assertRaises(sv.ReglaNegocioError):
            sv.programar_cobro([cuotas[0]], hoy + timedelta(days=5))

    def test_remesa_simulada_agrupa_pendientes(self):
        sv.generar_cuotas(self.periodo)
        sv.marcar_pagada(m.Cuota.objects.first())
        grupos = sv.simular_remesa(self.periodo)
        self.assertEqual(sum(len(g["cuotas"]) for g in grupos), 4)


class Precios(Escenario):
    def test_solo_direccion_aprueba(self):
        s = sv.solicitar_cambio_precio(self.mod1, Decimal("60"), self.u_adm)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.resolver_cambio_precio(s, True, self.u_adm)
        self.mod1.refresh_from_db()
        self.assertEqual(self.mod1.precio_mensual, Decimal("50"))
        sv.resolver_cambio_precio(s, True, self.u_dir)
        self.mod1.refresh_from_db()
        self.assertEqual(self.mod1.precio_mensual, Decimal("60"))

    def test_una_solicitud_pendiente_por_modalidad(self):
        sv.solicitar_cambio_precio(self.mod1, Decimal("60"), self.u_adm)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.solicitar_cambio_precio(self.mod1, Decimal("65"), self.u_adm)
