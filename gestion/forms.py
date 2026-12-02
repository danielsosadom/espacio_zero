from datetime import date, timedelta

from django import forms
from django.utils import timezone

from .models import (
    Cliente,
    DiaSemana,
    Docente,
    Festivo,
    Grupo,
    Modalidad,
    Nivel,
    Politica,
    Sesion,
)


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%d", **kw)


class TimeInput(forms.TimeInput):
    input_type = "time"

    def __init__(self, **kw):
        super().__init__(format="%H:%M", **kw)


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%dT%H:%M", **kw)


class BootstrapMixin:
    FILTRO_TODOS = ("grupo", "docente")
    """Estilo Bootstrap + accesibilidad (WCAG 1.3.1, 3.3.1, 3.3.2, 4.1.2).

    - Asocia la ayuda y los errores de cada campo mediante ``aria-describedby``.
    - Marca los campos con error con ``is-invalid`` y ``aria-invalid``.
    - Mensajes de campo obligatorio en lenguaje llano.
    """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for nombre, f in self.fields.items():
            w = f.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")
            f.error_messages["required"] = "Este dato es obligatorio."
            # Texto de la opción vacía en español y comprensible (por defecto sale en inglés).
            if isinstance(f, forms.ModelChoiceField) and not isinstance(f, forms.ModelMultipleChoiceField)                     and f.empty_label is not None and "(" not in str(f.empty_label):
                f.empty_label = "Todos" if not f.required and nombre in self.FILTRO_TODOS else "Elige una opción"
            if f.help_text:
                w.attrs["aria-describedby"] = f"{self._id_campo(nombre)}_ayuda"

    def _id_campo(self, nombre):
        bf = self[nombre]
        return bf.auto_id or f"id_{nombre}"

    def full_clean(self):
        super().full_clean()
        for nombre in self.errors:
            if nombre not in self.fields:
                continue
            w = self.fields[nombre].widget
            w.attrs["class"] = (w.attrs.get("class", "") + " is-invalid").strip()
            w.attrs["aria-invalid"] = "true"
            ids = [x for x in w.attrs.get("aria-describedby", "").split() if x]
            ids.insert(0, f"{self._id_campo(nombre)}_error")
            w.attrs["aria-describedby"] = " ".join(ids)


class ClienteForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nombre", "apellidos", "email", "telefono", "modalidad", "activo"]


class ValoracionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nivel", "fecha_valoracion", "valorado_por"]
        widgets = {"fecha_valoracion": DateInput()}

    def clean(self):
        d = super().clean()
        if not d.get("nivel") or not d.get("fecha_valoracion"):
            raise forms.ValidationError("La valoración requiere nivel y fecha.")
        if d["fecha_valoracion"] > timezone.localdate():
            raise forms.ValidationError("La fecha de valoración no puede ser futura.")
        return d


class GrupoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Grupo
        fields = ["nombre", "nivel", "modalidad_tipo", "docente", "dia_semana", "hora_inicio",
                  "duracion_min", "capacidad", "ocupacion_minima", "activo"]
        widgets = {"hora_inicio": TimeInput()}


