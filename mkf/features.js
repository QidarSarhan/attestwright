/* mkf features kit. No network, no libraries. Config: <script type="application/json" id="mkf-config">. */
(function () {
  'use strict';
  if (window.__mkf) return; window.__mkf = 1;
  var doc = document, root = doc.documentElement, C = {}, L = {};
  try { C = JSON.parse(doc.getElementById('mkf-config').textContent) || {}; } catch (e) { return; }
  L = C.labels || {};
  var reduce = false; try { reduce = matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) {}
  function safe(fn) { try { fn(); } catch (e) {} }
  function el(tag, cls, text) { var n = doc.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function rgb(s) { var m = /rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)(?:[ ,/]+([\d.]+))?/.exec(s || ''); return m ? [+m[1], +m[2], +m[3], m[4] == null ? 1 : +m[4]] : null; }
  function lum(c) { var a = c.slice(0, 3).map(function (v) { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }); return .2126 * a[0] + .7152 * a[1] + .0722 * a[2]; }
  function ratio(a, b) { var x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); }
  function pageBg() {
    var n = doc.body;
    while (n) { var c = rgb(getComputedStyle(n).backgroundColor); if (c && c[3] > .5) return c; n = n.parentElement; }
    return [255, 255, 255, 1];
  }
  function theme() {
    var cs = getComputedStyle(root), bg = pageBg(), fg = rgb(getComputedStyle(doc.body).color) || [0, 0, 0, 1], acc = null;
    ['--accent', '--primary', '--link', '--brand', '--c1'].some(function (v) {
      var raw = cs.getPropertyValue(v).trim(); if (!raw) return false;
      var p = el('i'); p.style.color = raw; doc.body.appendChild(p); var c = rgb(getComputedStyle(p).color); doc.body.removeChild(p);
      if (c) { acc = c; return true; } return false;
    });
    if (!acc) {
      var b = doc.querySelector('a.button,a.btn,.button,.btn,button'); 
      if (b) { var s = getComputedStyle(b), bgc = rgb(s.backgroundColor); acc = bgc && bgc[3] > .5 ? bgc : rgb(s.color); }
    }
    acc = acc || fg;
    if (ratio(acc, bg) < 4.5) acc = fg; /* keep UI parts legible on any host palette */
    var st = root.style, f = function (c) { return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; };
    st.setProperty('--mkf-accent', f(acc)); st.setProperty('--mkf-fg', f(fg)); st.setProperty('--mkf-bg', f(bg));
    st.setProperty('--mkf-glow', 'rgba(' + acc[0] + ',' + acc[1] + ',' + acc[2] + ',.38)');
  }
  var live = null;
  function mkLive() { live = el('div', 'mkf-sr'); live.setAttribute('role', 'status'); live.setAttribute('aria-live', 'polite'); doc.body.appendChild(live); }
  function say(t) { if (!live) mkLive(); live.textContent = ''; setTimeout(function () { live.textContent = t; }, 120); }

  function progress() {
    var bar = el('div', 'mkf-progress'); bar.setAttribute('aria-hidden', 'true'); doc.body.appendChild(bar);
    var t = false;
    function upd() { t = false; var h = root.scrollHeight - root.clientHeight; bar.style.width = (h > 0 ? Math.min(100, root.scrollTop / h * 100) : 0) + '%'; }
    function on() { if (!t) { t = true; requestAnimationFrame(upd); } }
    addEventListener('scroll', on, { passive: true }); addEventListener('resize', on); upd();
  }

  function copyBtns() {
    var pres = doc.querySelectorAll('pre');
    Array.prototype.forEach.call(pres, function (pre) {
      if (pre.closest('.mkf-codewrap') || pre.querySelector('button')) return;
      var sib = pre.parentElement && pre.parentElement.querySelector('button[data-copy],button.copy,button[class*=copy]');
      if (sib) return;
      var text = pre.textContent.replace(/\s+$/, ''); if (!text) return;
      var wrap = el('div', 'mkf-codewrap'); pre.parentNode.insertBefore(wrap, pre); wrap.appendChild(pre);
      var b = el('button', 'mkf-copy', L.copy || 'Copy'); b.type = 'button'; b.setAttribute('aria-label', (L.copy || 'Copy') + ' code');
      b.addEventListener('click', function () {
        function done() {
          b.classList.remove('is-flash'); void b.offsetWidth; b.classList.add('is-flash');
          b.textContent = L.copied || 'Copied'; say(L.copied || 'Copied');
          setTimeout(function () { b.textContent = L.copy || 'Copy'; b.classList.remove('is-flash'); }, 1800);
        }
        function fallback() {
          var ta = el('textarea'); ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;opacity:0;inset-block-start:0';
          doc.body.appendChild(ta); ta.select(); var ok = false; try { ok = doc.execCommand('copy'); } catch (e) {} doc.body.removeChild(ta); if (ok) done();
        }
        if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, fallback); else fallback();
      });
      wrap.appendChild(b);
    });
  }

  function marquee() {
    var items = (C.marquee || []).filter(function (s) { return typeof s === 'string' && s; }); if (items.length < 3) return;
    var anchor = doc.querySelector('.hero') || (doc.querySelector('h1') && doc.querySelector('h1').closest('section,header')); if (!anchor || anchor.nextElementSibling && anchor.nextElementSibling.classList.contains('mkf-marquee')) return;
    var band = el('div', 'mkf-marquee mkf-' + (C.flavour || 'ticker')), track = el('div', 'mkf-track');
    function list(hidden) { var u = el('ul', 'mkf-list'); if (hidden) u.setAttribute('aria-hidden', 'true'); items.forEach(function (s) { u.appendChild(el('li', null, s)); }); return u; }
    var sr = list(false); sr.className = 'mkf-sr'; band.setAttribute('role', 'group'); band.setAttribute('aria-label', C.product || '');
    var l1 = list(true), l2 = list(true); l2.className += ' mkf-dup'; track.appendChild(l1); track.appendChild(l2);
    band.appendChild(sr); band.appendChild(track); anchor.parentNode.insertBefore(band, anchor.nextSibling);
  }

  var ICON = {
    github: '<path d="M12 .5a11.5 11.5 0 0 0-3.64 22.41c.58.1.79-.25.79-.56v-2c-3.2.7-3.87-1.37-3.87-1.37-.52-1.33-1.28-1.69-1.28-1.69-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.19 1.76 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.75.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.78 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.42-2.7 5.4-5.27 5.68.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 12 .5Z"/>',
    rss: '<path d="M4 4.44v3.4A12.16 12.16 0 0 1 16.16 20h3.4A15.56 15.56 0 0 0 4 4.44Zm0 6.8v3.4a5.36 5.36 0 0 1 5.36 5.36h3.4A8.76 8.76 0 0 0 4 11.24ZM6.2 17.6a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4Z"/>',
    mail: '<path d="M3 5h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm1.4 2 7.6 5.6L19.6 7H4.4Z"/>'
  };
  function svg(name) { var d = doc.createElement('div'); d.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' + ICON[name] + '</svg>'; return d.firstChild; }
  function social() {
    var f = doc.querySelector('footer'); if (!f || f.querySelector('.mkf-social')) return;
    var links = C.links || {}, row = el('div', 'mkf-social'), n = 0;
    row.setAttribute('role', 'group'); row.setAttribute('aria-label', C.product || '');
    ['github', 'rss', 'mail'].forEach(function (k) {
      var href = links[k]; if (!href) return;
      var dup = Array.prototype.some.call(f.querySelectorAll('a[href]'), function (a) { return a.getAttribute('href') === href; }); if (dup) return;
      var a = el('a'); a.href = href; a.setAttribute('aria-label', L[k] || k);
      if (k !== 'mail') { a.rel = 'noopener'; } a.appendChild(svg(k)); row.appendChild(a); n++;
    });
    if (n) f.insertBefore(row, f.firstChild);
  }

  function pill() {
    if (!C.showCounts || typeof C.stars !== 'number' || typeof C.forks !== 'number' || !(C.stars + C.forks > 0)) return;
    var host = doc.querySelector('.hero .actions,.actions'); if (!host) return;
    var nf = new Intl.NumberFormat(C.lang === 'ar' ? 'en' : undefined, { notation: 'compact' });
    var p = el('a', 'mkf-pill'); p.href = (C.links && C.links.github) || '#'; p.rel = 'noopener';
    p.setAttribute('aria-label', C.stars + ' ' + (L.stars || 'stars') + ', ' + C.forks + ' ' + (L.forks || 'forks'));
    function part(path, n) { var s = el('span'); var d = doc.createElement('div'); d.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true">' + path + '</svg>'; s.appendChild(d.firstChild); var t = el('b', null, reduce ? nf.format(n) : '0'); s.appendChild(t); return [s, t, n]; }
    var a = part('<path d="M8 .6l2.2 4.7 5.1.6-3.8 3.5 1 5.1L8 12l-4.5 2.5 1-5.1L.7 5.9l5.1-.6z"/>', C.stars), b = part('<path d="M4 1.5a2 2 0 0 0-.75 3.85V6.5A1.75 1.75 0 0 0 5 8.25h2.25v1.4a2 2 0 1 0 1.5 0v-1.4H11A1.75 1.75 0 0 0 12.75 6.5V5.35a2 2 0 1 0-1.5 0V6.5a.25.25 0 0 1-.25.25H5a.25.25 0 0 1-.25-.25V5.35A2 2 0 0 0 4 1.5z"/>', C.forks);
    p.appendChild(a[0]); p.appendChild(b[0]); host.appendChild(p);
    if (!reduce) { var t0 = performance.now(); (function tick(now) { var k = Math.min(1, (now - t0) / 700), e = 1 - Math.pow(1 - k, 3); [a, b].forEach(function (x) { x[1].textContent = nf.format(Math.round(x[2] * e)); }); if (k < 1) requestAnimationFrame(tick); })(t0); }
  }

  function typewriter() {
    var cfg = C.typewriter || {}; var h = cfg.enabled && doc.querySelector(cfg.selector || 'h1');
    root.classList.remove('mkf-tw');
    if (!h || reduce || location.hash || root.scrollTop > 40 || doc.visibilityState === 'hidden' || performance.now() > 1400) return;
    var full = h.textContent.replace(/\s+/g, ' ').trim(), w = doc.createTreeWalker(h, NodeFilter.SHOW_TEXT), nodes = [], n;
    while ((n = w.nextNode())) { if (!/\S/.test(n.nodeValue) || n.parentNode.closest('svg,style,script')) continue; var cp = Array.from(n.nodeValue); nodes.push({ node: n, text: n.nodeValue, cp: cp }); }
    var total = nodes.reduce(function (s, x) { return s + x.cp.length; }, 0); if (!total) return;
    h.style.minBlockSize = h.offsetHeight + 'px'; h.setAttribute('aria-label', full);
    nodes.forEach(function (x) { x.node.nodeValue = ''; }); root.classList.add('mkf-tw-on');
    var cur = el('span', 'mkf-cursor'); cur.setAttribute('aria-hidden', 'true');
    var step = Math.max(8, Math.min(42, 2200 / total)), i = 0, k = 0, pos = 0;
    function restore() { nodes.forEach(function (x) { x.node.nodeValue = x.text; }); if (cur.parentNode) cur.parentNode.removeChild(cur); h.style.minBlockSize = ''; h.removeAttribute('aria-label'); }
    (function next() {
      try {
        while (k < nodes.length && pos >= nodes[k].cp.length) { k++; pos = 0; }
        if (k >= nodes.length) { h.removeAttribute('aria-label'); cur.className = 'mkf-cursor is-done'; setTimeout(function () { if (cur.parentNode) cur.parentNode.removeChild(cur); h.style.minBlockSize = ''; }, 3600); return; }
        var x = nodes[k]; pos++; while (pos < x.cp.length && /[\u0300-\u036f\u064b-\u065f\u200d\ufe0f]/.test(x.cp[pos])) pos++; x.node.nodeValue = x.cp.slice(0, pos).join(''); x.node.parentNode.insertBefore(cur, x.node.nextSibling); i++;
        setTimeout(next, step * (.6 + Math.random() * .8));
      } catch (e) { restore(); }
    })();
  }

  window.mkfThemeAnim = function () { root.classList.add('mkf-theme-anim'); setTimeout(function () { root.classList.remove('mkf-theme-anim'); }, 650); };

  function start() {
    safe(theme); safe(mkLive); safe(progress); safe(copyBtns); safe(marquee); safe(social); safe(pill); safe(typewriter);
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', start); else start();
})();
