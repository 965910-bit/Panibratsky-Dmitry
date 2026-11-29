'use strict';
const {test}=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');
test('catalog retains all positions and distinguishes published practices from future work',()=>{
 const p=fs.readFileSync('scm-reading-practice.html','utf8'),w=fs.readFileSync('wiki.html','utf8'),map=fs.readFileSync('sitemap.xml','utf8');
 const ids=[...p.matchAll(/id="book-(\d+)"/g)].map(x=>Number(x[1]));assert.deepEqual(ids,Array.from({length:144},(_,i)=>i+1));
 for(const id of ['contract-control','demand-buffer','packaging-tradeoff','port-queues','supply-finance','supplier-development','digital-integration','responsible-purchasing','warehouse-change','customs-import','green-purchasing','cold-chain','dispatch-change','food-loss','forecast-change','supplier-change','fmea-practice','delivery-failure','purchase-change','network-design','inventory-pooling','promo-plan','multimodal-handoffs','hospitality-waste','catalog']){assert(p.includes(`id="${id}"`));assert(w.includes(`scm-reading-practice.html#${id}`));}
 for(const text of ['не весь каталог издателя','не воспроизводят авторские инструменты','не полноценная методика DDMRP','доказательства не получены','все книги прочитаны']) assert(p.includes(text),text);
 for(const source of ['sustainable-supply-chain-transformation-9781398624092','sustainability_01_henke_9781789662627_pre.pdf','sustainable-procurement-2ed-book-published']) assert(p.includes(source),source);
 assert(map.includes('https://scm-news.ru/scm-reading-practice.html'));assert(w.includes('отдельные прикладные разборы ещё предстоит разработать'));
 assert(Math.abs((30/200-18/150)/(30/200)-.2)<1e-9);assert.equal(500000+300000-(350000+400000),50000);assert(Math.abs(2*Math.sqrt(200)-28.28)<.01);assert.equal(1200-1300,-100);assert.equal(14-8,6);assert.equal(8*2*3,4*4*3);assert.equal(85/100,.85);assert.equal(35/40,.875);assert.equal((100+90)/1000,.19);assert.equal((10+20)/2,15);assert.equal((-10+20)/2,5);assert.equal(100*20*.05,100);assert.equal(60/10+2,8);assert.equal(60/5+2,14);assert.equal(6+2+1,9);assert.equal(1000*3/60,50);assert.equal(120000/(50*600-10000),6);assert.equal(16/20,.8);assert.equal(90+50,140);assert.equal(40+35-30,45);assert.equal(100000*.01,1000);assert.equal(45/50,.9);assert.equal(20*5+40,140);assert.equal(110+30-10,130);assert.equal(10000+3000-(12000+500),500);
});

test('catalog omits the two owner-requested explanatory paragraphs',()=>{
 const p=fs.readFileSync('scm-reading-practice.html','utf8');
 assert(!p.includes('Номера сохранены из рабочего каталога.'));
 assert(!p.includes('Для дополнительных ресурсов издателя может потребоваться'));
 assert(p.includes('id="catalog-search-input"'));
 assert(p.includes('id="book-144"'));
});

test('new sector applications make operational boundaries and unknowns explicit',()=>{
 const p=fs.readFileSync('scm-reading-practice.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['three-pl-data-integration','skill-retention','agricultural-due-diligence']) {assert(p.includes(`id="${id}"`));assert(wiki.includes(`scm-reading-practice.html#${id}`));}
 for(const text of ['Причина расхождения и ответственность неизвестны','не должен начислить ещё 78','не доказывает сохранение навыка у всех 20','не доля товара без вырубки','не юридическое заключение']) assert(p.includes(text),text);
 assert.equal(80-78,2);assert.equal(12/15,.8);assert.equal(70/100,.7);
 for(const url of ['https://www.gs1.org/standards/gs1-system-architecture-document/100','https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.1305.pdf','https://www.prosci.com/methodology/adkar','full-report/component-8.html']) assert(p.includes(url),url);
});

test('sector scenarios identify evidence, limitations and sources',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['us-import-preparation','recruitment-labor-risk','produce-lot-traceability']){assert(page.includes(`id="${id}"`));assert(wiki.includes(`scm-reading-practice.html#${id}`));}
 for(const text of ['не заменяет решение таможни','не оценка для всех работников подрядчика','распределение A по получателям неизвестно','не доказывает полноту записей']) assert(page.includes(text),text);
 for(const source of ['https://www.trade.gov/harmonized-system-hs-codes','https://www.ilo.org/ilo-helpdesk-questions-and-answers-business-and-labour-migration','https://www.gs1.org/standards/fresh-fruit-and-vegetable-traceability-guideline/current-standard']) assert(page.includes(source),source);
 assert.equal(100-98,2);assert.equal(8/40,.2);assert.equal(60+40,90+10);
});

