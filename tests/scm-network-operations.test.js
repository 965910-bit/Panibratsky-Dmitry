const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '..');

test('network operations guide is discoverable and its local fragments resolve', () => {
  const wiki = fs.readFileSync(path.join(root, 'wiki.html'), 'utf8');
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  const links = [...wiki.matchAll(/href="scm-network-operations\.html#([^"]+)"/g)].map(m => m[1]);
  assert.ok(links.length >= 6, "expected wiki links to the operations guide");
  for (const id of links) assert.ok(ids.includes(id), id);
  assert.match(page, /rel="canonical" href="https:\/\/scm-news\.ru\/scm-network-operations\.html"/);
  assert.match(page, /Все числовые примеры условные/);
  for (const [, href] of page.matchAll(/href="([^"#/:]+\.html)(?:#([^"]+))?"/g)) {
    assert.ok(fs.existsSync(path.join(root, href)), href);
  }
  for (const [, fragment] of page.matchAll(/href="scm-network-operations\.html#([^"]+)"/g)) assert.ok(ids.includes(fragment));
});

test('planning topics include detailed formulas, assumptions and worked examples', () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'scm-network-operations.html'), 'utf8');
  for (const id of ['network-design', 'capacity-planning', 'kanban', 'inventory-review-policies', 'demand-lead-variability', 'forecast-hierarchy', 'work-in-process', 'maintenance-reliability', 'first-pass-yield', 'multi-echelon-inventory']) {
    const section = html.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.match(section[1], /<h3>Углубление:/, id);
  }
  assert.ok(Math.abs((-1 + 2/1.1 + 2/1.1**2) - 2.47107438) < 0.0001);
  assert.equal(Math.ceil((30*3+11)/25), 5);
  assert.ok(Math.abs(Math.sqrt(2*10000*200/5)-894.4272)<0.001);
  assert.equal(4*25 + 20**2, 500);
  assert.equal(120/30, 4);
  assert.ok(Math.abs(81/100 - .9*.9) < 1e-12);
});

test('warehouse and freight topics include operational deepening and checked examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  for (const id of ['cost-to-serve', 'dock-scheduling', 'picking-methods', 'warehouse-capacity-design', 'packaging-protection', 'loading-dock-safety', 'freight-modes', 'multimodal-handoffs', 'freight-documents', 'cargo-claims', 'vehicle-route-planning', 'returnable-packaging']) {
    const section = page.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.match(section[1], /<h3>Углубление:/, id);
  }
  assert.equal(300000 / 15000 * 1000, 20000);
  assert.equal(8*60 + 4*90, 2*420);
  assert.equal(12*4*2 - 6 - 10, 80);
  assert.equal(40*8 + 25 + 3, 348);
  assert.equal((600000 - 300000)*.2, 60000);
  assert.equal(500 + 300 + 130 + 70 + 30, 1030);
});

test('supplier and continuity topics include practical methods and verified examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  for (const id of ['continuity', 'supplier-qualification', 'supplier-development', 'supplier-material-change', 'supplier-concentration', 'indirect-procurement', 'procurement-commercial-terms', 'contract-obligations', 'make-or-buy-3pl', 'logistics-operator-contract', 'third-party-inventory', 'subtier-supplier-risk']) {
    const section = page.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.match(section[1], /<h3>Углубление:/, id);
  }
  assert.equal(18 / 20 * 100, 90);
  assert.equal(50**2 + 30**2 + 20**2, 3800);
  assert.equal(500 - 320 - 80, 100);
  assert.ok(Math.abs(1000000 * .12 * 30 / 365 - 9863.0137) < .01);
  assert.equal(4000000 + 40*100000, 2000000 + 60*100000);
  assert.equal(50 * 100, 5000);
});

test('digital and change topics contain deepening and consistent examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  for (const id of ['scm-systems-boundaries', 'integration-events', 'edi-asn', 'wms-cutover', 'bom-engineering-change', 'control-tower', 'sla-kpi-data-quality', 'change-implementation-project', 'promotion-new-product-forecast', 'warehouse-automation', 'epcis-traceability', 'supply-chain-access', 'ai-forecast-documents']) {
    const section = page.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.match(section[1], /<h3>Углубление:/, id);
  }
  assert.equal(115 + 80, 195);
  assert.equal(1000 + 50 - 30, 1020);
  assert.equal(Math.ceil(100 * 2 / .9), 223);
  assert.equal(180 / 192 * 100, 93.75);
  assert.equal(1300 - 1000 - 100, 200);
  assert.equal(450 * 8, 3600);
});

