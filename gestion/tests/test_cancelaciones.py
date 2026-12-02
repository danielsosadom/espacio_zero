"""T-04.1 / T-04.2 / T-04.3 · Regla de 12 horas, festivos y recuperaciones."""

from datetime import timedelta

from django.db import IntegrityError, transaction

from gestion import models as m
from gestion import services as sv

from .base import Escenario


class Regla12Horas(Escenario):
    def _cancelar_con_antelacion(self, antelacion):
        s = self.sesion(self.en(dias=3))
        r = self.reservar(self.cliente(), s)
        return sv.cancelar_reserva(r, momento=s.inicio - antelacion)

    def test_11h59_sin_recuperacion(self):
        r, rec = self._cancelar_con_antelacion(timedelta(hours=11, minutes=59))
        self.assertEqual(r.estado, m.Reserva.Estado.CANCELADA)
        self.assertIsNone(rec)
        self.assertEqual(m.Recuperacion.objects.count(), 0)

    def test_12h_exactas_con_recuperacion(self):
        r, rec = self._cancelar_con_antelacion(timedelta(hours=12))
        self.assertIsNotNone(rec)
        self.assertEqual(rec.motivo, m.Recuperacion.Motivo.CANCELACION_CLIENTE)
        self.assertEqual(r.antelacion_cancelacion_min, 720)

    def test_12h01_con_recuperacion(self):
        _, rec = self._cancelar_con_antelacion(timedelta(hours=12, minutes=1))
        self.assertIsNotNone(rec)

    def test_12h_menos_un_segundo_sin_recuperacion(self):
        _, rec = self._cancelar_con_antelacion(timedelta(hours=12) - timedelta(seconds=1))
        self.assertIsNone(rec)

    def test_no_se_cancela_sesion_empezada(self):
        s = self.sesion(self.en(dias=1))
        r = self.reservar(self.cliente(), s)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.cancelar_reserva(r, momento=s.inicio + timedelta(minutes=1))

    def test_no_se_cancela_dos_veces(self):
        s = self.sesion(self.en(dias=3))
        r = self.reservar(self.cliente(), s)
        sv.cancelar_reserva(r)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.cancelar_reserva(r)


class Recuperaciones(Escenario):
    def test_derecho_se_usa_una_sola_vez_y_conserva_origen(self):
        c = self.cliente()
        origen = self.sesion(self.en(dias=3))
        destino1 = self.sesion(self.en(dias=5))
        destino2 = self.sesion(self.en(dias=6))
        _, rec = sv.cancelar_reserva(self.reservar(c, origen))
        reserva = sv.usar_recuperacion(rec, destino1)
        rec.refresh_from_db()
        self.assertEqual(rec.estado, m.Recuperacion.Estado.USADA)
        self.assertEqual(rec.sesion_origen, origen)
        self.assertEqual(rec.reserva_destino, reserva)
        self.assertEqual(reserva.origen, m.Reserva.Origen.RECUPERACION)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.usar_recuperacion(rec, destino2)

    def test_recuperacion_exige_nivel_compatible(self):
        c = self.cliente()
        _, rec = sv.cancelar_reserva(self.reservar(c, self.sesion(self.en(dias=3))))
        avanzada = self.sesion(self.en(dias=5), nivel=self.avz)
        with self.assertRaises(sv.ReglaNegocioError):
            sv.usar_recuperacion(rec, avanzada)
        rec.refresh_from_db()
        self.assertEqual(rec.estado, m.Recuperacion.Estado.DISPONIBLE)

    def test_cancelar_recuperacion_a_tiempo_devuelve_credito(self):
        c = self.cliente()
        _, rec = sv.cancelar_reserva(self.reservar(c, self.sesion(self.en(dias=3))))
        reserva = sv.usar_recuperacion(rec, self.sesion(self.en(dias=5)))
        _, devuelto = sv.cancelar_reserva(reserva)
        self.assertEqual(devuelto.pk, rec.pk)
        rec.refresh_from_db()
        self.assertEqual(rec.estado, m.Recuperacion.Estado.DISPONIBLE)
        self.assertEqual(m.Recuperacion.objects.count(), 1)

    def test_cancelar_recuperacion_tarde_consume_credito(self):
        c = self.cliente()
        _, rec = sv.cancelar_reserva(self.reservar(c, self.sesion(self.en(dias=3))))
        destino = self.sesion(self.en(dias=5))
        reserva = sv.usar_recuperacion(rec, destino)
        _, devuelto = sv.cancelar_reserva(reserva, momento=destino.inicio - timedelta(hours=2))
        self.assertIsNone(devuelto)
        rec.refresh_from_db()
        self.assertEqual(rec.estado, m.Recuperacion.Estado.USADA)

    def test_direccion_devuelve_el_credito_al_cancelar_una_reserva_a_ultima_hora(self):
        c = self.cliente()
        _, credito = sv.cancelar_reserva(self.reservar(c, self.sesion(self.en(dias=3))))
        destino = self.sesion(self.en(dias=5))
        reserva = sv.usar_recuperacion(credito, destino)

        cancelada, devuelto = sv.cancelar_reserva(reserva, self.u_dir, momento=destino.inicio - timedelta(hours=1))

        self.assertEqual(cancelada.estado, m.Reserva.Estado.CANCELADA_CENTRO)
        self.assertEqual(cancelada.recuperacion_cancelacion_id, credito.pk)
        self.assertEqual(devuelto.pk, credito.pk)
        self.assertEqual(devuelto.estado, m.Recuperacion.Estado.DISPONIBLE)
        self.assertIsNone(devuelto.reserva_destino)
        self.assertEqual(m.Recuperacion.objects.count(), 1)

    def test_caducidad_configurable(self):
        pol = m.Politica.actual()
        pol.caducidad_recuperacion_dias = 30
        pol.save()
        _, rec = sv.cancelar_reserva(self.reservar(self.cliente(), self.sesion(self.en(dias=3))))
        self.assertIsNotNone(rec.caduca_en)
        rec.caduca_en = self.en(horas=-1)
        rec.save()
        with self.assertRaises(sv.ReglaNegocioError):
            sv.usar_recuperacion(rec, self.sesion(self.en(dias=5)))
        rec.refresh_from_db()
        self.assertEqual(rec.estado, m.Recuperacion.Estado.CADUCADA)

    def test_bd_impide_derecho_duplicado(self):
        c = self.cliente()
        s = self.sesion(self.en(dias=3))
        m.Recuperacion.objects.create(cliente=c, sesion_origen=s, motivo="festivo")
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Recuperacion.objects.create(cliente=c, sesion_origen=s, motivo="cancelacion_cliente")


