/* ==========================================================================
   Tema chiaro/scuro. Caricato nel <head> (senza defer) per evitare il lampo
   di colore: imposta <html data-theme> prima del primo paint.
   Scelta: "auto" (segue il sistema) oppure "light" / "dark" manuale.
   ========================================================================== */
(function () {
  var KEY = 'vv-theme';
  var root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;

  function stored() {
    try { var v = localStorage.getItem(KEY); return (v === 'light' || v === 'dark') ? v : null; }
    catch (e) { return null; }
  }
  function resolve() {
    return stored() || (mq && mq.matches ? 'light' : 'dark');
  }
  function apply() {
    var t = resolve();
    root.setAttribute('data-theme', t);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'light' ? '#f6efe6' : '#1d1916');
    document.dispatchEvent(new CustomEvent('themechange', { detail: t }));
  }

  window.Theme = {
    get: resolve,
    isManual: function () { return !!stored(); },
    toggle: function () {
      var next = resolve() === 'light' ? 'dark' : 'light';
      try { localStorage.setItem(KEY, next); } catch (e) {}
      apply();
      return next;
    },
    auto: function () {
      try { localStorage.removeItem(KEY); } catch (e) {}
      apply();
    }
  };

  root.setAttribute('data-theme', resolve());
  if (mq) {
    var onChange = function () { if (!stored()) apply(); };
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
  }
  document.addEventListener('DOMContentLoaded', apply);
})();