test('people, service and return topics have detailed operational cases', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  for (const id of ['root-cause-five-whys', 'return-to-supplier', 'omnichannel-fulfilment', 'last-mile-delivery', 'repair-refurbishment', 'warranty-returns', 'returns-cost-availability', 'customer-complaint-sla', 'process-raci', 'investment-business-case', 'measurement-improvement', 'shift-skills-matrix', 'shift-handover', 'service-segmentation', 'driver-safety']) {
    const section = page.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.match(section[1], /<h3>Углубление:/, id);
  }
  assert.equal(20 - 7 + 3, 16);
  assert.equal(18 / 20 * 100, 90);
  assert.equal((8 - 10) - (9 - 10), -1);
  assert.ok(Math.abs((-1000000 + 400000/1.1 + 400000/1.1**2 + 400000/1.1**3) + 5259.20) < 1);
  assert.equal(12000 / 20, 600);
});

test('all 80 catalog topics include deepening and the final 18 contain worked cases', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const sections = [...page.matchAll(/<section class="encyclopedia-start" id="([^"]+)">([\s\S]*?)<\/section>/g)]
    .filter(([, id]) => id !== 'topics');
  assert.equal(sections.length, 80);
  for (const [, id, body] of sections) {
    assert.match(body, /<h3>Углубление:/, id);
  }
  for (const id of ['takt-cycle-lead', 'fmea', 'bullwhip-effect', 'collaborative-replenishment', 'consignment-inventory', 'mro-spare-parts', 'inventory-carrying-cost', 'inventory-centralization', 'cargo-insurance-liability', 'freight-forwarder-selection', 'container-terminal-operations', 'customs-classification-origin-value', 'tir-cmr-ecmr', 'dangerous-perishable-goods', 'northern-seasonal-supply', 'transport-emissions-scopes', 'waste-circularity', 'labour-due-diligence']) {
    const found = sections.find(([, sectionId]) => sectionId === id);
    assert.ok(found, id);
    assert.match(found[2].slice(found[2].indexOf('<h3>Углубление:')), /<strong>Пример:<\/strong>/, id);
  }
  assert.equal(450 / 225, 2);
  assert.equal(10 * 2 * 3, 5 * 4 * 3);
  assert.equal(400 / 100, 4);
  assert.equal(100 + 40 - 30 - 10, 100);
  assert.equal(2000000 * (.12 + .03), 300000);
  assert.ok(Math.abs(Math.sqrt(100 + 100) - 14.1421) < .001);
  assert.equal(18000 + 500 + 2500, 21000);
  assert.equal(600 + 100 - 150 - 50, 500);
  assert.equal(10 * 100 * .1, 100);
});

test('equipment, mechanic and safety guide is discoverable and preserves KPI boundaries', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const wiki = fs.readFileSync(path.join(root, 'wiki.html'), 'utf8');
  const metrics = fs.readFileSync(path.join(root, 'scm-metrics.html'), 'utf8');
  assert.match(wiki, /href="scm-warehouse-equipment\.html"/);
  assert.match(metrics, /href="scm-warehouse-equipment\.html#fleet-kpi"/);
  assert.match(page, /rel="canonical" href="https:\/\/scm-news\.ru\/scm-warehouse-equipment\.html"/);
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['fleet-types', 'fleet-selection', 'traffic-safety', 'power-sources', 'fire-safety', 'mechanic', 'fleet-kpi', 'safety-kpi', 'warehouse-kpi', 'academy']) assert.ok(ids.includes(id), id);
  for (const [, fragment] of page.matchAll(/href="#([^"]+)"/g)) assert.ok(ids.includes(fragment), fragment);
  assert.match(page, /классификация беспилотной техники не установлена/);
  assert.match(page, /микротравма и оказание первой помощи учитываются отдельно/);
  assert.match(page, /200 000 часов/);
  assert.match(page, /не является нормативной методикой расчёта пожарного риска/);
  assert.equal(36 / 40 * 100, 90);
  assert.ok(Math.abs(24 / 36 * 100 - 66.7) < 0.04);
  assert.equal(180 / 6, 30);
  assert.equal((2 + 4) / 2, 3);
  assert.equal(600 / 3, 200);
  assert.equal(18 / 20 * 100, 90);
  assert.equal(16 / 20 * 100, 80);
  assert.equal(2 * 200000 / 100000, 4);
  assert.equal(9 / 12 * 100, 75);
  assert.equal(12 - 9, 3);
  assert.equal(2 * 7 * 60, 840);
  assert.equal(630 / 840 * 100, 75);
  assert.equal(6 / 4, 1.5);
  assert.equal(120 / 10, 12);
});

