/* Comportamientos comunes de la interfaz (usabilidad y accesibilidad). */
(function () {
  'use strict';

  // 1) Confirmación antes de acciones con consecuencias (Nielsen 5: prevención de errores).
  //    <form data-confirm="..."> o <button data-confirm="...">
  document.addEventListener('submit', function (ev) {
    var form = ev.target;
    var boton = ev.submitter;
    var texto = (boton && boton.dataset.confirm) || form.dataset.confirm;
    if (texto && !window.confirm(texto)) {
      ev.preventDefault();
      return;
    }
    // 2) Evitar envíos dobles: se desactiva tras construir el envío (conserva name/value del botón).
    if (form.dataset.enviando === '1') {
      ev.preventDefault();
      return;
    }
    if ((form.method || '').toLowerCase() === 'post') {
      form.dataset.enviando = '1';
      form.setAttribute('aria-busy', 'true');
      setTimeout(function () {
        form.querySelectorAll('button[type="submit"], button:not([type])').forEach(function (b) {
          b.disabled = true;
        });
        if (boton) {
          boton.dataset.textoOriginal = boton.textContent;
          boton.textContent = 'Procesando…';
        }
      }, 0);
    }
  });

  // Si el usuario vuelve con «Atrás», reactivar formularios bloqueados.
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('form[data-enviando="1"]').forEach(function (f) {
      f.dataset.enviando = '';
      f.removeAttribute('aria-busy');
      f.querySelectorAll('button[disabled]').forEach(function (b) {
        if (!b.hasAttribute('data-siempre-desactivado')) b.disabled = false;
        if (b.dataset.textoOriginal) b.textContent = b.dataset.textoOriginal;
      });
    });
  });

  // 3) «Seleccionar todo» + contador accesible de seleccionados (Nielsen 1: visibilidad del estado).
  function actualizarContador(nombre) {
    var marcadas = document.querySelectorAll('input[name="' + nombre + '"]:checked').length;
    document.querySelectorAll('[data-contador="' + nombre + '"]').forEach(function (c) {
      c.textContent = marcadas === 1 ? '1 seleccionada' : marcadas + ' seleccionadas';
    });
    document.querySelectorAll('[data-requiere-seleccion="' + nombre + '"]').forEach(function (b) {
      b.disabled = marcadas === 0;
      b.setAttribute('aria-disabled', marcadas === 0 ? 'true' : 'false');
    });
    var todas = document.querySelector('[data-check-all="' + nombre + '"]');
    if (todas) {
      var total = document.querySelectorAll('input[name="' + nombre + '"]:not(:disabled)').length;
      todas.checked = total > 0 && marcadas === total;
      todas.indeterminate = marcadas > 0 && marcadas < total;
    }
  }
  var nombres = new Set();
  document.querySelectorAll('[data-check-all]').forEach(function (cb) {
    var nombre = cb.dataset.checkAll;
    nombres.add(nombre);
    cb.addEventListener('change', function () {
      document.querySelectorAll('input[name="' + nombre + '"]:not(:disabled)').forEach(function (x) {
        x.checked = cb.checked;
      });
      actualizarContador(nombre);
    });
  });
  document.querySelectorAll('[data-contador],[data-requiere-seleccion]').forEach(function (el) {
    nombres.add(el.dataset.contador || el.dataset.requiereSeleccion);
  });
  nombres.forEach(function (nombre) {
    document.querySelectorAll('input[name="' + nombre + '"]').forEach(function (x) {
      x.addEventListener('change', function () { actualizarContador(nombre); });
    });
    actualizarContador(nombre);
  });

  // 4) Llevar el foco al resumen de errores para que se anuncie y se vea (WCAG 3.3.1).
  var errores = document.querySelector('[data-enfocar]');
  if (errores) errores.focus();

  // 5) Mostrar/ocultar contraseña.
  document.querySelectorAll('[data-mostrar]').forEach(function (b) {
    b.addEventListener('click', function () {
      var campo = document.getElementById(b.dataset.mostrar);
      var visible = campo.type === 'text';
      campo.type = visible ? 'password' : 'text';
      b.setAttribute('aria-pressed', visible ? 'false' : 'true');
      b.textContent = visible ? 'Mostrar' : 'Ocultar';
    });
  });

  // 6) Botones de imprimir sin JavaScript en línea.
  document.querySelectorAll('[data-imprimir]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });
})();
