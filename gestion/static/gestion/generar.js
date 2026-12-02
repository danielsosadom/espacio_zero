/* Asistente «Generar borradores»: periodo por mes o fechas, atajos de selección y resumen en vivo. */
(function () {
  'use strict';
  var form = document.getElementById('form-generar');
  if (!form) return;
  var radios = form.querySelectorAll('input[name="periodo"]');
  var mes = form.querySelector('input[name="mes"]');
  var desde = form.querySelector('input[name="desde"]');
  var hasta = form.querySelector('input[name="hasta"]');
  var casillas = Array.prototype.slice.call(form.querySelectorAll('input[name="grupos"]'));
  var texto = document.getElementById('resumen-texto');
  var detalle = document.getElementById('resumen-detalle');
  var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
               'septiembre', 'octubre', 'noviembre', 'diciembre'];

  function modo() {
    var r = form.querySelector('input[name="periodo"]:checked');
    return r ? r.value : 'mes';
  }

  function mostrarModo() {
    form.querySelectorAll('[data-modo]').forEach(function (b) {
      var visible = b.dataset.modo === modo();
      b.hidden = !visible;
      b.querySelectorAll('input').forEach(function (i) { i.disabled = !visible; });
    });
  }

  function fecha(iso) {
    var p = (iso || '').split('-');
    return p.length === 3 ? new Date(+p[0], +p[1] - 1, +p[2]) : null;
  }

  function rango() {
    if (modo() === 'mes') {
      var p = (mes.value || '').split('-');
      if (p.length !== 2) return null;
      return { ini: new Date(+p[0], +p[1] - 1, 1), fin: new Date(+p[0], +p[1], 0),
               nombre: MESES[+p[1] - 1] + ' de ' + p[0] };
    }
    var a = fecha(desde.value), b = fecha(hasta.value);
    if (!a || !b || b < a) return null;
    return { ini: a, fin: b, nombre: 'del ' + a.toLocaleDateString('es-ES') + ' al ' + b.toLocaleDateString('es-ES') };
  }

  // Número de veces que cae un día de la semana (0 = lunes) dentro del rango.
  function ocurrencias(dia, r) {
    var n = 0, d = new Date(r.ini);
    while (d <= r.fin) {
      if ((d.getDay() + 6) % 7 === dia) n++;
      d.setDate(d.getDate() + 1);
    }
    return n;
  }

  function actualizar() {
    var marcadas = casillas.filter(function (c) { return c.checked; });
    var r = rango();
    if (!r) {
      texto.textContent = modo() === 'mes' ? 'Elige el mes.' : 'Indica el primer y el último día.';
      detalle.textContent = '';
      return;
    }
    var total = marcadas.reduce(function (s, c) { return s + ocurrencias(+c.dataset.dia, r); }, 0);
    if (!marcadas.length) {
      texto.textContent = 'No hay ningún grupo marcado.';
      detalle.textContent = '';
      return;
    }
    texto.innerHTML = '';
    var fuerte = document.createElement('strong');
    fuerte.textContent = 'Hasta ' + total + ' sesiones';
    texto.appendChild(fuerte);
    texto.appendChild(document.createTextNode(' de ' + marcadas.length +
      (marcadas.length === 1 ? ' grupo' : ' grupos') + ', ' + r.nombre + '.'));
    detalle.textContent = 'Las que ya existan o choquen con una ausencia del docente no se crearán; te lo indicaremos.';
  }

  function cambiar(c, valor) {
    if (c.checked !== valor) {
      c.checked = valor;
      c.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }

  radios.forEach(function (r) { r.addEventListener('change', function () { mostrarModo(); actualizar(); }); });
  [mes, desde, hasta].forEach(function (i) { if (i) i.addEventListener('input', actualizar); });
  form.addEventListener('change', actualizar);

  form.querySelectorAll('[data-mes-rel]').forEach(function (b) {
    b.addEventListener('click', function () {
      var hoy = new Date();
      var d = new Date(hoy.getFullYear(), hoy.getMonth() + (+b.dataset.mesRel), 1);
      mes.value = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
      actualizar();
    });
  });
  form.querySelectorAll('[data-solo-nivel]').forEach(function (b) {
    b.addEventListener('click', function () {
      casillas.forEach(function (c) { cambiar(c, c.dataset.nivel === b.dataset.soloNivel); });
    });
  });
  var ninguno = form.querySelector('[data-ninguno]');
  if (ninguno) ninguno.addEventListener('click', function () { casillas.forEach(function (c) { cambiar(c, false); }); });

  mostrarModo();
  actualizar();
})();