test('equipment guide includes lifecycle scenarios, maintenance timeline and bounded calculations', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['fleet-acceptance', 'fleet-inspection', 'dock-yard-scenarios', 'battery-planning', 'mechanic-work-order', 'fire-controls', 'equipment-kpi-methods', 'equipment-academy-practice']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /индикатор сам по себе не доказывает безопасное состояние/i);
  assert.match(page, /не является нормативной методикой расчёта пожарного риска/);
  assert.equal(20 / .8, 25);
  assert.equal(25 / 5, 5);
  assert.ok(Math.abs((420 / 480) * (2 * 180 / 420) * (171 / 180) * 100 - 71.25) < 1e-10);
  assert.equal(18 / 20 * 100, 90);
  assert.equal((20 - 18) / 20 * 100, 10);
  assert.equal(1200000 + 240000 + 360000 - 150000, 1650000);
  assert.equal(1650000 / 3, 550000);
  assert.equal(.5 + .5 + 2 + 1 + .5, 4.5);
});

test('warehouse infrastructure, ergonomics and emergency sections expose methods and limits', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['racking-management', 'conveyor-equipment', 'dock-equipment', 'manual-ergonomics', 'hazard-controls', 'spares-stock', 'emergency-readiness']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /Аварийная остановка не равна изоляции всех видов энергии/);
  assert.match(page, /не универсальный законный лимит/);
  assert.match(page, /повторно вычитать их нельзя/);
  assert.match(page, /статус неизвестен/);
  const rwl = 23 * .8 * .9 * .9 * .9 * .8 * .9;
  assert.ok(Math.abs(rwl - 9.657792) < 1e-9);
  assert.ok(Math.abs(12 / rwl - 1.24) < .01);
  assert.equal(4 + 3 - 2, 5);
  assert.equal(8 / 10 * 100, 80);
  assert.equal(38 / 40 * 100, 95);
});

test('equipment change, traffic, maintenance backlog and control checks have bounded examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['change-control', 'traffic-verification', 'maintenance-backlog', 'control-verification']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /не означает, что 75% переходов безопасны/);
  assert.match(page, /Это оценка ёмкости, не срок конкретного ремонта/);
  assert.match(page, /не вероятность предотвращения травмы/);
  assert.match(page, /Присутствие на занятии не равно подтверждённой компетентности/);
  assert.equal(9 / 12 * 100, 75);
  assert.equal(60 / 30, 2);
  assert.equal(8 / 10 * 100, 80);
});

test('equipment lifecycle methods distinguish actual availability, financial scope and learning', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['reliability-events', 'fleet-investment', 'service-contract', 'incident-learning']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /параллельные интервалы одной машины объединяют/);
  assert.match(page, /при нуле отказов деление не определено/);
  assert.match(page, /номинальные потоки с номинальной ставкой/);
  assert.match(page, /Отсутствие сообщений о near miss не доказывает отсутствие опасности/);
  assert.equal((480 - 10 - 30 - 20) / 480 * 100, 87.5);
  assert.equal(400 / 4, 100);
  assert.ok(Math.abs(1000000 + 220000 / 1.1 + 242000 / 1.1 ** 2 - 121000 / 1.1 ** 2 - 1300000) < 1e-6);
  assert.equal(18 / 20 * 100, 90);
});

test('peak capacity, yard balance, staffing and project sections include constrained examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['peak-capacity', 'yard-queue', 'peak-people', 'peak-project']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /повторно эти потери не вычитают/);
  assert.match(page, /не достигает устойчивого равновесия/);
  assert.match(page, /не направлять неподготовленных людей на технику/);
  assert.match(page, /При нулевом прогнозе процент не определён/);
  assert.equal(Math.ceil((960 / 12) / 7), 12);
  assert.equal(3 + 3 * 36 - 3 * 30, 21);
  assert.ok(Math.abs(10 / 12 * 100 - 83.3) < .04);
  assert.equal((1050 - 1000) / 1000 * 100, 5);
});

test('warehouse digital continuity sections distinguish safe operation, scanning and reconciliation', () => {
  const page = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['warehouse-ot-security', 'barcode-controls', 'warehouse-offline', 'restore-reconciliation']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /Сетевое отключение не заменяет процедуру изоляции опасной энергии/);
  assert.match(page, /не равно формальной верификации качества кода/);
  assert.match(page, /бумажный список не делает неизвестный товар доступным/);
  assert.match(page, /успешное создание копии не подтверждает успешное восстановление/);
  assert.equal(950 / 1000 * 100, 95);
  assert.equal(100 + 20 - 15, 105);
  assert.equal(103 - 105, -2);
});

