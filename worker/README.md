# Свой счётчик посещаемости (scm-pv)

Первопартийный счётчик страниц: Cloudflare Worker перед GitHub Pages
вставляет в каждый HTML бит `/api/pv.js`, считает просмотры в D1
(день/час/путь) и отдаёт агрегаты на `/api/pv/stats` — мгновенно, без
cookie, без Google/Яндекс, без согласия на аналитику и без задержек
обработки.

## Почему Worker, а не сервер

Сайт статический на GitHub Pages — своего сервера нет. Worker живёт на
домене scm-news.ru (после переноса NS в Cloudflare) и проксирует Pages,
поэтому бит и статистика — тот же origin, что и сайт.

## Что делает владелец (один раз)

1. В Cloudflare: Add a site → `scm-news.ru` → сменить NS-серверы зоны
   у Reg.ru на выданные Cloudflare (зона должна стать Active).
2. Проверить, что репозиториевый секрет `CLOUDFLARE_API_TOKEN` имеет
   права: Zone / Zone Read, Account / D1 Edit, Account / Workers Scripts
   Edit (секреты `CLOUDFLARE_API_TOKEN` и `CLOUDFLARE_ACCOUNT_ID` уже
   заведены — новых в чат не присылать).
3. Сказать агенту «готово» — агент запустит workflow `worker-deploy`.

## Что делает worker-deploy

`scripts/pv_counter_provision.py` (повторно безопасно): проверяет зону,
создаёт при необходимости базу `scm-pv`, применяет схему, вписывает
`database_id` в `worker/wrangler.toml`; затем `wrangler deploy`
(закреплённая версия) публикует Worker на маршрут `scm-news.ru/*`.

## Проверка

```bash
curl -s https://scm-news.ru/api/pv/stats   # {"ok":true,"today":…}
curl -s https://scm-news.ru/ | grep /api/pv.js   # бит вставлен
```

Блок «Своя посещаемость» в кабинете читает тот же `/api/pv/stats`.

## Приватность

Только день/час/путь: без cookie, без IP, без реферера, без браузерного
хранилища; боты отфильтровываются по User-Agent (не сохраняется),
DNT/GPC уважаются. Схема: `pv_daily(day, hour, path, views)`.
