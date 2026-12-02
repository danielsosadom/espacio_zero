"""T-03.1 a T-03.4 · Borradores, edición masiva, traslados y ocupación mínima."""

from datetime import time, timedelta

from django.urls import reverse

from gestion import models as m
from gestion import services as sv

from .base import Escenario


class Borradores(Escenario):
    def _grupo(self):
        g = m.Grupo.objects.create(nombre="G", nivel=self.ini, docente=self.doc1, dia_semana=4, hora_inicio=time(10, 0))
        g.miembros.add(self.cliente("A"), self.cliente("B"))
        return g

    def test_generar_crea_borradores_con_reservas_habituales(self):
        g = self._grupo()
        desde, _ = self.proximo(0)
        creadas, _ = sv.generar_sesiones(g, desde, desde + timedelta(days=27))
        self.assertEqual(len(creadas), 4)
        self.assertTrue(all(s.estado == m.Sesion.Estado.BORRADOR for s in creadas))
        self.assertTrue(all(sv.timezone.localtime(s.inicio).weekday() == 4 for s in creadas))
        self.assertEqual(m.Reserva.objects.count(), 8)

    def test_generar_dos_veces_no_duplica(self):
        g = self._grupo()
        desde, _ = self.proximo(0)
        sv.generar_sesiones(g, desde, desde + timedelta(days=13))
        creadas, avisos = sv.generar_sesiones(g, desde, desde + timedelta(days=13))
        self.assertEqual(creadas, [])
        self.assertEqual(m.Sesion.objects.count(), 2)
        self.assertEqual(len(avisos), 2)

    def test_borrador_invisible_para_cliente_y_docente(self):
        c = self.cliente(con_usuario=True)
        b = self.sesion(self.en(dias=2), estado="borrador")
        p = self.sesion(self.en(dias=3))
        self.assertNotIn(b, sv.sesiones_visibles_para(c.usuario))
        self.assertIn(p, sv.sesiones_visibles_para(c.usuario))
        self.assertNotIn(b, sv.sesiones_visibles_para(self.u_doc1))
        self.assertIn(b, sv.sesiones_visibles_para(self.u_adm))

    def test_borrador_no_reservable(self):
        b = self.sesion(self.en(dias=2), estado="borrador")
        r = self.reservar(self.cliente(), self.sesion(self.en(dias=1)))
        with self.assertRaises(sv.ReglaNegocioError):
            sv.trasladar_reserva(r, b)

    def test_publicar(self):
        b = self.sesion(self.en(dias=2), estado="borrador")
        self.assertEqual(sv.publicar_sesiones([b]), 1)
        b.refresh_from_db()
        self.assertEqual(b.estado, m.Sesion.Estado.PUBLICADA)

    def test_grupo_requiere_valoracion_y_nivel(self):
        g = self._grupo()
        sin_valorar = m.Cliente.objects.create(nombre="SinValorar", modalidad=self.mod1)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.asignar_a_grupo(sin_valorar, g)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.asignar_a_grupo(self.cliente("Avz", nivel=self.avz), g)
        sv.asignar_a_grupo(self.cliente("OK"), g)
        self.assertEqual(g.miembros.count(), 3)


class EdicionMasiva(Escenario):
    def _viernes(self, n=3, docente=None):
        return [self.sesion(self.proximo(4, time(10, 0), semanas=i + 1)[1], docente=docente) for i in range(n)]

    def _versiones(self, sesiones):
        return {s.pk: s.version for s in sesiones}

    def test_cambio_de_docente_en_lote(self):
        ses = self._viernes()
        c = self.cliente(con_usuario=True)
        c.email = "c@test.local"
        c.save()
        self.reservar(c, ses[0])
        cambiadas = sv.aplicar_cambio_masivo([s.pk for s in ses], self._versiones(ses), nuevo_docente=self.doc2)
        self.assertEqual(len(cambiadas), 3)
        self.assertEqual(m.Sesion.objects.filter(docente=self.doc2).count(), 3)
        self.assertTrue(m.Notificacion.objects.filter(cliente=c, asunto="Cambio en tu clase").exists())
        self.assertEqual(m.RegistroCambio.objects.filter(accion="Edición masiva").count(), 3)

    def test_conflicto_en_una_sesion_no_aplica_ninguna(self):
        ses = self._viernes()
        # doc2 ya tiene clase el segundo viernes a la misma hora
        self.sesion(ses[1].inicio, docente=self.doc2)
        with self.assertRaises(sv.CambioMasivoError) as ctx:
            sv.aplicar_cambio_masivo([s.pk for s in ses], self._versiones(ses), nuevo_docente=self.doc2)
        self.assertEqual(sum(1 for p in ctx.exception.propuestas if p.conflictos), 1)
        self.assertEqual(m.Sesion.objects.filter(pk__in=[s.pk for s in ses], docente=self.doc1).count(), 3)

    def test_conflicto_con_ausencia_registrada(self):
        ses = self._viernes(1)
        m.IncidenciaDocente.objects.create(docente=self.doc2, inicio=ses[0].inicio - timedelta(hours=1),
                                           fin=ses[0].fin + timedelta(hours=1), motivo_operativo="x")
        with self.assertRaises(sv.CambioMasivoError):
            sv.aplicar_cambio_masivo([ses[0].pk], self._versiones(ses), nuevo_docente=self.doc2)

    def test_conflicto_dentro_del_lote(self):
        a = self.sesion(self.en(dias=3), docente=self.doc1)
        b = self.sesion(a.inicio, docente=self.doc2)  # misma hora, otro docente
        with self.assertRaises(sv.CambioMasivoError):
            sv.aplicar_cambio_masivo([a.pk, b.pk], self._versiones([a, b]), nuevo_docente=self.doc3)
        self.assertEqual(m.Sesion.objects.filter(docente=self.doc3).count(), 0)

    def test_no_sobrescribe_cambios_ajenos(self):
        ses = self._viernes(2)
        versiones = self._versiones(ses)
        ses[0].capacidad = 6
        ses[0].version += 1  # otra persona modificó la sesión tras la previsualización
        ses[0].save()
        with self.assertRaises(sv.ReglaNegocioError):
            sv.aplicar_cambio_masivo([s.pk for s in ses], versiones, nueva_hora=time(12, 0))
        self.assertFalse(m.Sesion.objects.filter(pk=ses[1].pk, version__gt=1).exists())

    def test_cambio_de_hora_conserva_fecha_y_duracion(self):
        ses = self._viernes(2)
        sv.aplicar_cambio_masivo([s.pk for s in ses], self._versiones(ses), nueva_hora=time(17, 30))
        for antes in ses:
            s = m.Sesion.objects.get(pk=antes.pk)
            local = sv.timezone.localtime(s.inicio)
            self.assertEqual((local.hour, local.minute), (17, 30))
            self.assertEqual(local.date(), sv.timezone.localtime(antes.inicio).date())
            self.assertEqual(s.fin - s.inicio, antes.fin - antes.inicio)
            self.assertEqual(s.version, 2)