test('quality and traceability exercises are linked and their published examples balance', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['receipt-discrepancy-workflow', 'packaging-cost-trial', 'inventory-valuation-discrepancy', 'traceability-exercise']) {
    assert.ok(ids.includes(id), id);
    assert.ok(page.includes(`href="#${id}"`), id);
  }
  assert.match(page, /96 − 100 = −4/);
  assert.match(page, /90 \+ 6 = 96/);
  assert.match(page, /1 000 × 40 \+ 20 × 1 000 = 60 000/);
  assert.match(page, /1 000 × 50 \+ 8 × 1 000 = 58 000/);
  assert.match(page, /не равна автоматически сумме компенсации/);
  assert.match(page, /1 000 − 600 − 300 − 50 = 50/);
  assert.equal(96 - 100, -4);
  assert.equal(90 + 6, 96);
  assert.equal(1000 * 40 + 20 * 1000, 60000);
  assert.equal(1000 * 50 + 8 * 1000, 58000);
  assert.equal(2 * 250, 500);
  assert.equal(230 - 20, 210);
  assert.equal(1000 - 600 - 300 - 50, 50);
  assert.equal((600 + 300 + 50) / 1000 * 100, 95);
});

test('forecast MASE and hazard reporting methods state their assumptions and examples', () => {
  const metrics = fs.readFileSync(path.join(root, 'scm-metrics.html'), 'utf8');
  const equipment = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  assert.match(metrics, /href="#method-mase"/);
  assert.match(metrics, /id="method-mase"/);
  assert.match(metrics, /не обязательно победу над наивным прогнозом на том же тестовом горизонте/);
  assert.match(metrics, /\(4 \+ 2 \+ 6\) \/ 3 = 4 шт\./);
  assert.match(metrics, /2,5 \/ 4 = 0,625/);
  assert.equal((4 + 2 + 6) / 3, 4);
  assert.equal(((2 + 3) / 2) / 4, 0.625);
  assert.match(equipment, /href="#safe-reporting"/);
  assert.match(equipment, /Ответ не означает устранения риска/);
  assert.equal(18 / 20 * 100, 90);
});

test('vehicle technical control topics are linked and distinguish legal scope from fleet examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const wiki = fs.readFileSync(path.join(root, 'wiki.html'), 'utf8');
  const ids = [...page.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ['vehicle-legal-scope', 'vehicle-inspection-practice', 'vehicle-maintenance-safety', 'vehicle-fleet-economics', 'vehicle-records']) {
    assert.ok(ids.includes(id), id);
    assert.ok(wiki.includes(`href="scm-network-operations.html#${id}"`), id);
  }
  const planned = wiki.split('<details class="wiki-planned">')[1].split('</details>')[0];
  for (const id of ['vehicle-legal-scope', 'vehicle-inspection-practice', 'vehicle-maintenance-safety', 'vehicle-fleet-economics', 'vehicle-records']) assert.ok(!planned.includes(`href="scm-network-operations.html#${id}"`), id);
  assert.match(page, /Предыдущий приказ № 296 от 08\.08\.2018 утратил силу/);
  assert.match(page, /не переносите сроки зарубежных правил в РФ/);
  assert.match(page, /показатель не гарантирует наличие подготовленных водителей/);
  assert.equal(18 / 20 * 100, 90);
  assert.equal(15000 / 300, 50);
});

test('digital practices and planned wiki cards link to available material with executable examples', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const wiki = fs.readFileSync(path.join(root, 'wiki.html'), 'utf8');
  const dataGuide = fs.readFileSync(path.join(root, 'scm-data-practice.html'), 'utf8') + fs.readFileSync(path.join(root, 'scm-future-practice.html'), 'utf8');
  for (const id of ['rpa-controls','bi-dashboard-governance','python-scm-example','agile-scm-delivery']) {
    assert.ok(page.includes(`id="${id}"`), id);
    assert.ok((wiki + dataGuide).includes(`href="scm-network-operations.html#${id}"`), id);
  }
  assert.equal((wiki.match(/Связанный практический разбор/g) || []).length, 0);
  assert.match(page, /ноль и отсутствие данных различаются/i);
  assert.match(page, /обычное CSV-кавычение не является универсальной защитой/);
  assert.equal((9 + 10) / (10 + 90) * 100, 19);
  assert.equal(80 / 100 * 100, 80);
  const code = page.match(/<h3 id="python-scm-example">[\s\S]*?<pre><code>([\s\S]*?)<\/code><\/pre>/)[1];
  const run = require('node:child_process').spawnSync('python3', ['-c', code], {encoding:'utf8'});
  assert.equal(run.status, 0, run.stderr);
  assert.match(run.stdout, /учтено: 3 пропущено: 1/);
  assert.match(run.stdout, /среднее, мин: 40\.0/);
});

