import json
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from django.urls import reverse

from gestion import models as m
from gestion import services as sv

from .base import Escenario


class RecorridosP3(Escenario):
    momento = datetime(2026, 3, 11, 9, 0, tzinfo=ZoneInfo("Atlantic/Canary"))

    def setUp(self):
        self.enterContext(patch("django.utils.timezone.now", return_value=self.momento))

    def sesion_en(self, horas, **kwargs):
        return self.sesion(self.momento + timedelta(hours=horas), **kwargs)

    def test_agenda_muestra_fecha_docente_nivel_capacidad_y_reservas_guardadas(self):
        sesion = self.sesion_en(1)
        self.reservar(self.cliente("Agenda"), sesion)
        self.client.force_login(self.u_adm)
        respuesta = self.client.get(reverse("agenda"))
        self.assertContains(respuesta, "10:00")
        self.assertContains(respuesta, "Docente Uno")
        self.assertContains(respuesta, "Inicial")
        self.assertContains(respuesta, "1/8")
        detalle = self.client.get(reverse("sesion_detalle", args=[sesion.pk]))
        self.assertContains(detalle, "1 de 8 plazas ocupadas")
        self.assertContains(detalle, "Agenda")

    def test_edicion_web_en_lote_con_origenes_distintos_y_rechazo_completo(self):
        self.client.force_login(self.u_adm)
        sesion1 = self.sesion_en(24)
        sesion2 = self.sesion_en(25, docente=self.doc2)
        sesiones = (sesion1, sesion2)
        url = reverse("cambio_masivo")
        self.assertRedirects(self.client.post(reverse("sesiones_gestion"), {
            "accion": "editar", "sesion": [s.pk for s in sesiones],
        }), url)
        datos = {"accion": "previsualizar", "nuevo_docente": self.doc3.pk}
        self.assertFalse(self.client.post(url, datos).context["hay_conflictos"])
        versiones = {f"v_{s.pk}": s.version for s in sesiones}
        datos["accion"] = "aplicar"

        choque = self.sesion_en(25.25, docente=self.doc3)
        rechazado = self.client.post(url, {**datos, **versiones})
        self.assertContains(rechazado, "no se ha aplicado ningún cambio")
        self.assertEqual(list(m.Sesion.objects.filter(pk__in=[s.pk for s in sesiones])
                              .order_by("pk").values_list("docente_id", "version")),
                         [(self.doc1.pk, 1), (self.doc2.pk, 1)])

        choque.delete()
        aprobado = self.client.post(url, {**datos, **versiones}, follow=True)
        self.assertContains(aprobado, "Lote aplicado: 2 sesiones")
        self.assertEqual(m.Sesion.objects.filter(pk__in=[s.pk for s in sesiones], docente=self.doc3, version=2).count(), 2)

    def test_cancelacion_voluntaria_web_y_sus_cinco_limites(self):
        persona = self.cliente("Voluntaria", con_usuario=True)
        self.client.force_login(persona.usuario)
        for horas, minutos, esperado in ((11, 0, 0), (11, 59, 0), (12, 0, 1), (12, 1, 1), (13, 0, 1)):
            with self.subTest(horas=horas, minutos=minutos):
                s = self.sesion(self.momento + timedelta(hours=horas, minutes=minutos))
                r = self.reservar(persona, s)
                url = reverse("reserva_cancelar", args=[r.pk])
                consulta = self.client.get(url)
                self.assertEqual(consulta.context["recuperable"], bool(esperado))
                self.client.post(url)
                r.refresh_from_db()
                self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA)
                self.assertEqual(r.antelacion_cancelacion_min, horas * 60 + minutos)
                self.assertEqual(m.Recuperacion.objects.filter(sesion_origen=s).count(), esperado)
                self.assertEqual(bool(r.recuperacion_cancelacion_id), bool(esperado))
                if horas == 12 and minutos == 0:
                    self.assertContains(self.client.post(url, follow=True), "La reserva no está confirmada")
                    self.assertEqual(m.Recuperacion.objects.filter(sesion_origen=s).count(), 1)

    def test_cancelacion_desde_ficha_se_registra_como_causa_del_centro(self):
        persona = self.cliente("Reserva afectada", con_usuario=True)
        sesion = self.sesion_en(1)
        reserva = self.reservar(persona, sesion)
        otra = self.reservar(self.cliente("Otra reserva"), sesion)
        ficha = reverse("cliente_detalle", args=[persona.pk])
        cancelar = reverse("reserva_cancelar", args=[reserva.pk])

        self.client.force_login(self.u_adm)
        confirmacion = self.client.get(cancelar, {"next": ficha})
        respuesta = self.client.post(cancelar, {"next": ficha}, follow=True)

        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, m.Reserva.Estado.CANCELADA_CENTRO)
        self.assertEqual(reserva.antelacion_cancelacion_min, 60)
        credito = reserva.recuperacion_cancelacion
        self.assertEqual(credito.motivo, m.Recuperacion.Motivo.CAUSA_CENTRO)
        self.assertTrue(credito.vigente)
        self.assertContains(confirmacion, "El cliente tendrá una recuperación")
        self.assertRedirects(respuesta, ficha)
        self.assertContains(respuesta, "Cancelada por el centro")
        self.assertContains(respuesta, "El cliente tiene una recuperación disponible")
        self.assertTrue(m.RegistroCambio.objects.filter(
            usuario=self.u_adm, accion="Cancelación por el centro", objeto="Reserva", objeto_id=str(reserva.pk),
        ).exists())

        otra.refresh_from_db()
        sesion.refresh_from_db()
        self.assertEqual(otra.estado, m.Reserva.Estado.CONFIRMADA)
        self.assertEqual(sesion.estado, m.Sesion.Estado.PUBLICADA)
        self.assertContains(self.client.post(cancelar, follow=True), "La reserva no está confirmada")
        self.assertEqual(m.Recuperacion.objects.filter(sesion_origen=sesion).count(), 1)

        self.client.force_login(persona.usuario)
        portal = self.client.get(reverse("mis_reservas"))
        self.assertContains(portal, "Cancelada por el centro")
        self.assertContains(portal, "Cancelación por el centro")

    def test_umbral_de_12_horas_en_el_cambio_de_hora_de_canarias(self):
        canarias = ZoneInfo("Atlantic/Canary")
        momento = datetime(2026, 3, 28, 18, 0, tzinfo=canarias)
        inicio = datetime(2026, 3, 29, 7, 0, tzinfo=canarias)
        reserva = self.reservar(self.cliente("Cambio de hora"), self.sesion(inicio))
        cancelada, credito = sv.cancelar_reserva(reserva, momento=momento)
        self.assertEqual(cancelada.antelacion_cancelacion_min, 720)
        self.assertIsNotNone(credito)

    def test_ausencia_sin_sustituto_a_una_hora_compensa_todas_las_reservas_activas(self):
        s = self.sesion_en(1)
        self.sesion_en(1, docente=self.doc2)
        r1 = self.reservar(self.cliente("Confirmada"), s)
        r2 = self.reservar(self.cliente("Ausente"), s)
        r2.estado = m.Reserva.Estado.NO_ASISTIDA
        r2.save(update_fields=["estado"])
        inactiva = self.reservar(self.cliente("Trasladada"), s)
        inactiva.estado = m.Reserva.Estado.TRASLADADA
        inactiva.save(update_fields=["estado"])
        incidencia = sv.registrar_incidencia(self.doc1, self.momento, self.momento + timedelta(hours=3), "Asunto personal")
        afectada = incidencia.afectadas.get(sesion=s)
        self.client.force_login(self.u_adm)
        detalle = self.client.get(reverse("incidencia_detalle", args=[incidencia.pk]))
        self.assertEqual(detalle.context["filas"][0]["disponibles"], [])
        self.assertTrue(afectada.urgente)
        res = self.client.post(reverse("afectada_resolver", args=[afectada.pk, "cancelar"]), follow=True)
        self.assertContains(res, "Reservas compensadas: 2")
        s.refresh_from_db()
        inactiva.refresh_from_db()
        self.assertEqual(s.motivo_cancelacion, m.Sesion.MotivoCancelacion.AUSENCIA_DOCENTE)
        self.assertEqual(inactiva.estado, m.Reserva.Estado.TRASLADADA)
        self.assertEqual(set(m.Recuperacion.objects.filter(sesion_origen=s).values_list("cliente_id", flat=True)),
                         {r1.cliente_id, r2.cliente_id})

    def test_cierre_de_un_dia_compensa_activas_muestra_registro_y_no_se_repite(self):
        self.client.force_login(self.u_adm)
        s1, s2, pasada, manana = [self.sesion_en(h) for h in (1, 3, -1, 24)]
        persona = self.cliente("Asistencia previa")
        activa = self.reservar(persona, s1)
        activa.estado = m.Reserva.Estado.ASISTIDA
        activa.save(update_fields=["estado"])
        self.reservar(self.cliente("Confirmada"), s2)
        self.reservar(self.cliente("Otra fecha"), manana)
        incidencia = sv.registrar_incidencia(self.doc1, self.momento, self.momento + timedelta(hours=2), "Cierre")
        url = reverse("cierre_centro")
        fecha = self.momento.date().isoformat()
        consulta = self.client.get(url, {"fecha": fecha})
        self.assertEqual([s.pk for s in consulta.context["sesiones"]], [s1.pk, s2.pk])
        datos = {"fecha": fecha, "versiones": consulta.context["versiones"]}
        self.assertContains(self.client.post(url, datos, follow=True), "Reservas compensadas: 2")
        self.assertEqual(m.Sesion.objects.filter(pk__in=[s1.pk, s2.pk],
                                                 motivo_cancelacion=m.Sesion.MotivoCancelacion.CIERRE_CENTRO).count(), 2)
        self.assertEqual(m.Sesion.objects.filter(pk__in=[pasada.pk, manana.pk], estado=m.Sesion.Estado.PUBLICADA).count(), 2)
        incidencia.refresh_from_db()
        self.assertEqual(incidencia.estado, m.IncidenciaDocente.Estado.RESUELTA)
        self.assertContains(self.client.post(url, datos, follow=True), "La agenda ha cambiado")
        self.assertEqual(m.Recuperacion.objects.count(), 2)
        registro = self.client.get(reverse("creditos_pendientes"))
        self.assertContains(registro, str(persona))
        self.assertContains(registro, "Cierre del centro")
        self.assertContains(registro, "SUPOSICIÓN PILOTO")
        self.assertContains(registro, "Disponible")

    def test_cierre_rechaza_previsualizacion_desactualizada_y_dia_festivo(self):
        s = self.sesion_en(2)
        self.reservar(self.cliente("Activa"), s)
        self.client.force_login(self.u_adm)
        url = reverse("cierre_centro")
        fecha = self.momento.date()
        versiones = json.dumps({s.pk: s.version})
        otra = self.sesion_en(4)
        res = self.client.post(url, {"fecha": fecha, "versiones": versiones}, follow=True)
        self.assertContains(res, "La agenda ha cambiado")
        m.Festivo.objects.create(fecha=fecha, descripcion="Festivo")
        versiones = json.dumps({s.pk: s.version, otra.pk: otra.version})
        res = self.client.post(url, {"fecha": fecha, "versiones": versiones}, follow=True)
        self.assertContains(res, "La fecha es festiva")
        self.assertEqual(m.Sesion.objects.filter(estado=m.Sesion.Estado.PUBLICADA).count(), 2)
        self.assertEqual(m.Recuperacion.objects.count(), 0)

    def test_cierre_revierte_la_primera_sesion_si_falla_la_segunda(self):
        primera, segunda = self.sesion_en(1), self.sesion_en(3)
        for s in (primera, segunda):
            self.reservar(self.cliente(f"Cliente {s.pk}"), s)
        compensar = sv._cancelar_reserva_por_centro

        def simular_fallo(reserva, *args):
            if reserva.sesion_id == segunda.pk:
                raise sv.ReglaNegocioError("Fallo en la segunda sesión")
            return compensar(reserva, *args)

        with patch.object(sv, "_cancelar_reserva_por_centro", side_effect=simular_fallo):
            with self.assertRaises(sv.ReglaNegocioError):
                sv.cerrar_centro(self.momento.date(), {str(s.pk): s.version for s in (primera, segunda)})
        self.assertEqual(m.Sesion.objects.filter(estado=m.Sesion.Estado.PUBLICADA).count(), 2)
        self.assertEqual(m.Reserva.objects.filter(estado=m.Reserva.Estado.CONFIRMADA).count(), 2)
        self.assertEqual(m.Notificacion.objects.count(), 0)
        self.assertEqual(m.Recuperacion.objects.count(), 0)

    def test_un_cierre_devuelve_un_credito_ya_usado_y_registra_la_compensacion(self):
        persona = self.cliente("Recupera")
        origen, destino = self.sesion_en(24), self.sesion_en(3)
        _, credito = sv.cancelar_reserva(self.reservar(persona, origen))
        r = sv.usar_recuperacion(credito, destino)
        sv.cerrar_centro(self.momento.date(), {str(destino.pk): destino.version}, momento=self.momento + timedelta(hours=1))
        credito.refresh_from_db()
        r.refresh_from_db()
        self.assertEqual(credito.estado, m.Recuperacion.Estado.DISPONIBLE)
        self.assertGreater(credito.caduca_en, self.momento)
        self.assertEqual(credito.sesion_origen_id, origen.pk)
        self.assertEqual(r.recuperacion_cancelacion_id, credito.pk)
        self.assertNotIn(r, sv.reservas_pendientes_de_credito())
        self.assertEqual(m.Recuperacion.objects.count(), 1)

    def test_vencimiento_un_mes_natural_y_estado_caducado_en_portal(self):
        canarias = ZoneInfo("Atlantic/Canary")
        concesion = datetime(2026, 1, 31, 10, 0, tzinfo=canarias)
        persona = self.cliente("Vencimiento", con_usuario=True)
        s = self.sesion(concesion + timedelta(days=2))
        _, rec = sv.cancelar_reserva(self.reservar(persona, s), momento=concesion)
        rec.refresh_from_db()
        self.assertEqual(rec.caduca_en, datetime(2026, 2, 28, 10, 0, tzinfo=canarias))
        self.client.force_login(persona.usuario)
        res = self.client.get(reverse("mis_reservas"))
        self.assertContains(res, "Caducada")
        self.assertNotContains(res, reverse("recuperacion_usar", args=[rec.pk]))

    def test_direccion_puede_ajustar_la_fecha_inicial_para_creditos_nuevos(self):
        self.client.force_login(self.u_dir)
        self.assertRedirects(self.client.post(reverse("politicas"), {
            "inicio_vigencia_recuperacion": m.Politica.InicioVigencia.SESION,
            "caducidad_recuperacion_dias": "",
        }), reverse("politicas"))
        s = self.sesion_en(24)
        _, rec = sv.cancelar_reserva(self.reservar(self.cliente(), s))
        self.assertEqual(rec.caduca_en, s.inicio.replace(month=4))
        self.assertContains(self.client.get(reverse("politicas")), "SUPOSICIÓN PILOTO")

    def test_cliente_no_puede_confirmar_un_cierre(self):
        s = self.sesion_en(2)
        persona = self.cliente("Cliente", con_usuario=True)
        self.client.force_login(persona.usuario)
        respuesta = self.client.post(reverse("cierre_centro"), {
            "fecha": self.momento.date(), "versiones": json.dumps({s.pk: s.version}),
        })
        self.assertEqual(respuesta.status_code, 403)
        s.refresh_from_db()
        self.assertEqual(s.estado, m.Sesion.Estado.PUBLICADA)


class EntornoLocal(SimpleTestCase):
    def test_runserver_rechaza_todas_las_interfaces(self):
        with self.assertRaisesMessage(CommandError, "La demo solo se puede ejecutar en localhost"):
            call_command("runserver", "0.0.0.0:8000", use_reloader=False)
