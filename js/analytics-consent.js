/* Optional analytics: no analytics vendor is loaded before the visitor opts in.
 * This is a technical control, not a substitute for a privacy/legal review. */
(function () {
  'use strict';
  // Scope expanded beyond v1's notice: retain old refusals, never reuse an old opt-in.
  const key = 'scm_analytics_choice_v2';
  const sessionDeny = 'scm_analytics_session_deny_v2';
  const noticeDismissed = 'scm_analytics_notice_dismissed_v2';
  let choice = null;
  try {
    if (sessionStorage.getItem(sessionDeny) === 'yes') choice = 'no';
    else {
      const saved = localStorage.getItem(key);
      if (saved === 'yes' || saved === 'no') choice = saved;
      else if (localStorage.getItem('scm_analytics_choice_v1') === 'no') choice = 'no';
    }
  } catch (_) { /* no stored opt-in when storage is unavailable */ }
  let started = false;
  let everStarted = false;
  const addedScripts = [];
  let channel = null;
  try { channel = new BroadcastChannel('scm-analytics-choice-v2'); } catch (_) {}
  const gaPages = new Set(["/index.html", "/", "/about.html", "/blog.html", "/scm-problems.html", "/career.html", "/contact.html", "/experience.html", "/expertise.html", "/prompts.html", "/trends.html", "/calculators.html", "/certificates.html", "/projects.html", "/business-plan.html", "/tools.html", "/wiki.html", "/trends-logistics.html", "/scm-review-questions.html", "/scm-metrics.html", "/inventory-turnover-calculator.html", "/safety-stock-calculator.html", "/reorder-point-calculator.html", "/scm-diagnostic.html", "/scm-knowledge.html", "/scm-encyclopedia.html", "/scm-practical-guides.html", "/scm-academy.html", "/scm-internal-academy.html", "/scm-navigator.html", "/scm-advanced-practice.html", "/scm-case-lab.html", "/scm-leader-map.html", "/scm-sector-cases.html", "/scm-architect.html", "/scm-topic-catalog.html", "/scm-network-operations.html", "/scm-warehouse-equipment.html", "/scm-procurement-practice.html", "/scm-flow-practice.html", "/scm-improvement-practice.html", "/scm-data-practice.html", "/scm-future-practice.html", "/scm-toolkit-guide.html", "/scm-sustainable-practice.html", "/scm-reading-practice.html", "/analytics.html", "/library.html", "/inventory-methodology.html", "/scm-case-studies.html", "/scm-book-worksheet.html", "/digest.html", "/tags.html", "/kpi-center.html", "/vizitka.html", "/reviews.html"]);
  function addScript(url) {
    const script = document.createElement('script');
    script.async = true; script.src = url; addedScripts.push(script); document.head.appendChild(script);
  }
  function startAnalytics() {
    if (started) return;
    started = true; everStarted = true;
    const pageUrl = location.origin + location.pathname;
    let referrer = '';
    try { if (document.referrer) referrer = new URL(document.referrer).origin + '/'; } catch (_) {}
    window.ym = window.ym || function () { (window.ym.a = window.ym.a || []).push(arguments); };
    window.ym.l = Date.now();
    window.ym(108401876, 'init', {webvisor:false, clickmap:false, trackLinks:false, accurateTrackBounce:true, url:pageUrl, referrer:referrer});
    addScript('https://mc.yandex.ru/metrika/tag.js?id=108401876');
    // Every explicitly allowlisted public page receives GA4 only after the v2 choice.
    // Automatic form, site-search and outbound events remain disabled in the stream.
    if (gaPages.has(location.pathname)) {
      window.dataLayer = window.dataLayer || [];
      window.gtag = window.gtag || function () { window.dataLayer.push(arguments); };
      window.gtag('js', new Date());
      window.gtag('config', 'G-DM41FJYWX0', {page_location:pageUrl, page_referrer:referrer});
      addScript('https://www.googletagmanager.com/gtag/js?id=G-DM41FJYWX0');
    }
  }
  const style = document.createElement('style');
  style.textContent = '.analytics-choice{box-sizing:border-box;position:fixed;z-index:2147483647;left:12px;bottom:12px;width:min(460px,calc(100% - 24px));max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px);overflow-y:auto;overscroll-behavior:contain;background:#fff;color:#142033;border:1px solid #536477;border-radius:8px;padding:16px;font:15px/1.5 Arial,sans-serif;box-shadow:0 4px 20px #0004}.analytics-choice[hidden]{display:none}.analytics-choice p{margin:0 0 12px}.analytics-choice button,.analytics-settings{font:inherit;cursor:pointer;border:1px solid #31445d;border-radius:5px;padding:8px 12px;margin:3px;background:#fff;color:#142033}.analytics-choice button[data-choice="yes"]{background:#163e78;color:#fff}.analytics-choice .analytics-close{float:right;width:44px;height:44px;padding:0;margin:0 0 4px 8px;font-size:24px;line-height:1}.analytics-settings{position:fixed;z-index:2147483646;right:8px;bottom:8px;font:12px Arial,sans-serif;background:#fff;color:#142033}.analytics-choice button:focus-visible,.analytics-settings:focus-visible{outline:3px solid #ed9000;outline-offset:2px}@media print{.analytics-choice,.analytics-settings{display:none!important}}';
  document.head.appendChild(style);
  const panel = document.createElement('section');
  panel.id = 'analytics-choice-panel'; panel.className = 'analytics-choice'; panel.setAttribute('aria-label', 'Настройки аналитики');
  panel.innerHTML = '<button type="button" class="analytics-close" aria-label="Закрыть настройки аналитики">×</button><p>С вашего разрешения сайт использует Яндекс Метрику и Google Analytics для статистики посещений и кликов. Можно отказаться или изменить выбор в любое время. Ответы чек-листа и значения расчётов не передаются нашими событиями. Если вы ещё не разрешали аналитику, закрытие её не включает.</p><button type="button" data-choice="yes">Разрешить аналитику</button><button type="button" data-choice="no">Отказаться</button>';
  const settings = document.createElement('button');
  settings.type = 'button'; settings.className = 'analytics-settings'; settings.textContent = 'Настройки аналитики';
  settings.setAttribute('aria-controls', panel.id);
  let dismissed = false;
  try { dismissed = sessionStorage.getItem(noticeDismissed) === 'yes'; } catch (_) {}
  panel.hidden = choice === 'yes' || choice === 'no' || dismissed;
  settings.setAttribute('aria-expanded', String(!panel.hidden));
  document.body.append(panel, settings);
  settings.addEventListener('click', function () { panel.hidden = !panel.hidden; settings.setAttribute('aria-expanded', String(!panel.hidden)); if (!panel.hidden) panel.querySelector('button').focus(); });
  function closeNotice() {
    // Closing is not consent or refusal. Suppress only this session's notice;
    // a fresh visit still cannot start analytics until the visitor opts in.
    if (choice === null) { try { sessionStorage.setItem(noticeDismissed, 'yes'); } catch (_) {} }
    panel.hidden = true; settings.setAttribute('aria-expanded', 'false');
    settings.focus({preventScroll:true});
  }
  panel.querySelector('.analytics-close').addEventListener('click', closeNotice);
  panel.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeNotice(); }
  });
  const message = document.createElement('p');
  message.setAttribute('role', 'status');
  message.hidden = true;
  panel.appendChild(message);
  function tell(text) {
    message.textContent = text; message.hidden = false; panel.hidden = false;
    settings.setAttribute('aria-expanded', 'true');
  }
  function stopAnalytics() {
    if (!everStarted) return;
    // Vendor APIs and the disable flag reduce activity in this open tab.
    // A reload is still required to unload code that has already executed.
    window['ga-disable-G-DM41FJYWX0'] = true;
    try { if (typeof window.ym === 'function') window.ym(108401876, 'destruct'); } catch (_) {}
    try { if (window.ym && Array.isArray(window.ym.a)) window.ym.a.length = 0; } catch (_) {}
    for (const script of addedScripts) script.remove();
    window.ym = undefined; window.gtag = undefined;
    started = false;
  }
  function rememberSessionDeny() {
    try { sessionStorage.setItem(sessionDeny, 'yes'); } catch (_) {}
  }
  function externalRefusal() {
    choice = 'no';
    if (!everStarted) { panel.hidden = true; settings.setAttribute('aria-expanded', 'false'); return; }
    rememberSessionDeny();
    stopAnalytics();
    tell('Аналитика отключена в этой вкладке. Чтобы выгрузить ранее загруженные счётчики, сохраните данные и обновите вкладку.');
  }
  window.addEventListener('storage', function (event) {
    if (event.key === key && event.newValue !== 'yes') externalRefusal();
  });
  if (channel) channel.addEventListener('message', function (event) {
    if (event.data === 'no') externalRefusal();
  });
  panel.addEventListener('click', function (event) {
    const button = event.target.closest('button[data-choice]');
    if (!button) return;
    const next = button.dataset.choice;
    if (next !== 'yes' && next !== 'no') return;
    let stored = false;
    try { localStorage.setItem(key, next); stored = localStorage.getItem(key) === next; } catch (_) {}
    if (next === 'no') {
      choice = 'no';
      try { if (channel) channel.postMessage('no'); } catch (_) {}
      if (!stored) {
        rememberSessionDeny(); stopAnalytics();
        tell('Не удалось сохранить отказ. Сохраните данные и закройте вкладки сайта; проверьте доступ к хранилищу браузера.');
      } else if (everStarted) {
        location.reload(); // fully unload vendors; persisted no prevents restart
      } else { panel.hidden = true; settings.setAttribute('aria-expanded', 'false'); }
      return;
    }
    if (!stored) {
      tell('Не удалось сохранить выбор. Разрешите хранение данных в браузере и повторите выбор.');
      return;
    }
    try { sessionStorage.removeItem(sessionDeny); } catch (_) {}
    choice = 'yes'; panel.hidden = true; settings.setAttribute('aria-expanded', 'false');
    if (everStarted && !started) location.reload(); // do not initialize vendors twice
    else startAnalytics();
  });
  if (choice === 'yes') startAnalytics();
})();