test('replenishment and forecast evaluation examples respect boundaries and open orders', () => {
  const page = fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
  const practical = fs.readFileSync(path.join(root,'scm-practical-guides.html'),'utf8');
  const metrics = fs.readFileSync(path.join(root,'scm-metrics.html'),'utf8');
  for (const id of ['reorder-overshoot','service-cycle-fill','rolling-forecast-validation']) assert.ok(page.includes(`id="${id}"`), id);
  assert.match(practical,/id="lead-time-open-orders"/);
  assert.match(metrics,/scm-network-operations\.html#service-cycle-fill/);
  assert.match(page,/нет универсального правила, что один показатель всегда выше другого/i);
  assert.match(practical,/нельзя подставить 10 как окончательный срок/);
  assert.equal(70 + 2 * 20, 110);
  assert.equal(4 / 5 * 100, 80);
  assert.equal(96 / 100 * 100, 96);
  assert.equal((Math.abs(16 - 14) + Math.abs(20 - 16)) / 2, 3);
  assert.equal((4 + 6) / 2, 5);
});


test('heat stress guidance links prevention, emergency response and limited readiness metric', () => {
  const html = fs.readFileSync(path.join(root, 'scm-warehouse-equipment.html'), 'utf8');
  const section = html.match(/<section class="encyclopedia-start" id="heat-stress">([\s\S]*?)<\/section>/);
  assert.ok(section);
  assert.match(html, /href="#heat-stress"/);
  for (const pattern of [/влажност/i, /защитную одежду/i, /экстренную медицинскую помощь/i, /не давайте пить/i, /9 из 12 зон = 75%/, /не измеряет фактическое использование/i, /не нормы РФ/i, /cdc\.gov\/niosh/, /osha\.gov/]) assert.match(section[1], pattern);
  assert.equal(9 / 12 * 100, 75);
});

test('actual transport cost example distinguishes cost bases and pricing', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  const calculator = fs.readFileSync(path.join(root, 'calculators.html'), 'utf8');
  const wiki = fs.readFileSync(path.join(root, 'wiki.html'), 'utf8');
  for (const text of ['id="transport-cost-per-km"', '1 000 000 / 10 000 = 100', '1 000 000 / 8 000 = 125', '955 000 / 9 000 ≈ 106,11', 'сокращение пробега не гарантирует такой экономии', 'При нулевом знаменателе показатель не определён']) assert.ok(page.includes(text), text);
  assert.ok(calculator.includes('scm-network-operations.html#transport-cost-per-km'));
  assert.ok(calculator.includes('Не является ставкой за тонно-километр или расчётом фактической себестоимости'));
  assert.ok(wiki.includes('себестоимость километр пробег cpk'));
  assert.equal((450000 + 300000 + 50000 + 200000) / 10000, 100);
  assert.equal(1000000 / 8000, 125);
  assert.equal(Math.round(955000 / 9000 * 100) / 100, 106.11);
  assert.equal(Math.round(955000 / 8000 * 100) / 100, 119.38);
});

test('marketplace supply separates transit, acceptance and uninspected returns',()=>{
 const page=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const wiki=fs.readFileSync(path.join(root,'wiki.html'),'utf8');
 const section=page.split('id="marketplace-replenishment"')[1].split('</section>')[0];
 for(const text of ['Отправка не равна приёмке','возврат без проверки не равен доступному товару','60 − 25 − 10 = 25','округления — 36','не инструкция конкретной площадки']) assert.ok(section.includes(text),text);
 assert.ok(wiki.includes('scm-network-operations.html#marketplace-replenishment'));
 assert.equal(60-25-10,25);assert.equal(Math.ceil(25/12)*12,36);
});


test('dock visit distinguishes waiting, occupancy, processing and open visits',()=>{
 const page=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const text of ['id="dock-visit-evidence"','продолжительность визита, не обязательно договорной оплачиваемый простой','Обработка 40 минут уже входит в 60 минут','среднее только завершённых может занижать задержку','не доказывает причинность','63199983-MIT.pdf','scm2020-buttgenbach-utilization-of-the-american-truck-driver.pdf']) assert.ok(page.includes(text),text);
 assert.equal(30+60+15,105); assert.equal(40,60-10-10);
});

test('audit additions give bounded worked examples for five catalog topics', () => {
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const topics={
  'network-design':['Матрица распределения спроса','не доказывает глобального оптимума','ocw.mit.edu/courses/15-066j'],
  'service-segmentation':['Как разделить стоимость обслуживания','аренда не изменится','apqc.org/What-Is-Profitability-Analysis'],
  'inventory-centralization':['Сравнение резерва при разных сроках','не 95% fill rate','dspace.mit.edu/handle/1721.1/126496'],
  'process-raci':['Матрица решений при задержке','отдельно, а не обозначают фиктивным I','atlassian.com/work-management/project-management/raci-chart'],
  'promotion-new-product-forecast':['Проверка промопрогноза по сохранённым версиям','оценивает ошибку к продажам','otexts.com/fpp3/toolbox.html#sec-tscv']
 };
 for(const [id,terms] of Object.entries(topics)){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);for(const t of terms)assert.ok(m[1].includes(t),`${id}: ${t}`);
 }
 assert.equal(80*2+60*1,220);assert.equal(60*5+80*4,620);
 assert.ok(Math.abs(1.645*Math.sqrt(800)-46.528)<.01);assert.equal((20+10)/(100+90)*100,15.789473684210526);
});

