/* EN / ES switch.
   English is the source language of every page. When Spanish is chosen, the dictionary in i18n-es.js is
   loaded and the text on screen (including what scripts and charts draw later) is replaced in the browser.
   No external translation service is used. A sentence that is not in the dictionary stays in English.
   Numbers and dates change every week, so dictionary keys carry '#' for a number and '@' for a month or
   weekday; in a translation '#'/'@' take the next value in order and {n} takes the n-th value. */
(function () {
  'use strict';
  var STORE = 'permian-lang';
  var script = document.currentScript;
  var base = script ? script.src.replace(/i18n\.js.*$/, '') : '';

  function stored() { try { return localStorage.getItem(STORE); } catch (e) { return null; } }
  function remember(v) { try { localStorage.setItem(STORE, v); } catch (e) { /* storage blocked: the URL carries it */ } }

  var asked = new URLSearchParams(location.search).get('lang');
  var lang = asked === 'es' || asked === 'en' ? asked : (stored() === 'es' ? 'es' : 'en');
  if (asked === 'es' || asked === 'en') remember(asked);

  function addSwitch() {
    var nav = document.querySelector('.pagenav .wrap');
    if (!nav) return;
    var box = document.createElement('div');
    box.className = 'langsw';
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', 'Language / Idioma');
    box.setAttribute('data-noi18n', '');
    ['en', 'es'].forEach(function (code) {
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = code.toUpperCase();
      b.lang = code;
      b.title = code === 'en' ? 'English' : 'Español';
      b.setAttribute('aria-pressed', code === lang ? 'true' : 'false');
      b.onclick = function () {
        if (code === lang) return;
        remember(code);
        var u = new URL(location.href);
        if (code === 'es') u.searchParams.set('lang', 'es'); else u.searchParams.delete('lang');
        if (u.href === location.href) location.reload(); else location.assign(u.href);
      };
      box.appendChild(b);
    });
    nav.appendChild(box);
  }

  var TOKEN = /\d{4}-\d{2}(?:-\d{2})?|(?<![A-Za-z])[+\-−]?\$?\d(?:[\d,]*\d)?(?:\.\d+)?|\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Mon|Tue|Wed|Thu|Fri|Sat|Sun|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b/g;
  var WORDS = {
    January: 'enero', February: 'febrero', March: 'marzo', April: 'abril', May: 'mayo', June: 'junio', July: 'julio',
    August: 'agosto', September: 'septiembre', October: 'octubre', November: 'noviembre', December: 'diciembre',
    Jan: 'ene', Feb: 'feb', Mar: 'mar', Apr: 'abr', Jun: 'jun', Jul: 'jul', Aug: 'ago', Sep: 'sep', Oct: 'oct',
    Nov: 'nov', Dec: 'dic', Mon: 'lun', Tue: 'mar', Wed: 'mié', Thu: 'jue', Fri: 'vie', Sat: 'sáb', Sun: 'dom'
  };
  var SKIP = 'script,style,noscript,code,pre,textarea,[data-noi18n]';
  var ATTRS = ['title', 'aria-label', 'placeholder', 'alt'];
  var DICT = {};

  // Returns the Spanish text, or null when there is nothing to change.
  function translate(text) {
    var norm = String(text).replace(/\s+/g, ' ').trim();
    if (!/[A-Za-z]{2}/.test(norm)) return null;
    var values = [];
    var key = norm.replace(/#/g, '♯').replace(TOKEN, function (m) {
      values.push(m);
      return WORDS[m] ? '@' : '#';
    }).replace(/#(st|nd|rd)\b/g, '#th');
    var out = Object.prototype.hasOwnProperty.call(DICT, key) ? DICT[key] : null;
    if (out === null) {
      if (/^[#@ ,.:–\-·→()\/]+$/.test(key) && key.indexOf('@') > -1) out = key;   // dates and axis labels
      else return byParts(norm);
    }
    var named = {};
    out.replace(/\{(\d+)\}/g, function (m, i) { named[i] = true; return m; });
    var next = 0;
    out = out.replace(/\{(\d+)\}|[#@]/g, function (m, i) {
      var v;
      if (i !== undefined) v = values[+i];
      else { while (named[next]) next++; v = values[next++]; }
      return v === undefined ? m : (WORDS[v] || v);
    });
    return out.replace(/♯/g, '#');
  }
  // Chart hovers and status lines join independent pieces with ' · ' or ' : '.
  function byParts(norm) {
    var pieces = norm.split(/( · | : |: )/);
    if (pieces.length < 2) return null;
    var changed = false;
    var out = pieces.map(function (p, i) {
      if (i % 2) return p;
      var t = translate(p);
      if (t === null) return p;
      changed = true;
      return t;
    });
    return changed ? out.join('') : null;
  }

  function doText(node) {
    var v = node.nodeValue, p = node.parentNode;
    if (!v || v === node.__es || !p || (p.closest && p.closest(SKIP))) return;
    var t = translate(v);
    if (t === null) return;
    var out = v.match(/^\s*/)[0] + t + v.match(/\s*$/)[0];
    if (out !== v) { node.__es = out; node.nodeValue = out; }
  }
  function doAttrs(el) {
    if (el.closest(SKIP)) return;
    ATTRS.forEach(function (a) {
      var v = el.getAttribute(a);
      if (!v || (el.__es && el.__es[a] === v)) return;
      var t = translate(v);
      if (t !== null && t !== v) { (el.__es = el.__es || {})[a] = t; el.setAttribute(a, t); }
    });
  }
  function walk(root) {
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1) return;
    doAttrs(root);
    var w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) { if (n.nodeType === 3) doText(n); else doAttrs(n); }
  }
  function start() {
    DICT = window.PERMIAN_ES || {};
    document.documentElement.lang = 'es';
    var t = translate(document.title);
    if (t !== null) document.title = t;
    walk(document.body);
    new MutationObserver(function (list) {
      list.forEach(function (m) {
        if (m.type === 'childList') Array.prototype.forEach.call(m.addedNodes, walk);
        else if (m.type === 'characterData') doText(m.target);
        else doAttrs(m.target);
      });
    }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  addSwitch();
  if (lang === 'es') {
    var d = document.createElement('script');
    d.src = base + 'i18n-es.js';
    d.onload = start;
    document.head.appendChild(d);
  }
})();
