from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from gestion import models as m
from gestion import services as sv


class Escenario(TestCase):
    """Datos sintéticos mínimos compartidos por las pruebas."""

    @classmethod
    def setUpTestData(cls):
        cls.u_dir = cls._user("dir", m.Rol.DIRECCION)
        cls.u_adm = cls._user("adm", m.Rol.ADMINISTRACION)
        cls.ini = m.Nivel.objects.create(nombre="Inicial", orden=1)
        cls.avz = m.Nivel.objects.create(nombre="Avanzado", orden=3)
        cls.mod1 = m.Modalidad.objects.create(nombre="1/sem", tipo="grupal", clases_semanales=1, precio_mensual=Decimal("50"))
        cls.mod2 = m.Modalidad.objects.create(nombre="2/sem", tipo="grupal", clases_semanales=2, precio_mensual=Decimal("80"))
        cls.u_doc1 = cls._user("doc1", m.Rol.DOCENTE)
        cls.u_doc2 = cls._user("doc2", m.Rol.DOCENTE)
        cls.doc1 = m.Docente.objects.create(nombre="Docente Uno", usuario=cls.u_doc1)
        cls.doc2 = m.Docente.objects.create(nombre="Docente Dos", usuario=cls.u_doc2)
        cls.doc3 = m.Docente.objects.create(nombre="Docente Tres")
        cls.doc3.niveles.set([cls.avz])  # no imparte Inicial

    @classmethod
    def _user(cls, username, rol):
        u = User.objects.create_user(username, password="x")
        m.Perfil.objects.create(usuario=u, rol=rol)
        return u

    # ------------------------------------------------------------------
    def cliente(self, nombre="Cli", nivel=None, modalidad=None, con_usuario=False):
        nivel = nivel if nivel is not None else self.ini
        u = self._user(f"u_{nombre}_{m.Cliente.objects.count()}", m.Rol.CLIENTE) if con_usuario else None
        return m.Cliente.objects.create(
            nombre=nombre, nivel=nivel, modalidad=modalidad or self.mod1, usuario=u,
            fecha_valoracion=date(2026, 1, 1) if nivel else None,
        )

    def sesion(self, inicio, docente=None, nivel=None, estado="publicada", capacidad=8, grupo=None, minimo=2, dur=55):
        return m.Sesion.objects.create(
            inicio=inicio, fin=inicio + timedelta(minutes=dur), docente=docente or self.doc1,
            nivel=nivel or self.ini, estado=estado, capacidad=capacidad, grupo=grupo, ocupacion_minima=minimo,
        )

    def reservar(self, cliente, sesion, origen="habitual"):
        return m.Reserva.objects.create(cliente=cliente, sesion=sesion, origen=origen)

    @staticmethod
    def en(horas=0, minutos=0, dias=0):
        return timezone.now() + timedelta(days=dias, hours=horas, minutes=minutos)

    @staticmethod
    def proximo(dia_semana, hora=time(10, 0), semanas=1):
        hoy = timezone.localdate()
        d = hoy + timedelta(days=(dia_semana - hoy.weekday()) % 7 + 7 * semanas)
        return d, sv.local_aware(d, hora)