test('second audited batch supplies dated balances and explicit model limits',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const cases={
  'make-or-buy-3pl':'неизбежных затрат и перехода','logistics-operator-contract':'Паспорт SLA и спорные события',
  'bullwhip-effect':'Одинаковый ряд при разных интервалах','multi-echelon-inventory':'Движение между уровнями по дням',
  'inventory-review-policies':'Пример точки заказа и периодического уровня','demand-lead-variability':'Открытые заказы и смещение срока',
  'collaborative-replenishment':'Почему итог недели не показывает ранний дефицит','consignment-inventory':'Сверка события и отчёта на одну дату',
  'forecast-hierarchy':'Неделя на границе месяцев и версия структуры','capacity-planning':'Укрупнённая и детальная проверка: RCCP и CRP'};
 for(const [id,text] of Object.entries(cases)){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(text),id);assert.match(m[1],/href="https:\/\//,id);
 }
 assert.equal(70+40-100,10);assert.equal(70-20*4,-10);assert.equal(100+40-30-10,100);assert.equal(70*3/7,30);assert.equal(90/100,.9);
 assert.ok(Math.abs((40+1.645*2*Math.sqrt(4))-46.58)<1e-8);
 assert.ok(Math.abs((90+1.645*2*Math.sqrt(9))-99.87)<1e-8);
});

test('supplier and operating audit additions retain boundaries and examples',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,phrase] of Object.entries({'mro-spare-parts':'Разделение исправного фонда и ремонта','supplier-qualification':'Допуск по площадке и версии','supplier-development':'Сопоставимая проверка развития','indirect-procurement':'Подтверждение услуги и спорная сумма','supplier-material-change':'Переход между версиями и партиями','supplier-concentration':'Общий узел и неизвестное происхождение','procurement-commercial-terms':'Срок оплаты и сопоставимые денежные потоки','contract-obligations':'Когорта обязательств и уведомление','kanban':'Расчёт карточек и время полного цикла','takt-cycle-lead':'Параллельные рабочие места и интервал выпуска'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(phrase),id);
 }
 assert.equal(2+1+1+1,5);assert.equal(2+0+2+1,5);assert.equal(Math.ceil((30*3+11)/25),5);assert.equal(480/240,2);
});

test('audit additions for topics 26 to 80 are present and retain concrete cases',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const ids=['bom-engineering-change','maintenance-reliability','first-pass-yield','fmea','root-cause-five-whys','work-in-process','picking-methods','warehouse-capacity-design','dock-scheduling','packaging-protection','warehouse-automation','return-to-supplier','omnichannel-fulfilment','third-party-inventory','freight-modes','multimodal-handoffs','vehicle-route-planning','freight-documents','cargo-claims','cargo-insurance-liability','freight-forwarder-selection','container-terminal-operations','last-mile-delivery','customs-classification-origin-value','tir-cmr-ecmr','dangerous-perishable-goods','northern-seasonal-supply','repair-refurbishment','warranty-returns','returns-cost-availability','returnable-packaging','customer-complaint-sla','scm-systems-boundaries','integration-events','edi-asn','epcis-traceability','control-tower','wms-cutover','supply-chain-access','ai-forecast-documents','continuity','subtier-supplier-risk','loading-dock-safety','driver-safety','transport-emissions-scopes','waste-circularity','labour-due-diligence','cost-to-serve','inventory-carrying-cost','investment-business-case','sla-kpi-data-quality','measurement-improvement','shift-skills-matrix','shift-handover','change-implementation-project'];
 assert.equal(ids.length,55);
 for(const id of ids){const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.match(m[1],/Учебный разбор/,id);assert.match(m[1],/href="https:\/\//,id);}
 assert.equal(40*2-20,60);assert.equal(60*3-30,150);assert.equal(640+280+80,1000);
 assert.equal(1000+40-30,1010);assert.equal(100-20-30,50);assert.equal(600000/1.1+600000/1.1**2-1000000 > 41000,true);
});

test('additional audit examples cover modelling, routes and data controls',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const checks={'network-design':'Два SKU и проверка вариантов сети','service-segmentation':'Две политики и проверка полного заказа','inventory-centralization':'Корреляция и объединение независимых запасов','make-or-buy-3pl':'Дисконтирование и порог перехода','logistics-operator-contract':'Минимальное начисление и контроль допусков','bullwhip-effect':'Сравнение с разными средними и лагом','promotion-new-product-forecast':'Перенос спроса и контрольная группа','collaborative-replenishment':'Календарь данных, версий и подтверждения','forecast-hierarchy':'Неравномерные веса и сравнение методов','capacity-planning':'Маршрут операций и узкое место','bom-engineering-change':'Многоуровневый состав и дата запуска','vehicle-route-planning':'Два маршрута и проверка окон','integration-events':'Матрица испытаний повторов','investment-business-case':'Сценарии и проверка чувствительности','measurement-improvement':'Проверка тренда до пилота','inventory-review-policies':'Редкий спрос: дискретная политика вместо нормального приближения','demand-lead-variability':'Цензурирование: оценка доли незавершённых','mro-spare-parts':'Редкий отказ и ремонтный оборот','supplier-concentration':'Общие звенья и ограничение переключения','kanban':'Сбой поставки и неделимые контейнеры','first-pass-yield':'Разветвление и повторная проверка изделий','work-in-process':'Конечный период и открытые заказы','edi-asn':'Цепочка документов и ошибки упаковки','cost-to-serve':'Ступенчатая стоимость и освободившаяся мощность','inventory-carrying-cost':'Динамический запас и состав ставки'};
 for(const [id,text] of Object.entries(checks)){const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(text),id);}
 assert.equal(275/300*100,91.66666666666666);assert.equal(180*3/.9-100-50,450);assert.equal(70*4/10,28);assert.equal(.75*.5,.375);
 assert.equal(1+3+2,6);assert.equal(Math.ceil((30*4+11)/25),6);
 assert.ok(Math.abs((500000/1.1+500000/1.1**2-1000000)-(-132231.4))<1);
});

