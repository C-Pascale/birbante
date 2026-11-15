/* ==========================================================================
   VibraVid UI — logica
   Solo comportamento: l'aspetto sta tutto in static/css/*.css
   ========================================================================== */
(function () {
  'use strict';

  /* ───────────────────────── Utilità ───────────────────────── */
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function icon(name, cls) { return window.Icons.get(name, cls); }
  function make(html) {
    var t = document.createElement('template');
    t.innerHTML = html.trim();
    return t.content.firstElementChild;
  }
  function store(key, val) {
    try {
      if (val === undefined) { var v = localStorage.getItem(key); return v ? JSON.parse(v) : null; }
      localStorage.setItem(key, JSON.stringify(val));
    } catch (e) { return null; }
  }
  function hue(str) {
    var h = 0;
    for (var i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) % 360;
    // Solo toni dal blu al rosa: niente gialli/verdi, restano nel tema cinematico
    return (215 + (h % 170)) % 360;
  }
  /* Copertina: l'immagine passa dal proxy del server (cache + niente problemi di CDN/referer) */
  function coverURL(item) {
    return item && item.image ? '/api/cover?u=' + encodeURIComponent(item.image) : '';
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  /* Sessione scaduta (401): si torna al login, poi si rientra qui */
  function goLogin() { location.href = '/login?next=' + encodeURIComponent(location.pathname); }
  function authed(res) {
    if (res.status === 401) { goLogin(); throw new Error('auth'); }
    return res;
  }
  function post(url, params, json) {
    return fetch(url, json
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(params) }
      : { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams(params) }
    ).then(authed);
  }

  var SITE_NAMES = { streamingcommunity: 'StreamingCommunity', mediasetinfinity: 'Mediaset Infinity', animeunity: 'AnimeUnity' };
  var SITE_CODES = { streamingcommunity: 'SC', mediasetinfinity: 'MI', animeunity: 'AU' };

  /* ───────────────────────── Stato ───────────────────────── */
  var prefs = store('vv-prefs') || {};
  var S = {
    site: SITE_NAMES[prefs.site] ? prefs.site : 'streamingcommunity',
    lang: prefs.lang === 'EN' ? 'EN' : 'IT',
    audio: ['it', 'en', 'all'].indexOf(prefs.audio) >= 0 ? prefs.audio : '',   // lingua audio del download ('' = come da config)
    tab: 'tv',
    query: '',
    results: [],
    title: { raw: '', disp: '' },
    seasons: {},       // stagione -> numero episodi
    sel: {},           // stagione -> Set di episodi selezionati
    jobs: {},          // snapshot live da SSE
    jobIds: [],        // job avviati nell'ultima sessione (vista monitor)
    phases: {},        // ultima fase vista per job (per i toast)
    gotFirstSnapshot: false,
    view: 'search',
    searchToken: 0
  };

  function savePrefs() { store('vv-prefs', { site: S.site, lang: S.lang, audio: S.audio }); }

  /* ───────────────────────── Viste ───────────────────────── */
  function show(name) {
    S.view = name;
    $$('.view').forEach(function (v) { v.classList.toggle('is-active', v.id === 'view-' + name); });
    window.scrollTo(0, 0);
  }

  /* ───────────────────────── Toast ───────────────────────── */
  var TOAST_ICON = { success: 'check', error: 'alert', info: 'info' };
  function toast(type, title, text, ttl) {
    var box = $('#toasts');
    var el = make(
      '<div class="toast ' + type + '" role="status">' +
        '<div class="t-icon">' + icon(TOAST_ICON[type] || 'info') + '</div>' +
        '<div><strong>' + esc(title) + '</strong>' + (text ? '<span>' + esc(text) + '</span>' : '') + '</div>' +
      '</div>');
    var gone = false;
    function dismiss() {
      if (gone) return; gone = true;
      el.classList.add('is-leaving');
      setTimeout(function () { el.remove(); }, 320);
    }
    el.addEventListener('click', dismiss);
    box.appendChild(el);
    while (box.children.length > 4) box.firstElementChild.remove();
    setTimeout(dismiss, ttl || (type === 'error' ? 8000 : 5000));
  }

  /* ───────────────────────── Dialog di conferma ───────────────────────── */
  function confirmDialog(opts) {
    var dlg = $('#confirm');
    if (!dlg || typeof dlg.showModal !== 'function') {
      return Promise.resolve(window.confirm(opts.text || opts.title));
    }
    $('#confirm-title').textContent = opts.title;
    $('#confirm-text').textContent = opts.text || '';
    $('#confirm-yes').textContent = opts.ok || 'Conferma';
    $('#confirm-no').textContent = opts.cancel || 'Indietro';
    dlg.returnValue = '';
    return new Promise(function (resolve) {
      dlg.addEventListener('close', function () { resolve(dlg.returnValue === 'ok'); }, { once: true });
      dlg.showModal();
    });
  }
  document.addEventListener('click', function (e) {
    var dlg = $('#confirm');
    if (e.target === dlg) {
      var r = dlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close('');
    }
  });

  /* ───────────────────────── Tema ───────────────────────── */
  function renderThemeButton() {
    var light = window.Theme.get() === 'light';
    var btn = $('#btn-theme');
    btn.innerHTML = icon(light ? 'moon' : 'sun');
    btn.title = light ? 'Passa al tema scuro' : 'Passa al tema chiaro';
    btn.setAttribute('aria-label', btn.title);
  }
  $('#btn-theme').addEventListener('click', function () { window.Theme.toggle(); });
  document.addEventListener('themechange', renderThemeButton);

  /* ───────────────────────── Sorgente / lingua ───────────────────────── */
  function applySiteUI() {
    $$('#sources .source').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.site === S.site));
    });
    var sc = S.site === 'streamingcommunity';
    $('#lang-row').hidden = !sc;
    $('#lang-results').hidden = !sc;
    $('#audio-row').hidden = !sc;          // la scelta dell'audio vale solo per StreamingCommunity
    $('#audio-bar').hidden = !sc;
    $('#audio-select').value = S.audio;
    $$('[data-audio]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.audio === S.audio)); });
    $('#type-tabs').hidden = S.site === 'animeunity';
    $$('[data-lang]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.lang === S.lang)); });
  }

  function setSite(site) {
    S.site = site;
    savePrefs();
    applySiteUI();
    renderRecent();
  }
  function setLang(lang) {
    S.lang = lang;
    savePrefs();
    applySiteUI();
    if (S.view === 'results' && S.results.length) renderResults();
  }
  function setAudio(audio) {
    S.audio = audio;
    savePrefs();
    applySiteUI();
  }
  // Parametro per /api/start: solo StreamingCommunity, e solo se hai scelto qualcosa
  function audioParam() { return S.site === 'streamingcommunity' ? S.audio : ''; }
  function setTab(tab) {
    S.tab = tab;
    $$('#type-tabs [data-tab]').forEach(function (b) { b.setAttribute('aria-selected', String(b.dataset.tab === tab)); });
    if (S.results.length) renderResults();
  }

  $('#sources').addEventListener('click', function (e) {
    var b = e.target.closest('.source');
    if (b) setSite(b.dataset.site);
  });
  $$('[data-audio]').forEach(function (b) {
    b.addEventListener('click', function () { setAudio(b.dataset.audio); });
  });
  $('#audio-select').addEventListener('change', function (e) { setAudio(e.target.value); });
  $$('[data-lang]').forEach(function (b) {
    b.addEventListener('click', function () { setLang(b.dataset.lang); });
  });
  $('#type-tabs').addEventListener('click', function (e) {
    var b = e.target.closest('[data-tab]');
    if (b) setTab(b.dataset.tab);
  });

  /* ───────────────────────── Cronologia ricerche ───────────────────────── */
  function getRecent() {
    var r = store('vv-recent');
    return Array.isArray(r) ? r : [];
  }
  function pushRecent(q, site) {
    var list = getRecent().filter(function (r) { return !(r.q.toLowerCase() === q.toLowerCase() && r.site === site); });
    list.unshift({ q: q, site: site });
    store('vv-recent', list.slice(0, 8));
    renderRecent();
  }
  function renderRecent() {
    var list = getRecent();
    var box = $('#recent');
    box.hidden = list.length === 0;
    $('#recent-chips').innerHTML = list.map(function (r, i) {
      return '<span class="chip" style="animation-delay:' + (i * 40) + 'ms">' +
        '<button type="button" class="chip-label" data-recent="' + i + '" title="' + esc(SITE_NAMES[r.site] || r.site) + '">' +
          icon('history') + esc(r.q) + '</button>' +
        '<button type="button" class="chip-x" data-recent-del="' + i + '" aria-label="Rimuovi dalla cronologia">' + icon('x') + '</button>' +
      '</span>';
    }).join('');
  }
  $('#recent').addEventListener('click', function (e) {
    var list = getRecent();
    var del = e.target.closest('[data-recent-del]');
    if (del) {
      list.splice(+del.dataset.recentDel, 1);
      store('vv-recent', list);
      renderRecent();
      return;
    }
    var pick = e.target.closest('[data-recent]');
    if (pick) {
      var r = list[+pick.dataset.recent];
      if (!r) return;
      $('#ricerca').value = r.q;
      syncClear();
      if (SITE_NAMES[r.site]) setSite(r.site);
      doSearch(r.q);
    }
  });
  $('#btn-clear-recent').addEventListener('click', function () {
    store('vv-recent', []);
    renderRecent();
  });

  /* ───────────────────────── Barra di ricerca ───────────────────────── */
  var input = $('#ricerca');
  function syncClear() { $('#search-form').classList.toggle('has-value', input.value.length > 0); }
  input.addEventListener('input', syncClear);
  $('#btn-clear').addEventListener('click', function () { input.value = ''; syncClear(); input.focus(); });
  $('#search-form').addEventListener('submit', function (e) {
    e.preventDefault();
    doSearch(input.value);
  });

  function focusSearch() {
    if (window.matchMedia && window.matchMedia('(pointer: fine)').matches) {
      input.focus();
      input.select();
    }
  }

  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && S.view === 'search' && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) {
      e.preventDefault();
      input.focus();
    }
    if (e.key === 'Escape') setDockOpen(false);
  });

  /* ───────────────────────── Navigazione ───────────────────────── */
  function goSearch() {
    S.jobIds = [];
    show('search');
    focusSearch();
  }
  $('#brand').addEventListener('click', function (e) { e.preventDefault(); goSearch(); });
  document.addEventListener('click', function (e) {
    var n = e.target.closest('[data-nav]');
    if (!n) return;
    if (n.dataset.nav === 'search') goSearch();
    else show(n.dataset.nav);
  });

  /* ───────────────────────── Ricerca ───────────────────────── */
  function skeletonGrid(n) {
    var cells = '';
    for (var i = 0; i < n; i++) cells += '<div class="skeleton poster-sk"></div>';
    return '<div class="results-grid">' + cells + '</div>';
  }

  function setSearching(on) {
    var btn = $('#btn-cerca');
    btn.disabled = on;
    $('.btn-label', btn).textContent = on ? 'Ricerca…' : 'Cerca';
  }

  function doSearch(raw, retry) {
    var query = (raw || '').trim();
    if (!query) { input.focus(); return; }
    S.query = query;
    if (!retry) pushRecent(query, S.site);
    var token = ++S.searchToken;

    S.results = [];
    $('#results-eyebrow').textContent = SITE_NAMES[S.site] || S.site;
    $('#results-title').textContent = '“' + query + '”';
    $('#results-toolbar').hidden = true;
    $('#results-body').innerHTML = skeletonGrid(10);
    show('results');
    setSearching(true);

    post('/api/search', { query: query, site: S.site })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (token !== S.searchToken) return;
        setSearching(false);
        S.results = Array.isArray(data) ? data : [];
        if (S.results.length === 0 || (S.results[0] && S.results[0].error)) {
          var err = S.results[0] && S.results[0].error;
          var fail = {
            title: err ? 'Errore di connessione' : 'Nessun risultato: il dominio potrebbe essere bloccato',
            detail: err || ''
          };
          // StreamingCommunity: prima di arrendersi si cerca il dominio nuovo (una volta sola per ricerca)
          if (!retry && S.site === 'streamingcommunity') { autoDomainThenRetry(query, token, fail); return; }
          openDomain(fail);
          return;
        }
        $('#results-toolbar').hidden = false;
        applySiteUI();
        if (S.site === 'streamingcommunity' || S.site === 'mediasetinfinity') {
          S.tab = S.results.some(function (i) { return i.type === 'tv' || i.type === 'show'; }) ? 'tv' : 'movie';
          setTab(S.tab);
          // Se la scheda scelta è vuota (per via della lingua) passa all'altra
          if (countFor(S.tab) === 0 && countFor(S.tab === 'tv' ? 'movie' : 'tv') > 0) setTab(S.tab === 'tv' ? 'movie' : 'tv');
        } else {
          renderResults();
        }
      })
      .catch(function () {
        if (token !== S.searchToken) return;
        setSearching(false);
        openDomain({ title: 'Errore del server locale', detail: '' });
      });
  }

  /* Ricerca andata a vuoto: cerca il dominio nuovo e, se e' cambiato, ripete la ricerca. Non parte se il
     dominio e' stato cambiato a mano da meno di 10 minuti (lo dice il server). */
  function autoDomainThenRetry(query, token, fail) {
    setSearching(true);
    $('#results-eyebrow').textContent = 'Cerco il dominio nuovo…';
    post('/api/auto_update_domain', { site: S.site }, true)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (token !== S.searchToken) return;
        setSearching(false);
        if (data.success && data.changed) {
          toast('success', 'Dominio aggiornato', data.message);
          doSearch(query, true);
          return;
        }
        var note = data.success ? data.message + ' Il sito potrebbe essere bloccato dalla tua rete.' : data.message;
        fail.detail = [fail.detail, note].filter(Boolean).join(' · ');
        openDomain(fail);
      })
      .catch(function () {
        if (token !== S.searchToken) return;
        setSearching(false);
        openDomain(fail);
      });
  }

  /* Filtro identico alla versione precedente, esteso per conteggiare le schede */
  function typeMatch(item, tab) {
    if (S.site === 'animeunity') return true;
    var isTv = item.type === 'tv' || item.type === 'show';
    if (tab === 'tv') return isTv;
    if (S.site === 'mediasetinfinity') return item.type === 'film' || item.type === 'movie';
    return item.type === 'movie';
  }
  function langMatch(item) {
    if (S.site !== 'streamingcommunity') return true;
    var t = item.title || '';
    var isIT = t.indexOf('[IT]') !== -1;
    var isEN = t.indexOf('[EN]') !== -1;
    return (S.lang === 'IT' && !isEN) || (S.lang === 'EN' && !isIT);
  }
  function countFor(tab) {
    return S.results.filter(function (i) { return typeMatch(i, tab) && langMatch(i); }).length;
  }

  function renderResults() {
    var body = $('#results-body');
    $('#count-tv').textContent = countFor('tv');
    $('#count-movie').textContent = countFor('movie');

    var filtered = S.results.filter(function (i) { return typeMatch(i, S.tab) && langMatch(i); });
    if (filtered.length === 0) {
      body.innerHTML =
        '<div class="empty" style="margin-top:26px">' + icon('search') +
        '<h3>Nessun risultato qui</h3>' +
        '<p>Prova l\'altra scheda o lingua, oppure cerca un altro titolo.</p></div>';
      return;
    }

    var grid = make('<div class="results-grid stagger"></div>');
    filtered.forEach(function (item, idx) {
      var disp = (item.title || '').replace(' [IT]', '').replace(' [EN]', '');
      var tags = [];
      if (S.site === 'animeunity') tags.push('Anime');
      else tags.push(item.type === 'tv' || item.type === 'show' ? 'Serie' : 'Film');
      if (S.site === 'streamingcommunity') {
        if ((item.title || '').indexOf('[IT]') !== -1) tags.push('IT');
        if ((item.title || '').indexOf('[EN]') !== -1) tags.push('EN');
      }
      var cover = coverURL(item);
      var meta = [];
      if (item.year && item.year !== '-') meta.push(esc(item.year));
      if (item.episodes_count) meta.push(esc(item.episodes_count) + ' ep');

      var card = make(
        '<button type="button" class="title-card" style="--h:' + hue(disp) + ';--i:' + idx + '" aria-label="' + esc(disp) + '">' +
          '<span class="poster"></span>' +
          '<span class="initial">' + esc((disp.trim().charAt(0) || '?').toUpperCase()) + '</span>' +
          (cover ? '<img class="cover" src="' + esc(cover) + '" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">' : '') +
          '<span class="tags">' + tags.map(function (t) { return '<span class="tag">' + esc(t) + '</span>'; }).join('') + '</span>' +
          '<span class="scrim"><span class="name">' + esc(disp) + '</span>' +
            (meta.length ? '<span class="meta">' + meta.join('<span>·</span>') + '</span>' : '') + '</span>' +
          '<span class="go">' + icon('arrow') + '</span>' +
        '</button>');
      var img = $('.cover', card);
      if (img) {
        // Con la copertina caricata sfuma sopra il gradiente; se manca resta la locandina colorata
        img.addEventListener('load', function () { card.classList.add('has-cover'); });
        img.addEventListener('error', function () { img.remove(); });
        if (img.complete && img.naturalWidth) card.classList.add('has-cover');
      }
      card.addEventListener('click', function () {
        handleSelection(disp, disp, item.type, item.url, item.episodes_count, cover);
      });
      grid.appendChild(card);
    });
    body.innerHTML = '';
    body.appendChild(grid);
  }

  /* ───────────────────────── Selezione titolo ───────────────────────── */
  function openEpisodes(disp) {
    $('#episodes-title').textContent = disp;
    var head = $('#episodes-cover');
    head.hidden = true;
    if (S.title.cover) {
      head.onload = function () { head.hidden = false; };
      head.onerror = function () { head.hidden = true; };
      head.src = S.title.cover;
      if (head.complete && head.naturalWidth) head.hidden = false;
    }
    $('#action-bar').hidden = true;
    $('#episodes-body').innerHTML =
      '<div class="skeleton season-sk"></div><div class="skeleton season-sk"></div><div class="skeleton season-sk"></div>';
    S.seasons = {};
    S.sel = {};
    show('episodes');
  }
  function episodesError(msg) {
    $('#episodes-body').innerHTML =
      '<div class="empty">' + icon('alert') + '<h3>Impossibile caricare gli episodi</h3><p>' + esc(msg) + '</p></div>';
  }
  function loadTvInfo(params) {
    post('/api/tv_info', params)
      .then(function (r) { return r.json(); })
      .then(generateGrid)
      .catch(function () { episodesError('Errore di comunicazione col server.'); });
  }

  /* AnimeUnity: elenco reale degli episodi (le stagioni con numerazione assoluta partono da
     25, 37...). Se il sito non risponde si ricade sulla griglia 1..N dal conteggio della ricerca. */
  function loadAnimeEpisodes(url, epCount) {
    var fallback = function () {
      generateGrid([{ season: 1, episodes_count: parseInt(epCount, 10) || 12 }]);
    };
    var m = String(url || '').match(/\/anime\/(\d+)-([^/?#]+)/);
    if (!m) { fallback(); return; }

    post('/api/tv_info', { media_id: m[1], slug: m[2], site: S.site })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var ok = Array.isArray(d) && d[0] && !d[0].error;
        if (ok && parseInt(d[0].episodes_count, 10) === 0) {
          episodesError('AnimeUnity non ha ancora episodi per questo titolo.');
        } else if (ok) {
          generateGrid(d);
        } else {
          fallback();
        }
      })
      .catch(fallback);
  }

  function handleSelection(rawT, dispT, type, url, epCount, cover) {
    S.title = { raw: rawT, disp: dispT, cover: cover || '' };
    var isTv = type === 'tv' || type === 'show';

    if (S.site === 'animeunity') {
      openEpisodes(dispT);
      loadAnimeEpisodes(url, epCount);

    } else if (S.site === 'mediasetinfinity') {
      if (isTv) {
        openEpisodes(dispT);
        // Passa l'URL completo come media_id: il backend estrae il SE-id
        loadTvInfo({ media_id: url, slug: '', site: S.site });
      } else {
        startDownloadMovie(rawT, dispT);
      }

    } else if (isTv) {
      openEpisodes(dispT);
      var parts = url.split('/titles/')[1] || url;
      var mediaId = parts.split('-')[0];
      var slug = parts.substring(parts.indexOf('-') + 1);
      loadTvInfo({ media_id: mediaId, slug: slug, site: S.site });

    } else {
      startDownloadMovie(rawT, dispT);
    }
  }

  /* ───────────────────────── Stagioni ed episodi ───────────────────────── */
  function generateGrid(data) {
    var box = $('#episodes-body');
    S.seasons = {};
    S.sel = {};

    if (!Array.isArray(data) || data.length === 0 || (data[0] && data[0].error)) {
      episodesError((data && data[0] && data[0].error) || 'Nessuna stagione trovata.');
      return;
    }

    var frag = document.createDocumentFragment();
    var wrap = make('<div class="stagger"></div>');
    data.forEach(function (sd, idx) {
      var s = sd.season;
      var count = parseInt(sd.episodes_count, 10) || 0;
      var names = Array.isArray(sd.episodes) ? sd.episodes : [];
      // "numbers": numeri reali degli episodi (es. [25, 26]); assente = 1..count
      var numbers = Array.isArray(sd.numbers) && sd.numbers.length === count ? sd.numbers : null;
      S.seasons[s] = count;
      S.sel[s] = new Set();

      var eps = '';
      for (var i = 0; i < count; i++) {
        var e = numbers ? numbers[i] : i + 1;
        var t = names[i] || '';
        eps += '<button type="button" class="ep" aria-pressed="false" data-e="' + e + '"' +
               (t ? ' data-title="' + esc(t) + '" aria-label="Episodio ' + e + ': ' + esc(t) + '"' : ' aria-label="Episodio ' + e + '"') +
               '>' + e + '</button>';
      }

      var season = make(
        '<div class="season" data-s="' + esc(s) + '" style="--i:' + idx + '">' +
          '<button type="button" class="season-head" aria-expanded="false">' +
            '<span class="season-num">' + esc(s) + '</span>' +
            '<span class="season-title"><strong>Stagione ' + esc(s) + '</strong><small>' + plural(count, 'episodio', 'episodi') + '</small></span>' +
            '<span class="sel-pill">0 / ' + count + '</span>' +
            icon('chevron', 'chev') +
          '</button>' +
          '<div class="season-body" inert><div class="season-inner">' +
            '<div class="season-tools">' +
              '<button type="button" class="btn btn-ghost btn-sm" data-act="all">Seleziona tutto</button>' +
              '<button type="button" class="btn btn-ghost btn-sm" data-act="none">Azzera</button>' +
            '</div>' +
            '<div class="ep-grid">' + eps + '</div>' +
          '</div></div>' +
        '</div>');
      wrap.appendChild(season);
    });
    frag.appendChild(wrap);
    box.innerHTML = '';
    box.appendChild(frag);

    // Una sola stagione (film-serie, anime): già aperta
    if (data.length === 1) toggleSeason($('.season', box), true);

    $('#action-bar').hidden = false;
    updateSelection();
  }

  function toggleSeason(el, force) {
    var open = typeof force === 'boolean' ? force : !el.classList.contains('is-open');
    el.classList.toggle('is-open', open);
    $('.season-head', el).setAttribute('aria-expanded', String(open));
    $('.season-body', el).inert = !open;
  }

  function setEp(btn, on) {
    var s = btn.closest('.season').dataset.s;
    var e = +btn.dataset.e;
    btn.setAttribute('aria-pressed', String(on));
    if (on) S.sel[s].add(e); else S.sel[s].delete(e);
  }

  function updateSelection() {
    var total = 0, withSel = [];
    Object.keys(S.seasons).forEach(function (s) {
      var n = S.sel[s] ? S.sel[s].size : 0;
      total += n;
      if (n) withSel.push(s);
      var pill = $('.season[data-s="' + s + '"] .sel-pill');
      if (pill) {
        pill.textContent = n + ' / ' + S.seasons[s];
        pill.classList.toggle('active', n > 0);
      }
    });
    $('#sel-count').textContent = total ? plural(total, 'episodio selezionato', 'episodi selezionati') : 'Nessun episodio';
    $('#sel-detail').textContent = total
      ? (withSel.length === 1 ? 'Stagione ' + withSel[0] : plural(withSel.length, 'stagione', 'stagioni'))
      : 'Seleziona almeno un episodio';
    $('#btn-start-tv').disabled = total === 0;
  }

  $('#episodes-body').addEventListener('click', function (e) {
    if (epLongPressFired) { epLongPressFired = false; return; }

    var ep = e.target.closest('.ep');
    if (ep) { setEp(ep, ep.getAttribute('aria-pressed') !== 'true'); updateSelection(); return; }

    var act = e.target.closest('[data-act]');
    if (act) {
      var on = act.dataset.act === 'all';
      $$('.ep', act.closest('.season')).forEach(function (b) { setEp(b, on); });
      updateSelection();
      return;
    }

    var head = e.target.closest('.season-head');
    if (head) toggleSeason(head.closest('.season'));
  });

  /* Tooltip col titolo dell'episodio: hover/focus su desktop, pressione prolungata su touch */
  var tip = $('#tip');
  var epLongPressTimer = null;
  var epLongPressFired = false;
  function showTip(text, x, y, anchorRect) {
    tip.textContent = text;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var cx = anchorRect ? anchorRect.left + anchorRect.width / 2 : x;
    var top = anchorRect ? anchorRect.top - h - 10 : y - h - 16;
    if (top < 8) top = anchorRect ? anchorRect.bottom + 10 : y + 20;
    tip.style.left = Math.min(Math.max(8, cx - w / 2), window.innerWidth - w - 8) + 'px';
    tip.style.top = top + 'px';
    tip.classList.add('is-visible');
  }
  function hideTip() { tip.classList.remove('is-visible'); }

  var epBox = $('#episodes-body');
  epBox.addEventListener('pointerover', function (e) {
    if (e.pointerType !== 'mouse') return;
    var ep = e.target.closest('.ep[data-title]');
    if (ep) showTip(ep.dataset.title, 0, 0, ep.getBoundingClientRect());
  });
  epBox.addEventListener('pointerout', function (e) {
    if (e.pointerType === 'mouse' && e.target.closest('.ep')) hideTip();
  });
  epBox.addEventListener('focusin', function (e) {
    var ep = e.target.closest('.ep[data-title]');
    // Solo da tastiera: un tap su touch dà il focus ma non deve mostrare il tooltip
    if (ep && ep.matches(':focus-visible')) showTip(ep.dataset.title, 0, 0, ep.getBoundingClientRect());
  });
  epBox.addEventListener('focusout', hideTip);
  epBox.addEventListener('touchstart', function (e) {
    var ep = e.target.closest('.ep[data-title]');
    if (!ep) return;
    epLongPressFired = false;
    var t = e.touches[0];
    clearTimeout(epLongPressTimer);
    epLongPressTimer = setTimeout(function () {
      epLongPressFired = true;
      showTip(ep.dataset.title, t.clientX, t.clientY);
      if (navigator.vibrate) navigator.vibrate(15);
    }, 450);
  }, { passive: true });
  ['touchend', 'touchmove', 'touchcancel'].forEach(function (name) {
    epBox.addEventListener(name, function () { clearTimeout(epLongPressTimer); hideTip(); }, { passive: true });
  });

  /* ───────────────────────── Avvio download ───────────────────────── */
  function startMonitor(title) {
    S.jobIds = [];
    $('#monitor-title').textContent = title;
    $('#monitor-eyebrow').textContent = 'Download in corso';
    $('#monitor-jobs').innerHTML = '<div class="skeleton job-sk"></div>';
    show('monitor');
  }

  function launch(params) {
    return post('/api/start', params)
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.job_id) throw new Error('Risposta non valida');
        S.jobIds.push(d.job_id);
        return d.job_id;
      });
  }

  function startDownloadTV() {
    var plan = [];
    Object.keys(S.seasons).forEach(function (s) {
      var set = S.sel[s];
      if (!set || set.size === 0) return;
      // Sempre l'elenco esplicito (anche con tutta la stagione): così downloader.sh
      // può saltare gli episodi già presenti e ritentare quelli falliti.
      plan.push({ s: s, eps: Array.from(set).sort(function (a, b) { return a - b; }).join(',') });
    });
    if (!plan.length) return;

    $('#btn-start-tv').disabled = true;
    startMonitor(S.title.disp);

    var chain = Promise.resolve();
    plan.forEach(function (p) {
      chain = chain.then(function () {
        return launch({ ricerca: S.title.raw, stagione: p.s, episodio: p.eps, site: S.site, audio: audioParam() });
      });
    });
    chain.then(function () {
      toast('info', plural(plan.length, 'download avviato', 'download avviati'), S.title.disp);
      renderMonitor();
    }).catch(function () {
      toast('error', 'Impossibile avviare il download', 'Controlla che il server sia raggiungibile.');
      if (!S.jobIds.length) show('episodes');
      else renderMonitor();
    }).then(function () { $('#btn-start-tv').disabled = false; });
  }
  $('#btn-start-tv').addEventListener('click', startDownloadTV);

  function startDownloadMovie(rawT, dispT) {
    S.title = { raw: rawT, disp: dispT };
    startMonitor(dispT);
    launch({ ricerca: rawT, stagione: '*', episodio: '*', site: S.site, audio: audioParam() })
      .then(function () {
        toast('info', 'Download avviato', dispT);
        renderMonitor();
      })
      .catch(function () {
        toast('error', 'Impossibile avviare il download', 'Controlla che il server sia raggiungibile.');
        show('results');
      });
  }

  /* ───────────────────────── Card dei job ───────────────────────── */
  function createJobEl(j) {
    return make(
      '<article class="job" data-id="' + esc(j.id) + '">' +
        '<div class="job-top">' +
          '<div class="job-info"><div class="job-title"></div><div class="job-sub" hidden></div></div>' +
          '<div class="job-actions"><span class="badge"></span>' +
            '<button type="button" class="icon-btn sm danger" data-cancel="' + esc(j.id) + '" title="Annulla download" aria-label="Annulla download">' + icon('x') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="job-meta"></div>' +
        '<div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100"><span class="progress-fill"></span></div>' +
        '<div class="job-foot"><span class="job-msg"></span><span class="job-pct"></span></div>' +
        '<details class="job-log" hidden><summary>Dettagli errore</summary><pre></pre></details>' +
      '</article>');
  }

  function chip(ic, text) { return '<span class="meta-chip">' + icon(ic) + esc(text) + '</span>'; }

  function updateJobEl(el, j) {
    var pct = Math.max(0, Math.min(100, Number(j.percent) || 0));
    if (j.phase === 'COMPLETATO') pct = 100;

    el.dataset.phase = j.phase;
    $('.job-title', el).textContent = j.title;

    var sub = $('.job-sub', el);
    var subText = j.phase === 'SCARICAMENTO' ? (j.episode || '') : '';
    sub.textContent = subText;
    sub.hidden = !subText;

    $('.badge', el).textContent = j.phase;
    $('[data-cancel]', el).hidden = !j.active;

    var metaHTML = '';
    if (j.phase === 'SCARICAMENTO') {
      if (j.segments)  metaHTML += chip('layers', j.segments);
      if (j.speed)     metaHTML += chip('gauge', j.speed);
      if (j.file_size) metaHTML += chip('drive', j.file_size);
      if (j.eta)       metaHTML += chip('clock', 'ETA ' + j.eta);
    }
    var meta = $('.job-meta', el);
    if (el._meta !== metaHTML) { meta.innerHTML = metaHTML; el._meta = metaHTML; }

    $('.progress-fill', el).style.width = pct + '%';
    $('.progress', el).setAttribute('aria-valuenow', pct.toFixed(0));
    $('.job-msg', el).textContent = j.message || '';
    $('.job-pct', el).textContent = pct.toFixed(j.phase === 'SCARICAMENTO' ? 1 : 0) + '%';

    var logBox = $('.job-log', el);
    var showLog = j.phase === 'ERRORE' && !!j.log;
    logBox.hidden = !showLog;
    if (showLog) $('pre', logBox).textContent = j.log;
  }

  function sortJobs(list) {
    return list.slice().sort(function (a, b) {
      if (!!a.active !== !!b.active) return a.active ? -1 : 1;
      return (b.start_time || 0) - (a.start_time || 0);
    });
  }

  /* Aggiorna il contenitore senza ricostruirlo: niente sfarfallii né animazioni che ripartono */
  function upsertJobs(container, list) {
    var keep = {};
    list.forEach(function (j, idx) {
      keep[j.id] = true;
      var el = container.querySelector('.job[data-id="' + j.id + '"]');
      if (!el) el = createJobEl(j);
      if (container.children[idx] !== el) container.insertBefore(el, container.children[idx] || null);
      updateJobEl(el, j);
    });
    $$('.job', container).forEach(function (el) { if (!keep[el.dataset.id]) el.remove(); });
  }

  /* ───────────────────────── Pannello download (dock) ───────────────────────── */
  var side = $('#side');
  var isMobile = function () { return window.matchMedia('(max-width: 1023.98px)').matches; };

  function setDockOpen(open) {
    side.classList.toggle('is-open', !!open);
    $('#btn-dock').setAttribute('aria-expanded', String(!!open));
  }
  $('#btn-dock').addEventListener('click', function () { setDockOpen(!side.classList.contains('is-open')); });
  $('#dock-head').addEventListener('click', function () {
    if (isMobile()) setDockOpen(!side.classList.contains('is-open'));
  });
  $('#dock-backdrop').addEventListener('click', function () { setDockOpen(false); });

  function renderDock(list) {
    var box = $('#dock-list');
    if (list.length === 0) {
      if (!$('.empty', box)) {
        box.innerHTML = '<div class="empty">' + icon('inbox') + '<h3>Nessun download</h3><p>Quando avvii un download lo vedi crescere qui, in tempo reale.</p></div>';
      }
    } else {
      var e = $('.empty', box);
      if (e) e.remove();
      upsertJobs(box, list);
    }

    var active = list.filter(function (j) { return j.active; }).length;
    var errors = list.filter(function (j) { return j.phase === 'ERRORE'; }).length;
    var done = list.filter(function (j) { return !j.active && j.phase !== 'ERRORE'; }).length;
    var parts = [];
    if (active) parts.push('<b>' + active + '</b> in corso');
    if (done) parts.push('<b>' + done + '</b> ' + (done === 1 ? 'concluso' : 'conclusi'));
    if (errors) parts.push('<b>' + errors + '</b> ' + (errors === 1 ? 'errore' : 'errori'));
    $('#dock-summary').innerHTML = parts.length ? parts.join(' · ') : 'Nessuno attivo';

    var counter = $('#dock-counter');
    var n = active || list.length;
    counter.hidden = list.length === 0;
    counter.textContent = n;

    document.body.classList.toggle('has-jobs', list.length > 0);
    if (list.length === 0) setDockOpen(false);
    document.title = (active ? '(' + active + ') ' : '') + 'VibraVid';
  }

  /* ───────────────────────── Monitor ───────────────────────── */
  function renderMonitor() {
    if (S.view !== 'monitor' || S.jobIds.length === 0) return;
    var box = $('#monitor-jobs');
    var mon = S.jobIds.map(function (id) { return S.jobs[id]; }).filter(Boolean);
    if (mon.length === 0) return;

    var sk = $('.job-sk', box);
    if (sk) sk.remove();
    upsertJobs(box, mon.slice().sort(function (a, b) { return (a.start_time || 0) - (b.start_time || 0); }));

    var allDone = mon.every(function (j) { return !j.active; });
    $('#monitor-eyebrow').textContent = allDone ? 'Download terminati' : 'Download in corso';
  }

  /* ───────────────────────── Annullamento ───────────────────────── */
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-cancel]');
    if (!b) return;
    var id = b.dataset.cancel;
    confirmDialog({
      title: 'Annullare il download?',
      text: 'Il download in corso verrà interrotto e i file parziali eliminati.',
      ok: 'Sì, annulla',
      cancel: 'Continua a scaricare'
    }).then(function (ok) {
      if (!ok) return;
      fetch('/api/cancel/' + encodeURIComponent(id), { method: 'POST' })
        .then(authed)
        .then(function (r) { if (!r.ok) throw new Error(); toast('info', 'Download annullato'); })
        .catch(function () { toast('error', 'Annullamento non riuscito', 'Il download potrebbe essere già terminato.'); });
    });
  });

  /* ───────────────────────── SSE ───────────────────────── */
  function onJobs(snapshot) {
    S.jobs = snapshot || {};
    var list = Object.keys(S.jobs).map(function (k) { return S.jobs[k]; });

    list.forEach(function (j) {
      var prev = S.phases[j.id];
      if (S.gotFirstSnapshot && prev !== j.phase) {
        if (j.phase === 'COMPLETATO') toast('success', 'Download completato', j.title);
        else if (j.phase === 'ERRORE') toast('error', 'Download non riuscito', j.title + (j.message ? ' · ' + j.message : ''));
      }
      S.phases[j.id] = j.phase;
    });
    Object.keys(S.phases).forEach(function (id) { if (!S.jobs[id]) delete S.phases[id]; });
    S.gotFirstSnapshot = true;

    renderDock(sortJobs(list));
    renderMonitor();
  }

  function startSSE() {
    var es = new EventSource('/api/events');
    es.onmessage = function (e) {
      try { onJobs(JSON.parse(e.data)); } catch (err) { console.error('SSE:', err); }
    };
    es.onerror = function () {
      // Se il browser ha rinunciato a riconnettersi lo facciamo noi (o, se la sessione e' scaduta, si rifa' il login)
      if (es.readyState === 2) {
        es.close();
        fetch('/api/me').then(function (r) {
          if (r.status === 401) goLogin(); else setTimeout(startSSE, 3000);
        }).catch(function () { setTimeout(startSSE, 3000); });
      }
    };
  }

  /* ───────────────────────── Dominio ───────────────────────── */
  var statusLine = $('#update-status');
  function setStatus(kind, text) {
    statusLine.className = 'status-line' + (kind ? ' ' + kind : '');
    statusLine.textContent = text;
  }

  function openDomain(err) {
    $('#domain-site-name').textContent = SITE_NAMES[S.site] || S.site;
    var alertBox = $('#domain-alert');
    alertBox.hidden = !err;
    $('#domain-panel').classList.toggle('is-error', !!err);
    if (err) {
      $('#domain-alert-text').textContent = err.title || '';
      $('#domain-alert-detail').textContent = err.detail || '';
    }
    setStatus('', '');
    // Mediaset Infinity non ha rotazione dominio: niente ricerca automatica
    $('#btn-auto-update').disabled = S.site === 'mediasetinfinity';
    show('domain');
  }
  $('#btn-domain').addEventListener('click', function () { openDomain(null); });
  $('#btn-domain-back').addEventListener('click', goSearch);

  $('#btn-auto-update').addEventListener('click', function () {
    var btn = this, label = $('.btn-label', btn);
    if (S.site !== 'streamingcommunity') {
      setStatus('err', 'La ricerca automatica è supportata solo per StreamingCommunity.');
      return;
    }
    setStatus('', 'Ricerca del nuovo dominio in corso…');
    label.textContent = 'Attendi…';
    btn.disabled = true;
    post('/api/auto_update_domain', { site: S.site, force: true }, true)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        label.textContent = 'Cerca in automatico';
        btn.disabled = false;
        if (data.success) {
          setStatus('ok', data.message + ' La pagina si ricaricherà…');
          toast('success', 'Dominio aggiornato', data.message);
          setTimeout(function () { location.reload(); }, 2000);
        } else if (data.skipped) {
          setStatus('', data.message);   // non e' un errore: cambio a mano recente
        } else {
          setStatus('err', 'Errore: ' + data.message);
        }
      })
      .catch(function () {
        label.textContent = 'Cerca in automatico';
        btn.disabled = false;
        setStatus('err', 'Errore di comunicazione col server.');
      });
  });

  $('#btn-save-domain').addEventListener('click', function () {
    var field = $('#new-domain-input');
    var value = field.value.trim();
    if (!value) { setStatus('err', "Inserisci un'estensione (es. pet) o il dominio completo (es. streamingcommunityz.build)."); field.focus(); return; }
    setStatus('', 'Aggiornamento in corso…');
    post('/api/update_domain', { site: S.site, new_domain: value }, true)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data.success) {
          setStatus('ok', data.message + ' La pagina si ricaricherà…');
          toast('success', 'Dominio aggiornato', data.message);
          field.value = '';
          setTimeout(function () { location.reload(); }, 2000);
        } else {
          setStatus('err', 'Errore: ' + data.error);
        }
      })
      .catch(function () { setStatus('err', 'Errore di comunicazione col server.'); });
  });
  $('#new-domain-input').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); $('#btn-save-domain').click(); }
  });

  /* ───────────────────────── Avvio ───────────────────────── */
  window.Icons.hydrate(document);
  renderThemeButton();
  applySiteUI();
  renderRecent();
  renderDock([]);
  syncClear();
  startSSE();
  focusSearch();
})();