class AsignarGrupoForm(BootstrapMixin, forms.Form):
    cliente = forms.ModelChoiceField(label="Añadir cliente", queryset=Cliente.objects.none(),
                                     help_text="Solo aparecen clientes valorados con el nivel del grupo.")

    def __init__(self, grupo, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["cliente"].queryset = Cliente.objects.filter(activo=True, nivel=grupo.nivel).exclude(
            grupos=grupo
        )


class GenerarSesionesForm(BootstrapMixin, forms.Form):
    """Generar borradores: por defecto un mes completo y todos los grupos activos."""

    MES, FECHAS = "mes", "fechas"
    periodo = forms.ChoiceField(
        label="¿Qué periodo quieres preparar?",
        choices=[(MES, "Un mes completo"), (FECHAS, "Unas fechas concretas")],
        initial=MES, widget=forms.RadioSelect,
    )
    mes = forms.CharField(label="Mes", required=False, widget=forms.TextInput(attrs={"type": "month"}),
                          help_text="Se crean las clases de todo el mes, del día 1 al último.")
    desde = forms.DateField(label="Desde el día", required=False, widget=DateInput())
    hasta = forms.DateField(label="Hasta el día", required=False, widget=DateInput(),
                            help_text="Como máximo 6 meses de una vez.")
    grupos = forms.ModelMultipleChoiceField(
        queryset=Grupo.objects.filter(activo=True).select_related("nivel", "docente"),
        label="Grupos", widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Elige al menos un grupo."},
    )

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if not self.is_bound:
            from .services import mes_siguiente
            self.initial.setdefault("mes", f"{mes_siguiente(timezone.localdate()):%Y-%m}")
            self.initial.setdefault("grupos", list(self.fields["grupos"].queryset.values_list("pk", flat=True)))
        self.fields["grupos"].widget.attrs["class"] = "form-check-input"
        self.fields["grupos"].error_messages["required"] = "Elige al menos un grupo."
        self.fields["periodo"].widget.attrs["class"] = "form-check-input"

    def clean(self):
        d = super().clean()
        if d.get("periodo") == self.MES:
            try:
                y, m = (d.get("mes") or "").split("-")
                inicio = date(int(y), int(m), 1)
            except (ValueError, TypeError):
                self.add_error("mes", "Elige el mes que quieres preparar.")
                return d
            from .services import mes_siguiente
            d["desde"], d["hasta"] = inicio, mes_siguiente(inicio) - timedelta(days=1)
        else:
            if not d.get("desde"):
                self.add_error("desde", "Indica el primer día.")
            if not d.get("hasta"):
                self.add_error("hasta", "Indica el último día.")
            if d.get("desde") and d.get("hasta") and d["hasta"] < d["desde"]:
                self.add_error("hasta", "El último día debe ser igual o posterior al primero.")
        return d


class FiltroSesionesForm(BootstrapMixin, forms.Form):
    desde = forms.DateField(label="Desde", required=False, widget=DateInput())
    hasta = forms.DateField(label="Hasta", required=False, widget=DateInput())
    grupo = forms.ModelChoiceField(queryset=Grupo.objects.all(), required=False)
    docente = forms.ModelChoiceField(queryset=Docente.objects.all(), required=False)
    dia_semana = forms.TypedChoiceField(label="Día de la semana", choices=[("", "Cualquier día")] + list(DiaSemana.choices),
                                        required=False, coerce=int, empty_value=None)
    hora_desde = forms.TimeField(label="Hora desde", required=False, widget=TimeInput())
    hora_hasta = forms.TimeField(label="Hora hasta", required=False, widget=TimeInput())
    estado = forms.ChoiceField(label="Estado", choices=[("", "Todos")] + list(Sesion.Estado.choices), required=False)


class CambioMasivoForm(BootstrapMixin, forms.Form):
    nuevo_docente = forms.ModelChoiceField(label="Nuevo docente", queryset=Docente.objects.filter(activo=True),
                                           required=False, empty_label="(sin cambio)")
    nueva_hora = forms.TimeField(label="Nueva hora de inicio", required=False, widget=TimeInput())
    nueva_duracion = forms.IntegerField(label="Nueva duración", required=False, min_value=15, max_value=180,
                                        help_text="En minutos, entre 15 y 180. Deja vacío lo que no cambie.")

    def clean(self):
        d = super().clean()
        if not (d.get("nuevo_docente") or d.get("nueva_hora") or d.get("nueva_duracion")):
            raise forms.ValidationError("Indica al menos un cambio.")
        return d


class FechaCierreForm(BootstrapMixin, forms.Form):
    fecha = forms.DateField(label="Fecha del cierre", widget=DateInput())


class ConfirmarCierreForm(FechaCierreForm):
    versiones = forms.JSONField()

    def clean_versiones(self):
        versiones = self.cleaned_data["versiones"]
        if not isinstance(versiones, dict) or not versiones or any(
            not k.isascii() or not k.isdecimal() or type(v) is not int or v < 1 for k, v in versiones.items()
        ):
            raise forms.ValidationError("Vuelve a consultar las sesiones que se van a cancelar.")
        return versiones


class FestivoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Festivo
        fields = ["fecha", "descripcion"]
        widgets = {"fecha": DateInput()}


class IncidenciaForm(BootstrapMixin, forms.Form):
    docente = forms.ModelChoiceField(queryset=Docente.objects.filter(activo=True))
    inicio = forms.DateTimeField(label="Inicio de la ausencia", widget=DateTimeInput())
    fin = forms.DateTimeField(label="Fin de la ausencia", widget=DateTimeInput())
    motivo_operativo = forms.CharField(
        label="Motivo operativo",
        max_length=80,
        help_text="Motivo operativo mínimo. No introduzcas diagnósticos ni datos de salud.",
    )

    def clean(self):
        d = super().clean()
        if d.get("inicio") and d.get("fin") and d["fin"] <= d["inicio"]:
            raise forms.ValidationError("El fin debe ser posterior al inicio.")
        return d


class SustitucionForm(BootstrapMixin, forms.Form):
    sustituto = forms.ModelChoiceField(label="Docente sustituto", queryset=Docente.objects.none())

    def __init__(self, disponibles, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["sustituto"].queryset = Docente.objects.filter(pk__in=[d.pk for d in disponibles])


class ReprogramacionForm(BootstrapMixin, forms.Form):
    nuevo_inicio = forms.DateTimeField(label="Nueva fecha y hora", widget=DateTimeInput())
    docente = forms.ModelChoiceField(label="Docente", queryset=Docente.objects.filter(activo=True), required=False,
                                     empty_label="(el mismo docente)")


class PeriodoForm(BootstrapMixin, forms.Form):
    periodo = forms.CharField(label="Mes", widget=forms.TextInput(attrs={"type": "month"}))

    def clean_periodo(self):
        try:
            y, m = self.cleaned_data["periodo"].split("-")
            return date(int(y), int(m), 1)
        except (ValueError, TypeError):
            raise forms.ValidationError("Periodo no válido (AAAA-MM).")


class ProgramarCobroForm(BootstrapMixin, forms.Form):
    fecha = forms.DateField(label="Nueva fecha de cobro prevista", widget=DateInput())


class CambioPrecioForm(BootstrapMixin, forms.Form):
    modalidad = forms.ModelChoiceField(queryset=Modalidad.objects.all())
    precio_nuevo = forms.DecimalField(label="Nuevo precio mensual (€)", max_digits=8, decimal_places=2, min_value=0.01)


class PoliticaForm(BootstrapMixin, forms.ModelForm):
    caducidad_recuperacion_dias = forms.IntegerField(
        label="Duración en días (opcional)", required=False, min_value=1,
        help_text="Si se deja vacío, se calcula un mes natural desde el inicio de vigencia.",
    )

    class Meta:
        model = Politica
        fields = ["inicio_vigencia_recuperacion", "caducidad_recuperacion_dias", "validada_por"]