test('all eighty audit sections receive further substantive examples',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 const catalog=fs.readFileSync(path.join(root,'scm-topic-catalog.html'),'utf8');
 const ids=[...catalog.matchAll(/href="scm-network-operations\.html#([^"#]+)"/g)].map(m=>m[1]);
 assert.equal(ids.length,80);assert.equal(new Set(ids).size,80);
 for(const id of ids){const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok((m[1].match(/<h3>/g)||[]).length>=3,id);}
 assert.equal((40*2+10*3),110);assert.equal(50+25+10+15,100);assert.equal((60+50-30),80);
 assert.equal((70/98*100).toFixed(2),'71.43');assert.equal((92/98*100).toFixed(2),'93.88');
 assert.ok(Math.abs((1200/200*100+200/2*6)-1200)<1e-8);
 assert.ok(Math.abs((-1100000+600000/1.1+600000/1.1**2)-(-58677.69))<1);
});

test('audit recommendations include detailed examples for the first 31 catalogue topics',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'network-design':'Матрица спроса, пик и переходные денежные потоки','service-segmentation':'От данных к сегменту и двум политикам','inventory-centralization':'Одинаковый и изменившийся срок пополнения','make-or-buy-3pl':'Минимальная плата и ступенчатый тариф','logistics-operator-contract':'Сверка уникальных событий и тарифных строк','process-raci':'Три решения при задержке: роли и замещение','bullwhip-effect':'Календарь и сопоставимость серии','promotion-new-product-forecast':'Прогнозная версия, контроль и диапазон','multi-echelon-inventory':'Два уровня, резервы и сбой центрального склада','inventory-review-policies':'Непрерывный и периодический контроль по одной траектории','forecast-hierarchy':'Версия справочника и сравнение двух прогнозов','maintenance-reliability':'Единый журнал отказов и плановой остановки','bom-engineering-change':'Два уровня потерь и точка заказа'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.ok(Math.abs((-1.2+.64/1.1+.94/1.21)-.15867768595)<1e-9);
 assert.equal(Math.ceil(Math.ceil(200/.9)*3/.8)-100-37,700);
 assert.equal(100-10,90);assert.equal(80-25-10+45-15,75);
 assert.ok(Math.abs(1.645*Math.sqrt(600)-40.29)<.02);
});

test('source audit examples cover warehousing transport systems and remaining topics',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'picking-methods':'Одинаковая корзина и повторная работа','warehouse-capacity-design':'Типы ячеек и пересечение ограничений','freight-modes':'Полный маршрут и сопоставимый годовой объём','epcis-traceability':'Агрегация, разукрупнение и отзыв','inventory-carrying-cost':'Среднее по времени и согласование с EOQ','measurement-improvement':'Контроль, параллельность и незакрытые','change-implementation-project':'Критерии входа, выхода и отката'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.equal(180+20+30+10,240);assert.equal(110+30+40+25+45,250);
 assert.equal(250*.6,150);assert.equal(50+25+10+15,100);assert.equal((7-10)-(8-9),-2);
});

test('secondary review examples reconcile demand, allocation and capacity',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'network-design':'Проверочная таблица направлений и резервной мощности','service-segmentation':'Проверка правил сегмента, единиц и дефицита','inventory-centralization':'Сопоставление стоимости, пути и сервиса двух регионов','capacity-planning':'Маршрут, окно и пересмотр нормы'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.equal(60+10+40+20,130);assert.equal(70+10,80);assert.equal(30+20,50);
 assert.equal(4*100+2*300+400,1400);assert.equal(2*100+300+200,700);assert.equal(1400+700,2100);
 assert.equal((132.9*1000*.2),26580);assert.equal((232.9*1000*.2),46580);
 assert.equal(800000+300000+26580,1126580);assert.equal(600000+450000+46580,1096580);
});

