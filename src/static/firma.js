// Firma en pantalla completa (técnico y cliente). Sin librerías externas.
// El formulario solo muestra una vista previa; el trazo se hace en un panel que ocupa
// toda la pantalla y bloquea el desplazamiento, para que la página no se mueva al firmar.
(function () {
  'use strict';
  var LW = 4;                                   // grosor del trazo (px de pantalla)
  var PNG = 'data:image/png;base64,';
  function $(id) { return document.getElementById(id); }

  var modal = $('padModal'), cv = $('padCanvas'), ctx = cv.getContext('2d');
  var area = $('padArea'), hint = $('padHint'), btnSave = $('padSave');
  var slots = {
    tec: { label: 'Firma del técnico', who: 'del técnico', hidden: $('firma_tec_data'), box: $('box_tec') },
    cli: { label: 'Firma del cliente', who: 'del cliente', hidden: $('firma_cli_data'), box: $('box_cli') }
  };
  var strokes = [], current = null, W = 0, H = 0, active = null, savedScroll = 0;

  // ---- dibujo ---------------------------------------------------------
  function drawStrokes(c, list) {
    c.lineWidth = LW; c.lineCap = 'round'; c.lineJoin = 'round';
    c.strokeStyle = '#111'; c.fillStyle = '#111';
    list.forEach(function (s) {
      if (s.length === 1) {
        c.beginPath(); c.arc(s[0].x, s[0].y, LW / 2, 0, Math.PI * 2); c.fill(); return;
      }
      c.beginPath(); c.moveTo(s[0].x, s[0].y);
      for (var i = 1; i < s.length - 1; i++) {
        c.quadraticCurveTo(s[i].x, s[i].y, (s[i].x + s[i + 1].x) / 2, (s[i].y + s[i + 1].y) / 2);
      }
      c.lineTo(s[s.length - 1].x, s[s.length - 1].y);
      c.stroke();
    });
  }

  function redraw() {
    ctx.clearRect(0, 0, W, H);
    drawStrokes(ctx, strokes);
    hint.hidden = strokes.length > 0;
    btnSave.disabled = strokes.length === 0;
  }

  function resize() {
    var w = area.clientWidth, h = area.clientHeight;
    if (!w || !h) return;
    if (W && H && strokes.length && (w !== W || h !== H)) {   // al girar el celular, conserva la firma
      var s = Math.min(w / W, h / H), ox = (w - W * s) / 2, oy = (h - H * s) / 2;
      strokes.forEach(function (st) {
        st.forEach(function (p) { p.x = p.x * s + ox; p.y = p.y * s + oy; });
      });
    }
    var r = Math.max(window.devicePixelRatio || 1, 1);
    cv.width = Math.round(w * r); cv.height = Math.round(h * r);
    ctx.setTransform(r, 0, 0, r, 0, 0);
    W = w; H = h;
    redraw();
  }

  function pos(e) {
    var r = cv.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  cv.addEventListener('pointerdown', function (e) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    try { cv.setPointerCapture(e.pointerId); } catch (err) { /* ignorar */ }
    current = [pos(e)];
    strokes.push(current);
    redraw();
  });
  cv.addEventListener('pointermove', function (e) {
    if (!current) return;
    e.preventDefault();
    var evs = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
    if (!evs.length) evs = [e];
    for (var i = 0; i < evs.length; i++) current.push(pos(evs[i]));
    redraw();
  });
  function endStroke() { current = null; redraw(); }
  cv.addEventListener('pointerup', endStroke);
  cv.addEventListener('pointercancel', endStroke);
  // iOS antiguo ignora touch-action: se bloquea el gesto de desplazamiento a mano
  modal.addEventListener('touchmove', function (e) { e.preventDefault(); }, { passive: false });

  // PNG transparente recortado al trazo (el servidor igual lo valida y recorta)
  function exportPng() {
    var minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    strokes.forEach(function (s) {
      s.forEach(function (p) {
        minx = Math.min(minx, p.x); miny = Math.min(miny, p.y);
        maxx = Math.max(maxx, p.x); maxy = Math.max(maxy, p.y);
      });
    });
    var pad = LW * 3, k = Math.max(window.devicePixelRatio || 1, 2);
    var out = document.createElement('canvas');
    out.width = Math.ceil((maxx - minx + 2 * pad) * k);
    out.height = Math.ceil((maxy - miny + 2 * pad) * k);
    var c = out.getContext('2d');
    c.setTransform(k, 0, 0, k, (pad - minx) * k, (pad - miny) * k);
    drawStrokes(c, strokes);
    return out.toDataURL('image/png');
  }

  // ---- panel a pantalla completa --------------------------------------
  function openPad(key) {
    active = key;
    $('padTitle').textContent = slots[key].label;
    strokes = []; current = null; W = H = 0;
    savedScroll = window.pageYOffset || 0;
    document.body.style.top = (-savedScroll) + 'px';
    document.body.classList.add('noscroll');
    modal.hidden = false;
    resize();
  }

  function closePad() {
    modal.hidden = true;
    document.body.classList.remove('noscroll');
    document.body.style.top = '';
    window.scrollTo(0, savedScroll);
    active = null; current = null;
  }

  $('padClear').addEventListener('click', function () { strokes = []; current = null; redraw(); });
  $('padCancel').addEventListener('click', closePad);
  btnSave.addEventListener('click', function () {
    if (!active || !strokes.length) return;
    setSlot(active, exportPng());
    closePad();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && active) closePad(); });
  window.addEventListener('resize', function () { if (active) resize(); });
  window.addEventListener('orientationchange', function () { setTimeout(function () { if (active) resize(); }, 200); });

  // ---- vista previa en el formulario ----------------------------------
  function setSlot(key, url) {
    var s = slots[key], img = s.box.querySelector('.sigimg'), acts = s.box.querySelector('.sigactions');
    s.hidden.value = url || '';
    if (url) {
      img.src = url; img.hidden = false; acts.hidden = false; s.box.classList.add('filled');
    } else {
      img.removeAttribute('src'); img.hidden = true; acts.hidden = true; s.box.classList.remove('filled');
    }
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-slot]'), function (b) {
    b.addEventListener('click', function () { openPad(b.getAttribute('data-slot')); });
  });
  Array.prototype.forEach.call(document.querySelectorAll('[data-del]'), function (b) {
    b.addEventListener('click', function () { setSlot(b.getAttribute('data-del'), ''); });
  });

  // No recordar firma: limpiar cualquier firma guardada previamente
  var KEY = 'firma_tecnico_' + (window.PARTE ? window.PARTE.uid : '0');
  try {
    localStorage.removeItem(KEY);
  } catch (e) { /* sin almacenamiento */ }

  // ---- Equipos adicionales ----------------------------------------------
  var btnAddOtroEq = $('btn_agregar_otro_equipo');
  var extraEqContainer = $('extra_equipos_container');

  if (btnAddOtroEq && extraEqContainer) {
    btnAddOtroEq.addEventListener('click', function () {
      var block = document.createElement('div');
      block.className = 'extra-eq-row equipo-card-box mt-3';
      block.innerHTML = '<div class="equipo-box-header">' +
        '<span class="equipo-badge secondary">Equipo adicional</span>' +
        '<button type="button" class="btn-remove-eq" title="Quitar equipo">✕ Quitar</button>' +
        '</div>' +
        '<div class="form-group">' +
        '<label class="form-label">Dispositivo</label>' +
        '<input name="equipo_extra[]" placeholder="Ej: Notebook, PC, Impresora" class="form-control">' +
        '</div>' +
        '<div class="grid-row-2">' +
        '<div class="form-group">' +
        '<label class="form-label">Modelo</label>' +
        '<input name="modelo_extra[]" placeholder="Ej: Lenovo E16" class="form-control">' +
        '</div>' +
        '<div class="form-group">' +
        '<label class="form-label">Nº de serie</label>' +
        '<input name="serie_extra[]" placeholder="Ej: 3434555HHH45" class="form-control">' +
        '</div>' +
        '</div>';
      extraEqContainer.appendChild(block);
      var firstInput = block.querySelector('input');
      if (firstInput) firstInput.focus();
    });
  }

  if (extraEqContainer) {
    extraEqContainer.addEventListener('click', function (e) {
      if (e.target && e.target.classList.contains('btn-remove-eq')) {
        var row = e.target.closest('.extra-eq-row');
        if (row) row.remove();
      }
    });
  }

  // ---- Correos adicionales para notificación ----------------------------
  var btnAddEmail = $('btn_agregar_email');
  var extraEmailsContainer = $('extra_emails_container');

  if (btnAddEmail && extraEmailsContainer) {
    btnAddEmail.addEventListener('click', function () {
      var row = document.createElement('div');
      row.className = 'email-row-extra';
      row.innerHTML = '<input type="email" name="emails_extra[]" placeholder="correo_adicional@ejemplo.com" class="form-control">' +
        '<button type="button" class="remove-email-btn" title="Quitar">✕</button>';
      extraEmailsContainer.appendChild(row);
      var inp = row.querySelector('input');
      if (inp) inp.focus();
    });
  }

  if (extraEmailsContainer) {
    extraEmailsContainer.addEventListener('click', function (e) {
      if (e.target && e.target.classList.contains('remove-email-btn')) {
        var row = e.target.closest('.email-row-extra');
        if (row) row.remove();
      }
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll('.btn-email-tag'), function (btn) {
    btn.addEventListener('click', function () {
      var em = btn.getAttribute('data-email');
      var mainInp = $('cliente_email');
      if (mainInp && !mainInp.value) {
        mainInp.value = em;
      } else if (extraEmailsContainer) {
        var row = document.createElement('div');
        row.className = 'email-row-extra';
        var inp = document.createElement('input');
        inp.type = 'email';
        inp.name = 'emails_extra[]';
        inp.value = em || '';
        inp.className = 'form-control';
        var rm = document.createElement('button');
        rm.type = 'button';
        rm.className = 'remove-email-btn';
        rm.title = 'Quitar';
        rm.textContent = '✕';
        row.appendChild(inp);
        row.appendChild(rm);
        extraEmailsContainer.appendChild(row);
      }
      btn.remove();
    });
  });

  // ---- botones "Ahora" de la tabla de tiempos ---------------------------
  function two(n) { return String(n).padStart(2, '0'); }
  Array.prototype.forEach.call(document.querySelectorAll('[data-now]'), function (btn) {
    btn.addEventListener('click', function () {
      var d = new Date(), k = btn.getAttribute('data-now');
      $(k + '_f').value = d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate());
      $(k + '_h').value = two(d.getHours()) + ':' + two(d.getMinutes());
    });
  });

  // ---- envío y guardado en pendiente --------------------------------------
  var submitAction = 'firmar';
  var btnEnviar = $('enviar');
  var btnPendiente = $('btn_pendiente');

  if (btnEnviar) {
    btnEnviar.addEventListener('click', function () { submitAction = 'firmar'; });
  }
  if (btnPendiente) {
    btnPendiente.addEventListener('click', function () {
      submitAction = 'pendiente';
      var comH = $('comienzo_h') ? $('comienzo_h').value : '';
      var pendH = $('pend1_h') ? $('pend1_h').value : '';
      if (comH && !pendH && $('pend1_f')) {
        var d = new Date();
        $('pend1_f').value = d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate());
        $('pend1_h').value = two(d.getHours()) + ':' + two(d.getMinutes());
      }
    });
  }

  $('parte').addEventListener('submit', function (e) {
    var action = (e.submitter && e.submitter.value) || submitAction;

    if (action === 'pendiente') {
      if (btnPendiente) {
        setTimeout(function () {
          btnPendiente.disabled = true;
          btnPendiente.textContent = 'Guardando…';
          if (btnEnviar) btnEnviar.disabled = true;
        }, 0);
      }
      return;
    }

    var keys = ['tec', 'cli'];
    for (var i = 0; i < keys.length; i++) {
      var s = slots[keys[i]];
      if (!s.hidden.value) {
        e.preventDefault();
        s.box.scrollIntoView({ block: 'center' });
        alert('Falta la firma ' + s.who + '. Tocá el recuadro para firmar.');
        return;
      }
    }

    if (btnEnviar) {
      setTimeout(function () {
        btnEnviar.disabled = true;
        btnEnviar.textContent = 'Enviando…';
        if (btnPendiente) btnPendiente.disabled = true;
      }, 0);
    }
  });
})();