class Festivos(Escenario):
    def _escenario(self):
        fecha, inicio = self.proximo(1)  # martes próximo
        grupo = m.Grupo.objects.create(nombre="G martes", nivel=self.ini, docente=self.doc1, dia_semana=1,
                                       hora_inicio=inicio.astimezone(sv.timezone.get_current_timezone()).time())
        una = self.cliente("Una", modalidad=self.mod1)
        dos = self.cliente("Dos", modalidad=self.mod2)
        grupo.miembros.add(una, dos)
        s = self.sesion(inicio, grupo=grupo)
        self.reservar(una, s)
        self.reservar(dos, s)
        # Cliente de 1 clase/semana que viene de otro grupo por traslado: su día habitual no es el martes
        otra = self.cliente("Trasladada", modalidad=self.mod1)
        self.reservar(otra, s, origen="traslado")
        return m.Festivo.objects.create(fecha=fecha, descripcion="Festivo prueba"), s, una, dos, otra

    def test_solo_recupera_una_clase_semanal_en_dia_habitual(self):
        festivo, s, una, dos, otra = self._escenario()
        canceladas, generadas = sv.aplicar_festivo(festivo)
        self.assertEqual((canceladas, generadas), (1, 1))
        self.assertTrue(m.Recuperacion.objects.filter(cliente=una, motivo="festivo").exists())
        self.assertFalse(m.Recuperacion.objects.filter(cliente=dos).exists())
        self.assertFalse(m.Recuperacion.objects.filter(cliente=otra).exists())
        s.refresh_from_db()
        self.assertEqual(s.estado, m.Sesion.Estado.CANCELADA)
        self.assertEqual(s.motivo_cancelacion, m.Sesion.MotivoCancelacion.FESTIVO)
        self.assertFalse(s.reservas.filter(estado=m.Reserva.Estado.CANCELADA).exists())  # no es cancelación del cliente

    def test_aplicar_dos_veces_no_duplica(self):
        festivo, *_ = self._escenario()
        sv.aplicar_festivo(festivo)
        sv.aplicar_festivo(festivo)
        self.assertEqual(m.Recuperacion.objects.count(), 1)

    def test_festivo_en_otro_dia_no_genera_derechos(self):
        fecha, inicio = self.proximo(2)  # miércoles
        c = self.cliente(modalidad=self.mod1)
        grupo = m.Grupo.objects.create(nombre="G lunes", nivel=self.ini, docente=self.doc1, dia_semana=0,
                                       hora_inicio=inicio.time())
        grupo.miembros.add(c)
        festivo = m.Festivo.objects.create(fecha=fecha, descripcion="X")
        self.assertEqual(sv.aplicar_festivo(festivo), (0, 0))