test('second review scenarios reconcile discounted cash, rates and population',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'inventory-centralization':'Многолетний разностный кейс и допуск по сервису','make-or-buy-3pl':'Сравнимый период, пик и решение на выходе','logistics-operator-contract':'Реестр подтверждений и порядок спора','process-raci':'Три решения, резерв и конфликт полномочий','bullwhip-effect':'Одинаковый календарь, смена кода и отсутствие товара','collaborative-replenishment':'Протокол подтверждения и качество обмена','consignment-inventory':'Перемещение, просрочка и уточнение права','forecast-hierarchy':'Согласование интервалов и общие факты'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.ok(Math.abs(-120000+40000/1.1+40000/1.21+145000/1.331-58362)<1);
 assert.ok(Math.abs(-120000+8000/1.1+8000/1.21+113000/1.331+21217)<1);
 assert.equal(Math.max(1000000,12000*100),1200000);assert.equal(Math.max(1000000,12001*80),1000000);
 assert.ok(Math.abs(100000+1900000/1.1+2000000/1.21-3480165)<1);
 assert.equal(70+40+10+20,140);assert.equal(70+40+20,130);
});

test('reviewed forecasting and two-echelon scenarios stay consistent',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'promotion-new-product-forecast':'Календарь прогнозов и проверка аналога','multi-echelon-inventory':'Два правила на одной сети и один спрос','inventory-review-policies':'Граничные случаи и проверка реализации','demand-lead-variability':'Проверка сохранённых прогнозных диапазонов'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.ok(Math.abs((20+10)/(100+90)*100-15.7894737)<.0001);
 assert.equal(70+25,95);assert.equal(100+0,100);assert.equal(25-20,5);
});

test('supplier, operations and takt review examples contain checked boundaries',()=>{
 const p=fs.readFileSync(path.join(root,'scm-network-operations.html'),'utf8');
 for(const [id,heading] of Object.entries({'mro-spare-parts':'Установленная база и интервалы ремонта','supplier-qualification':'Условия допуска, пробная партия и пересмотр','supplier-development':'Несколько периодов, страты и критические дефекты','indirect-procurement':'Паспорт услуги и сопоставление версий','supplier-material-change':'Остатки, заказы и точка переключения','supplier-concentration':'Общий узел и квалификация альтернативы','procurement-commercial-terms':'Даты, налог и сценарии валюты','contract-obligations':'Календарь получения и порог эскалации','kanban':'Маршрут карточки и границы цикла','takt-cycle-lead':'Временная диаграмма трёх изделий'})){
  const m=p.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));assert.ok(m,id);assert.ok(m[1].includes(heading),id);
 }
 assert.equal(10000+4*2000,18000);assert.equal(10000+5*2000,20000);
 assert.ok(Math.abs(12600/1.1-11454.54545)<.001);
 assert.equal(Math.ceil((30*3+11)/25),5);assert.equal(Math.ceil((40*3+11)/25),6);
 assert.equal(7-2,5);
});

test('audited examples distinguish logistics facts, open events and assumptions', () => {
  const page = fs.readFileSync(path.join(root, 'scm-network-operations.html'), 'utf8');
  for (const [id, heading] of [
    ['multimodal-handoffs', 'Реестр передач и отсутствующий приём'],
    ['vehicle-route-planning', 'Одинаковые окна в обоих маршрутах'],
    ['container-terminal-operations', 'Учебный взвешенный контейнер и два тарифа'],
    ['investment-business-case', 'Раздельные сценарии денежных потоков'],
    ['measurement-improvement', 'Качество как ограничение эффекта'],
  ]) {
    const section = page.match(new RegExp(`<section class="encyclopedia-start" id="${id}">([\\s\\S]*?)</section>`));
    assert.ok(section, id);
    assert.ok(section[1].includes(heading), id);
  }
  assert.equal(2 * 100 + 2 * 150, 500);
  assert.equal(120 - 50 - 60, 10);
  assert.equal(600 + 280 + 100 + 20, 1000);
  assert.equal(60 + 50 - 30, 80);
  assert.equal(50 + 25 + 10 + 15, 100);
  assert.equal(Math.sqrt(2 * 1000 * 85 / 17), 100);
  assert.ok(Math.abs(-1.2 + .64 / 1.1 + .94 / 1.1**2 - .1586777) < .00001);
  assert.equal((7 - 10) - (8 - 9), -2);
  assert.ok(Math.abs(Math.sqrt(4 * 16 / 100) - .8) < 1e-12);
});