test('financial, forecast and EU import scenarios state boundaries',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['inventory-nrv','forecast-cohort-review','eu-import-preparation']){assert(page.includes(`id="${id}"`));assert(wiki.includes(`scm-reading-practice.html#${id}`));}
 for(const text of ['не автоматический процент уценки','WAPE не определён','страна отправления и страна происхождения не обязательно совпадают','не бухгалтерская консультация']) assert(page.includes(text),text);
 for(const source of ['https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/','https://otexts.com/fpp3/accuracy.html','https://trade.ec.europa.eu/access-to-markets/en/content/tariffs-1']) assert(page.includes(source),source);
 assert.equal(95-12,83);assert.equal(100-83,17);assert.equal(Math.abs(100-80)+Math.abs(50-70),40);assert.equal(40/150*100,26.666666666666668);
});

test('handoffs, returns and promotion reviews preserve decision boundaries',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['dispatch-handover','returns-disposition','promo-review']){assert(page.includes(`id="${id}"`));assert(wiki.includes(`scm-reading-practice.html#${id}`));}
 for(const text of ['не считая молчание приёмом задачи','не доказывает успешного ремонта','не доказывает, что акция вызвала','не выданы за стандарт автоперевозок']) assert(page.includes(text),text);
 for(const source of ['https://www.ahrq.gov/teamstepps-program/curriculum/communication/tools/handoff.html','https://ref.gs1.org/sme-guidance/2d-retail-systems-playbook/','https://otexts.com/fpptr/judgmental-adjustments.html']) assert(page.includes(source),source);
 assert.equal(60+20+10+10,100);assert.equal(Math.abs(1200-1000),200);assert.equal(Math.abs(1200-1300),100);
});

test('warehouse query practice has bounded examples and navigation',()=>{
 const page=fs.readFileSync('scm-practical-guides.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['picking-error-reduction','food-warehouse-operations','cost-per-fulfilled-order']){assert(page.includes(`id="${id}"`));assert(wiki.includes(`scm-practical-guides.html#${id}`));}
 for(const text of ['не доля ошибочных заказов','не доказывает верное количество','Одного температурного режима для всех продуктов нет','при нулевом числе заказов показатель не определён','не тождественен второй метрике APQC']) assert(page.includes(text),text);
 assert.equal(8/200,.04);assert.equal(70+20+10,100);assert.equal((60000+40000)/1000,100);
});

test('digital warehouse scenarios define model, cohort and financial limits',()=>{
 const wiki=fs.readFileSync('wiki.html','utf8');
 for(const [file,id] of [['scm-network-operations.html','warehouse-automation-evaluation'],['scm-academy.html','warehouse-digital-twin'],['scm-practical-guides.html','ecommerce-warehouse-flow']]){const p=fs.readFileSync(file,'utf8');assert(p.includes(`id="${id}"`));assert(wiki.includes(`${file}#${id}`));}
 const n=fs.readFileSync('scm-network-operations.html','utf8'),a=fs.readFileSync('scm-academy.html','utf8'),g=fs.readFileSync('scm-practical-guides.html','utf8');
 assert(n.includes('не равна подтверждённой экономии денег'));assert(n.includes('не наступает'));assert(a.includes('расчёт мощности, а не работающий цифровой двойник'));assert(g.includes('зарезервировать оба полностью нельзя'));
 assert.equal(240000/(100000-40000),4);assert.equal(2*8,16);assert.equal(100-20-10,70);
});

test('retail distribution and partner continuity distinguish evidence and assumptions',()=>{
 const wiki=fs.readFileSync('wiki.html','utf8');
 for(const [file,id] of [['scm-practical-guides.html','retail-distribution-center'],['scm-network-operations.html','retail-fmcg-last-mile'],['scm-reading-practice.html','partner-cyber-continuity']]) {assert(fs.readFileSync(file,'utf8').includes(`id="${id}"`));assert(wiki.includes(`${file}#${id}`));}
 assert(fs.readFileSync('scm-network-operations.html','utf8').includes('не доказательство утраты десяти коробов'));
 assert(fs.readFileSync('scm-reading-practice.html','utf8').includes('Повторно проводить все 20 нельзя'));
 assert.equal(60+50-90,20);assert.equal(90/100,.9);assert.equal(20-15,5);
});


test('reorder data practice makes demand and arrival limitations actionable',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8');
 for(const text of ['id="reorder-data-quality"','незавершённые поставки','Не подменяйте неизвестный потерянный спрос нулём','срок до первой частичной поставки не равен','90 + 40 − 30 = 100','вероятность цикла без дефицита и доля удовлетворённого спроса','https://ddu.ext.unb.ca/4690/Lecture_notes/Lec2.pdf','https://openstax.org/books/introduction-business-2e/pages/10-4-pulling-it-together-resource-planning']) assert(page.includes(text),text);
 assert.equal(90+40-30,100);
 for(const file of ['reorder-point-calculator.html','safety-stock-calculator.html']) assert(fs.readFileSync(file,'utf8').includes('scm-reading-practice.html#reorder-data-quality'));
});