class Traslados(Escenario):
    def test_traslado_valido_preserva_historial(self):
        c = self.cliente()
        r = self.reservar(c, self.sesion(self.en(dias=1)))
        destino = self.sesion(self.en(dias=4))
        nueva = sv.trasladar_reserva(r, destino)
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.TRASLADADA)
        self.assertEqual(nueva.reserva_anterior, r)
        self.assertEqual(nueva.origen, m.Reserva.Origen.TRASLADO)

    def test_traslado_permitido_con_menos_de_12h(self):
        c = self.cliente()
        r = self.reservar(c, self.sesion(self.en(horas=2)))
        sv.trasladar_reserva(r, self.sesion(self.en(dias=2)))

    def test_bloqueos(self):
        c = self.cliente()
        r = self.reservar(c, self.sesion(self.en(dias=1)))
        casos = {
            "nivel": self.sesion(self.en(dias=2), nivel=self.avz),
            "completa": self.sesion(self.en(dias=3), capacidad=1),
            "pasada": self.sesion(self.en(horas=-3)),
            "cancelada": self.sesion(self.en(dias=4), estado="cancelada"),
        }
        self.reservar(self.cliente("Otro"), casos["completa"])
        ya = self.sesion(self.en(dias=5))
        self.reservar(c, ya)
        casos["duplicada"] = ya
        casos["solapada"] = self.sesion(ya.inicio + timedelta(minutes=30))
        for nombre, destino in casos.items():
            with self.subTest(nombre), self.assertRaises(sv.ReglaNegocioError):
                sv.trasladar_reserva(r, destino)
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.CONFIRMADA)


class OcupacionMinima(Escenario):
    def test_solo_grupal_con_una_reserva_activa_sin_autocancelacion(self):
        grupo = m.Grupo.objects.create(nombre="Grupo piloto", nivel=self.ini, docente=self.doc1, dia_semana=0,
                                       hora_inicio=self.en().time())
        semi = m.Grupo.objects.create(nombre="Semiprivada", nivel=self.ini, docente=self.doc1, dia_semana=0,
                                      hora_inicio=self.en().time(), modalidad_tipo=m.Modalidad.Tipo.SEMIPRIVADA)
        cero = self.sesion(self.en(dias=1), grupo=grupo)
        una = self.sesion(self.en(dias=2), grupo=grupo, minimo=1)
        dos = self.sesion(self.en(dias=3), grupo=grupo, minimo=3)
        otra_modalidad = self.sesion(self.en(dias=4), grupo=semi)
        cancelada = self.sesion(self.en(dias=5), grupo=grupo, estado=m.Sesion.Estado.CANCELADA)
        for s in (una, dos, otra_modalidad, cancelada):
            self.reservar(self.cliente(f"c{s.pk}"), s)
        self.reservar(self.cliente("Segunda"), dos)
        r = self.reservar(self.cliente("Cancelada"), una)
        r.estado = m.Reserva.Estado.CANCELADA
        r.save(update_fields=["estado"])
        self.assertEqual(sv.sesiones_baja_ocupacion(), [una])
        self.assertTrue(una.alerta_una_reserva)
        self.assertFalse(any(s.alerta_una_reserva for s in (cero, dos, otra_modalidad, cancelada)))
        self.client.force_login(self.u_adm)
        self.assertContains(self.client.get(reverse("ocupacion")), "1 activa")
        una.refresh_from_db()
        self.assertEqual(una.estado, m.Sesion.Estado.PUBLICADA)

    def test_cancelacion_por_baja_ocupacion_no_penaliza(self):
        s = self.sesion(self.en(horas=3), minimo=5)
        r = self.reservar(self.cliente(), s)
        sv.cancelar_sesion_por_centro(s, m.Sesion.MotivoCancelacion.BAJA_OCUPACION)
        r.refresh_from_db()
        self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA_CENTRO)
        self.assertIsNotNone(r.recuperacion_cancelacion_id)
