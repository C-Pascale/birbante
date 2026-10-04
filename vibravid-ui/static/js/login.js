/* Pagina di login: icone e pulsante "mostra password". Nessun dato esce dal form. */
(function () {
  'use strict';
  window.Icons.hydrate(document);

  var input = document.getElementById('password');
  var btn = document.getElementById('pw-toggle');
  if (!input || !btn) return;

  btn.addEventListener('click', function () {
    var show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.setAttribute('aria-pressed', String(show));
    btn.setAttribute('aria-label', show ? 'Nascondi la password' : 'Mostra la password');
    btn.innerHTML = window.Icons.get(show ? 'eyeoff' : 'eye');
    input.focus();
  });
  btn.innerHTML = window.Icons.get('eye');   // l'icona e' creata qui perche' hydrate l'ha gia' sostituita
})();
