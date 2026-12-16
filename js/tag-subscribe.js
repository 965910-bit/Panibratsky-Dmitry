/* Tag subscription (ecosystem loop П2): subscribe to updates on scm-news.ru
 * by topic. Writes { email, source: 'tags:<topic>' } into Supabase
 * subscribers (anon + RLS insert). Honest result: success only after the
 * API confirms. No cookies, no client-side PII storage. */
(function () {
  'use strict';

  var CFG = window.SCM_SUPABASE || {
    url: 'https://wutccqywflfwqmjnjssi.supabase.co',
    anonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind1dGNjcXl3Zmxmd3Ftam5qc3NpIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTczNjEwMDEsImV4cCI6MjExMjkzNzAwMX0.gfbL63TRv6U7jLOJ4x8Y-TjUe6AsmLkE9YepW9D3HYA',
  };

  var currentTopic = 'все темы';

  function setTopic(t) { currentTopic = t || 'все темы'; }

  async function subscribe(email, topic) {
    var res = await fetch(CFG.url + '/rest/v1/subscribers', {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        'apikey': CFG.anonKey,
        'authorization': 'Bearer ' + CFG.anonKey,
        'prefer': 'return=minimal',
      },
      body: JSON.stringify({
        email: String(email || '').trim().slice(0, 200),
        source: 'tags:' + String(topic || 'все темы').slice(0, 80),
      }),
    });
    if (!res.ok && res.status !== 201) throw new Error('http_' + res.status);
    return true;
  }

  // Exposed for the inline form on tags.html.
  window.SCMTagSubscribe = {
    setTopic: setTopic,
    subscribe: subscribe,
    get topic() { return currentTopic; },
  };
})();