test('forecast backtest preserves information available at decision time',()=>{
 const p=fs.readFileSync('scm-reading-practice.html','utf8');
 for(const t of ['id="forecast-vintage-test"','исправленные остатки из будущего','не исключайте их только у проигрывающего метода','не установленный факт','40 — продажи, а не подтверждённый полный спрос','не доказывает лучшего прогноза реального спроса','https://dspace.mit.edu/handle/1721.1/117976']) assert(p.includes(t),t);
 assert.equal(Math.abs(100-80)+Math.abs(40-60),40);assert.equal(Math.abs(100-90)+Math.abs(40-50),20);
 assert(fs.readFileSync('scm-advanced-practice.html','utf8').includes('scm-reading-practice.html#forecast-vintage-test'));
});

test('book 142 integration practice covers partial shipments and preserves scope',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8'),wiki=fs.readFileSync('wiki.html','utf8');
 for(const phrase of ['id="order-warehouse-integration"','не пересказ закрытых глав','Принятое сообщение — не подтверждение резерва','Частичная отгрузка не означает закрытие всего заказа','данные различаются','по исходному заказу не исполнено 2','доступность неизвестна','не гарантирует экономию'])assert(page.includes(phrase),phrase);
 assert(wiki.includes('scm-reading-practice.html#order-warehouse-integration'));
 assert(wiki.includes('Цифровая интеграция SCM: расширение на другие процессы и технологии.'));
 assert.equal(10-5-3,2);assert.equal(8-5-3,0);
});

test('passenger service plan retains a catalog subject and separates service metrics',()=>{
 const p=fs.readFileSync('scm-reading-practice.html','utf8'),w=fs.readFileSync('wiki.html','utf8');
 for(const text of ['id="passenger-service-plan"','не пересказ закрытых глав','не показывают всех людей','не весь необходимый парк','около 84,2%','не отраслевой норматив']) assert(p.includes(text),text);
 assert(w.includes('scm-reading-practice.html#passenger-service-plan')); assert(!p.includes('приоритет ниже, если сайт сосредоточен'));assert(!p.includes('id="bridge-leadership-practice"'));
 assert.equal(Math.ceil(70/15),5);assert.equal(95/100,.95);
});

test('all five requested directions have visible starting cards, with remaining work retained',()=>{
 const page=fs.readFileSync('scm-reading-practice.html','utf8'), wiki=fs.readFileSync('wiki.html','utf8');
 for(const id of ['direction-digital','direction-sustainable','direction-change','direction-international','direction-adjacent']){
  assert(page.includes(`id="${id}"`));assert(wiki.includes(`scm-reading-practice.html#${id}`));
 }
 for(const phrase of ['не означают, что содержание всех книг','Технология сама по себе эффекта не гарантирует','не доказывают применение навыка','не таможенное или юридическое заключение']) assert(page.includes(phrase),phrase);
 assert(wiki.includes('Темы для будущих материалов'));
});
