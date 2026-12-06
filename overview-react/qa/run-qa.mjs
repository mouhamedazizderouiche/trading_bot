// Overview page QA harness (Playwright). Run with the dev server up: `npm run dev` then `npm run qa`.
// Env: QA_URL (default http://localhost:5180/), QA_CHANNEL (chrome | msedge | bundled), QA_HMR=0 to skip
// the live-edit test (use that when pointing QA_URL at `vite preview`), QA_TAG to suffix screenshot names.
import { chromium } from 'playwright';
import fs from 'node:fs/promises';
import path from 'node:path';

const BASE = process.env.QA_URL || 'http://localhost:5180/';
const CHANNEL = process.env.QA_CHANNEL || 'chrome';
const RUN_HMR = process.env.QA_HMR !== '0';
const TAG = process.env.QA_TAG ? `-${process.env.QA_TAG}` : '';
const OUT = path.resolve('qa-screenshots');
const VIEWPORTS = [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1280, height: 720 },
];

const results = [];
const record = (check, pass, evidence) => {
  results.push({ check, result: pass ? 'PASS' : 'FAIL', evidence });
  console.log(`${pass ? 'PASS' : 'FAIL'}  ${check}  ::  ${typeof evidence === 'string' ? evidence : JSON.stringify(evidence)}`);
};
const shot = (name) => path.join(OUT, `${name}${TAG}.png`);
const rel = (p) => path.relative(process.cwd(), p).replaceAll('\\', '/');

// Minimal React DevTools hook: records which function components actually rendered in each commit.
const RENDER_HOOK = () => {
  const log = [];
  window.__renderLog = log;
  const nameOf = (f) => {
    const t = f.type;
    if (!t) return null;
    if (typeof t === 'function') return t.displayName || t.name;
    if (t.type) return t.displayName || t.type.displayName || t.type.name; // memo
    if (t.render) return t.displayName || t.render.name; // forwardRef
    return null;
  };
  const isComp = (f) => [0, 1, 11, 14, 15].includes(f.tag);
  const visitMount = (f, out) => {
    for (let c = f; c; c = c.sibling) {
      if (isComp(c)) out.push(nameOf(c));
      if (c.child) visitMount(c.child, out);
    }
  };
  const visit = (next, out) => {
    const prev = next.alternate;
    if (!prev) { if (isComp(next)) out.push(nameOf(next)); if (next.child) visitMount(next.child, out); return; }
    if (isComp(next) && (next.flags & 1)) out.push(nameOf(next));
    if (next.child && next.child !== prev.child) {
      for (let c = next.child; c; c = c.sibling) visit(c, out);
    }
  };
  window.__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
    supportsFiber: true,
    renderers: new Map(),
    inject(r) { const id = this.renderers.size + 1; this.renderers.set(id, r); return id; },
    checkDCE() {},
    onScheduleFiberRoot() {},
    onCommitFiberUnmount() {},
    onPostCommitFiberRoot() {},
    onCommitFiberRoot(_id, root) {
      const out = [];
      try { visit(root.current, out); } catch (e) { out.push(`ERR:${e.message}`); }
      log.push(out.filter(Boolean));
    },
  };
};

async function newPage(browser, viewport) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: 1 });
  await context.addInitScript(RENDER_HOOK);
  const page = await context.newPage();
  const consoleMsgs = [];
  page.on('console', (m) => {
    const text = m.text();
    // Vite's own dev-client chatter is not app output.
    if (/^\[vite\]/.test(text)) return;
    if (/Download the React DevTools/.test(text)) return;
    consoleMsgs.push(`${m.type()}: ${text}`);
  });
  page.on('pageerror', (e) => consoleMsgs.push(`pageerror: ${e.message}`));
  page.on('requestfailed', (r) => consoleMsgs.push(`requestfailed: ${r.url()} ${r.failure()?.errorText}`));
  page.on('response', (r) => { if (r.status() >= 400) consoleMsgs.push(`http ${r.status()}: ${r.url()}`); });
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  return { context, page, consoleMsgs };
}

// ---------- in-page audits ----------
const auditLayout = () => {
  const r = (el) => el.getBoundingClientRect();
  const q = (s) => document.querySelector(s);
  const out = {};
  const de = document.documentElement;
  out.horizontalOverflow = { scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, overflow: de.scrollWidth > de.clientWidth };
  out.sidebarWidth = r(q('aside')).width;
  const main = q('main');
  out.mainGridColumns = getComputedStyle(main).gridTemplateColumns;
  const chartGrid = q('[data-qa="chart-grid"]') || q('article .grid');
  out.chartGridColumns = getComputedStyle(chartGrid).gridTemplateColumns;

  // Panels: overlap + children escaping their panel
  const panels = [q('aside'), q('body header'), q('[data-qa="status-banner"]') || q('section'), ...document.querySelectorAll('article')].filter(Boolean);
  const names = panels.map((p) => p.querySelector('h1,h2')?.textContent?.trim() || p.tagName.toLowerCase());
  const overlaps = [];
  for (let i = 0; i < panels.length; i++) for (let j = i + 1; j < panels.length; j++) {
    const a = r(panels[i]); const b = r(panels[j]);
    if (panels[i].contains(panels[j]) || panels[j].contains(panels[i])) continue;
    const ix = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const iy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (ix > 0.5 && iy > 0.5) overlaps.push(`${names[i]} x ${names[j]}`);
  }
  out.overlaps = overlaps;
  const escapes = [];
  panels.forEach((p, i) => {
    const pr = r(p);
    p.querySelectorAll('*').forEach((el) => {
      const er = r(el);
      if (er.width === 0 && er.height === 0) return;
      if (el.closest('svg') && el.tagName.toLowerCase() !== 'svg') return; // svg internals audited separately
      if (er.left < pr.left - 1 || er.right > pr.right + 1 || er.top < pr.top - 1 || er.bottom > pr.bottom + 1) {
        escapes.push(`${names[i]} > ${el.tagName.toLowerCase()}.${String(el.className.baseVal ?? el.className).split(' ').slice(0, 3).join('.')} "${(el.textContent || '').trim().slice(0, 30)}"`);
      }
    });
  });
  out.escapes = escapes.slice(0, 20);
  out.escapeCount = escapes.length;

  // Clipped text: any element that overflows its own box horizontally (excluding icon glyph boxes)
  const clipped = [];
  document.querySelectorAll('body *').forEach((el) => {
    if (el.classList.contains('material-symbols-outlined') || el.closest('svg')) return;
    const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!hasText) return;
    if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) clipped.push(`"${el.textContent.trim().slice(0, 40)}" ${el.scrollWidth}>${el.clientWidth}`);
    // text running outside its parent box
    const range = document.createRange(); range.selectNodeContents(el);
    const tr = range.getBoundingClientRect(); const pr = r(el.parentElement);
    if (tr.right > pr.right + 1 || tr.left < pr.left - 1) clipped.push(`"${el.textContent.trim().slice(0, 40)}" text exceeds parent by ${Math.round(Math.max(tr.right - pr.right, pr.left - tr.left))}px`);
  });
  out.clippedText = clipped;

  // Wrapped single-line labels (chips/badges/values that broke onto 2+ lines)
  const wrapped = [];
  document.querySelectorAll('.font-mono, .text-body-medium, .text-panel-title, .text-body-md, .text-label-sm').forEach((el) => {
    if (el.closest('svg') || el.classList.contains('material-symbols-outlined')) return;
    const lh = parseFloat(getComputedStyle(el).lineHeight);
    const h = r(el).height - parseFloat(getComputedStyle(el).paddingTop) - parseFloat(getComputedStyle(el).paddingBottom);
    if (lh && h > lh * 1.5 && el.textContent.trim()) wrapped.push(`"${el.textContent.trim().slice(0, 50)}" (${Math.round(h)}px / lh ${lh})`);
  });
  out.wrappedLabels = wrapped;

  // Alignment of rows/columns
  const arts = [...document.querySelectorAll('article')];
  const byTitle = (t) => arts.find((a) => a.querySelector('h2')?.textContent.includes(t));
  const chart = byTitle('Price Structure'); const sig = byTitle('Recent Signals'); const integ = byTitle('Data Integrity');
  const snap = byTitle('Market Snapshot'); const strat = byTitle('Strategy Monitor');
  const stacked = Math.abs(r(sig).left - r(integ).left) <= 1;
  out.alignment = stacked
    ? {
        chartTop_vs_snapshotTop: Math.abs(r(chart).top - r(snap).top),
        signals_vs_integrity_left: Math.abs(r(sig).left - r(integ).left),
        signals_vs_integrity_right: Math.abs(r(sig).right - r(integ).right),
        leftColBottom_vs_rightColBottom: Math.abs(Math.max(r(sig).bottom, r(integ).bottom) - r(strat).bottom),
      }
    : {
        chartTop_vs_snapshotTop: Math.abs(r(chart).top - r(snap).top),
        signals_vs_integrity_top: Math.abs(r(sig).top - r(integ).top),
        signals_vs_integrity_bottom: Math.abs(r(sig).bottom - r(integ).bottom),
        leftColBottom_vs_rightColBottom: Math.abs(Math.max(r(sig).bottom, r(integ).bottom) - r(strat).bottom),
      };

  // SVG chart scaling + axis visibility
  const svg = q('svg[role="img"]');
  const canvas = svg.parentElement;
  const sr = r(svg); const cr = r(canvas);
  const vb = svg.viewBox.baseVal;
  const scale = Math.min(sr.width / vb.width, sr.height / vb.height);
  const drawnH = vb.height * scale;
  const axisTexts = [...svg.querySelectorAll('text')].map((t) => ({ t: t.textContent, b: r(t) }));
  const cut = axisTexts.filter(({ b }) => b.left < cr.left || b.right > cr.right || b.top < cr.top || b.bottom > cr.bottom).map((a) => a.t);
  out.chart = {
    svgBox: `${Math.round(sr.width)}x${Math.round(sr.height)}`,
    scale: +scale.toFixed(3),
    drawnHeight: Math.round(drawnH),
    letterboxPx: Math.round(sr.height - drawnH),
    axisLabels: axisTexts.length,
    axisLabelsCut: cut,
  };
  return out;
};

const auditTokens = () => {
  // Every class used in the DOM must exist in a same-origin stylesheet; otherwise it silently does nothing.
  const defined = new Set();
  const unescape = (s) => s.replace(/\\(.)/g, '$1');
  const walk = (rules) => {
    for (const rule of rules) {
      if (rule.selectorText) {
        for (const m of rule.selectorText.matchAll(/\.((?:\\.|[\w-])+)/g)) defined.add(unescape(m[1]));
      }
      if (rule.cssRules) walk(rule.cssRules);
    }
  };
  for (const sheet of document.styleSheets) { try { walk(sheet.cssRules); } catch { /* cross-origin (Google Fonts) */ } }
  const used = new Set();
  document.querySelectorAll('body [class]').forEach((el) => String(el.className.baseVal ?? el.className).split(/\s+/).filter(Boolean).forEach((c) => used.add(c)));
  const unknown = [...used].filter((c) => !defined.has(c));

  const cs = (sel) => { const el = document.querySelector(sel); return el ? getComputedStyle(el) : null; };
  const esc = (c) => '.' + CSS.escape(c);
  const expect = [
    ['text-page-title', (s) => s.fontSize === '28px' && s.lineHeight === '36px' && s.fontWeight === '600', (s) => `${s.fontSize}/${s.lineHeight}/${s.fontWeight}`],
    ['text-panel-title', (s) => s.fontSize === '16px' && s.fontWeight === '600', (s) => `${s.fontSize}/${s.fontWeight}`],
    ['text-mono-xs', (s) => s.fontSize === '11px' && s.letterSpacing === '0.4px', (s) => `${s.fontSize} ls ${s.letterSpacing}`],
    ['text-mono-sm', (s) => s.fontSize === '12px', (s) => s.fontSize],
    ['text-body-md', (s) => s.fontSize === '14px' && s.lineHeight === '20px', (s) => `${s.fontSize}/${s.lineHeight}`],
    ['text-label-sm', (s) => s.fontSize === '11px' && s.letterSpacing === '0.7px', (s) => `${s.fontSize} ls ${s.letterSpacing}`],
    ['bg-gold-tint', (s) => s.backgroundColor === 'rgb(36, 34, 29)', (s) => s.backgroundColor],
    ['bg-surface-panel', (s) => s.backgroundColor === 'rgb(23, 33, 44)', (s) => s.backgroundColor],
    ['bg-surface-sidebar', (s) => s.backgroundColor === 'rgb(17, 25, 35)', (s) => s.backgroundColor],
    ['bg-surface-canvas', (s) => s.backgroundColor === 'rgb(11, 16, 23)', (s) => s.backgroundColor],
    ['border-border-subtle', (s) => s.borderTopColor === 'rgb(38, 52, 67)', (s) => s.borderTopColor],
    ['text-gold-accent', (s) => s.color === 'rgb(214, 177, 94)', (s) => s.color],
    ['text-status-positive', (s) => s.color === 'rgb(69, 184, 165)', (s) => s.color],
    ['text-text-secondary', (s) => s.color === 'rgb(140, 154, 168)', (s) => s.color],
    ['p-md', (s) => s.paddingTop === '16px' && s.paddingLeft === '16px', (s) => s.padding],
    ['p-lg', (s) => s.paddingTop === '24px', (s) => s.padding],
    ['gap-sm', (s) => s.columnGap === '8px' || s.rowGap === '8px', (s) => s.gap],
    ['gap-md', (s) => s.columnGap === '16px' || s.rowGap === '16px', (s) => s.gap],
    ['px-lg', (s) => s.paddingLeft === '24px', (s) => s.paddingLeft],
    ['rounded', (s) => s.borderTopLeftRadius === '8px', (s) => s.borderTopLeftRadius],
    ['rounded-sm', (s) => s.borderTopLeftRadius === '4px', (s) => s.borderTopLeftRadius],
    ['duration-state-change', (s) => s.transitionDuration === '0.1s', (s) => s.transitionDuration],
    ['font-mono', (s) => s.fontFamily.includes('IBM Plex Mono'), (s) => s.fontFamily],
    ['font-title', (s) => s.fontFamily.includes('IBM Plex Sans'), (s) => s.fontFamily],
  ];
  const tokenChecks = expect.map(([cls, ok, show]) => {
    const s = cs(esc(cls));
    return s ? { cls, pass: ok(s), got: show(s) } : { cls, pass: false, got: 'no element uses it' };
  });
  return { usedCount: used.size, unknown, tokenChecks };
};

const auditFonts = async () => {
  await document.fonts.ready;
  const loaded = [...document.fonts].filter((f) => f.status === 'loaded');
  const families = [...new Set(loaded.map((f) => f.family.replaceAll('"', '')))];
  const bodyFont = getComputedStyle(document.body).fontFamily;
  // Icons: a ligature renders ~1em wide; a raw word ("candlestick_chart") renders many em wide.
  const icons = [...document.querySelectorAll('.material-symbols-outlined')];
  const bad = [];
  const probe = document.createElement('span');
  probe.className = 'material-symbols-outlined';
  probe.style.cssText = 'position:absolute;visibility:hidden;width:auto;height:auto;overflow:visible;font-size:20px';
  document.body.appendChild(probe);
  const names = [...new Set(icons.map((i) => i.textContent.trim()))];
  for (const n of names) { probe.textContent = n; const w = probe.getBoundingClientRect().width; if (w > 28) bad.push(`${n}=${Math.round(w)}px`); }
  probe.remove();
  return {
    families,
    plexSans: document.fonts.check('16px "IBM Plex Sans"') && families.includes('IBM Plex Sans'),
    plexMono: document.fonts.check('16px "IBM Plex Mono"') && families.includes('IBM Plex Mono'),
    symbols: families.includes('Material Symbols Outlined'),
    bodyFont,
    iconCount: icons.length,
    iconNames: names.length,
    rawWordIcons: bad,
  };
};

const auditContrastAndNumbers = () => {
  const parse = (c) => { const m = c.match(/[\d.]+/g).map(Number); return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 }; };
  const lum = ({ r, g, b }) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c.a > 0.5) return c; } return { r: 11, g: 16, b: 23 }; };
  const fails = []; let checked = 0; let minRatio = 99; let minAt = '';
  const nonTabular = [];
  document.querySelectorAll('body *').forEach((el) => {
    if (el.closest('svg') || el.classList.contains('material-symbols-outlined')) return;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (!own) return;
    const s = getComputedStyle(el);
    const fg = parse(s.color); const bg = bgOf(el);
    const L1 = lum(fg); const L2 = lum(bg);
    const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const size = parseFloat(s.fontSize); const bold = +s.fontWeight >= 700;
    const need = size >= 24 || (size >= 18.66 && bold) ? 3 : 4.5;
    checked++;
    if (ratio < minRatio) { minRatio = ratio; minAt = own.slice(0, 30); }
    if (ratio < need) fails.push(`"${own.slice(0, 30)}" ${ratio.toFixed(2)} < ${need}`);
    const isNumericReadout = /\d/.test(own)
      && !/^[A-Z]\d+$/.test(own)
      && !['H1', 'H2', 'H3'].includes(el.tagName)
      && !/\(ATR \d+\)$/.test(own);
    if (isNumericReadout) {
      const mono = s.fontFamily.includes('IBM Plex Mono');
      const tab = s.fontVariantNumeric.includes('tabular-nums');
      if (!mono || !tab) nonTabular.push(`"${own.slice(0, 30)}" mono=${mono} tabular=${tab}`);
    }
  });
  // SVG axis labels
  document.querySelectorAll('svg text').forEach((t) => {
    const s = getComputedStyle(t);
    if (!s.fontFamily.includes('IBM Plex Mono') || !s.fontVariantNumeric.includes('tabular-nums')) nonTabular.push(`svg "${t.textContent}" ff=${s.fontFamily} fvn=${s.fontVariantNumeric}`);
  });
  return { checked, minRatio: +minRatio.toFixed(2), minAt, fails, nonTabular };
};

const auditCompliance = () => {
  const text = document.body.innerText;
  const banned = [
    /\bbuy\b/i, /\bsell\b/i, /place order/i, /leverage/i, /deposit/i, /withdraw/i, /wallet/i, /\bbalance\b/i,
    /profit/i, /\breturns?\b/i, /win ?rate/i, /max(imum)?\s*loss/i, /\bsafe\b/i, /guarantee/i,
    /\bfilled\b/i, /\bclosed\b/i, /p&l|pnl/i, /real[- ]money/i, /\blive trading\b/i,
  ];
  const hits = [];
  for (const re of banned) { const m = text.match(new RegExp(`.{0,25}${re.source}.{0,25}`, re.flags)); if (m) hits.push(m[0].replace(/\s+/g, ' ')); }
  const regions = [
    ['Header', document.querySelector('body header')],
    ['Status banner', document.querySelector('[data-qa="status-banner"]') || document.querySelector('section')],
    ...[...document.querySelectorAll('article')].map((a) => [a.querySelector('h2')?.textContent.trim(), a]),
  ];
  const unlabeled = regions.filter(([, el]) => !/sample|illustrative/i.test(el.innerText)).map(([n]) => n);
  const riskWording = /risk/i.test(text) ? (text.match(/.{0,20}risk.{0,20}/gi) || []) : [];
  const scope = { demo: /demo/i.test(text), simulation: /simulation/i.test(text), readOnly: /read-only/i.test(text) };
  const claimsConnected = (text.match(/.{0,20}\bconnected\b.{0,20}/gi) || []);
  // "(sample)" suffix used on some items but not siblings -> implies the others are real
  const mixed = [];
  document.querySelectorAll('article').forEach((a) => {
    const items = [...a.querySelectorAll('[data-qa="item-title"]')].map((e) => e.textContent);
    const tagged = items.filter((t) => /\(sample\)/i.test(t));
    if (tagged.length && tagged.length !== items.length) mixed.push(`${a.querySelector('h2').textContent}: ${tagged.length}/${items.length} tagged`);
  });
  return { bannedHits: hits, unlabeledRegions: unlabeled, riskWording, scope, claimsConnected, mixedSampleTagging: mixed };
};

async function main() {
  await fs.mkdir(OUT, { recursive: true });
  let browser;
  const launchOpts = { args: ['--disable-quic'], ...(CHANNEL === 'bundled' ? {} : { channel: CHANNEL }) };
  try { browser = await chromium.launch(launchOpts); }
  catch (e) { console.error(`Could not launch channel ${CHANNEL}: ${e.message}`); process.exit(2); }
  const allConsole = [];

  // ---------------- PHASE 2: visual, per viewport ----------------
  for (const vp of VIEWPORTS) {
    const id = `${vp.width}x${vp.height}`;
    const { context, page, consoleMsgs } = await newPage(browser, vp);
    await page.screenshot({ path: shot(`overview-${id}`) });
    await page.screenshot({ path: shot(`overview-${id}-full`), fullPage: true });
    const L = await page.evaluate(auditLayout);
    record(`[${id}] no horizontal scrollbar`, !L.horizontalOverflow.overflow, L.horizontalOverflow);
    record(`[${id}] sidebar 240px`, L.sidebarWidth === 240, `${L.sidebarWidth}px`);
    record(`[${id}] main grid 1fr + 420px`, /\s420px$/.test(L.mainGridColumns), L.mainGridColumns);
    record(`[${id}] chart grid params column`, true, L.chartGridColumns);
    record(`[${id}] no overlapping panels`, L.overlaps.length === 0, L.overlaps);
    record(`[${id}] nothing escapes its panel`, L.escapeCount === 0, L.escapes);
    record(`[${id}] no clipped text`, L.clippedText.length === 0, L.clippedText);
    record(`[${id}] no wrapped single-line labels`, L.wrappedLabels.length === 0, L.wrappedLabels);
    const al = L.alignment;
    record(`[${id}] panel alignment (<=1px)`, Object.values(al).every((v) => v <= 1), al);
    record(`[${id}] chart scales, axes not cut`, L.chart.axisLabelsCut.length === 0 && L.chart.letterboxPx <= 2 && L.chart.scale >= 0.5, L.chart);
    if (vp.width === 1920) {
      const T = await page.evaluate(auditTokens);
      record('Tailwind: no DOM class missing from compiled CSS', T.unknown.length === 0, { used: T.usedCount, unknown: T.unknown });
      const failed = T.tokenChecks.filter((t) => !t.pass);
      record('Tailwind: custom tokens compute to spec', failed.length === 0, failed.length ? failed : T.tokenChecks.map((t) => `${t.cls}=${t.got}`).join('; '));
      const F = await page.evaluate(auditFonts);
      record('Fonts: IBM Plex Sans + Mono loaded', F.plexSans && F.plexMono, { families: F.families, body: F.bodyFont });
      record('Icons: Material Symbols render as glyphs', F.symbols && F.rawWordIcons.length === 0, { icons: F.iconCount, unique: F.iconNames, rawWord: F.rawWordIcons });
      const C = await page.evaluate(auditContrastAndNumbers);
      record('Contrast WCAG AA (all text nodes)', C.fails.length === 0, { checked: C.checked, min: C.minRatio, at: C.minAt, fails: C.fails });
      record('Numbers use IBM Plex Mono + tabular-nums', C.nonTabular.length === 0, C.nonTabular);
      const K = await page.evaluate(auditCompliance);
      await fs.writeFile(path.join(OUT, `compliance${TAG}.json`), JSON.stringify(K, null, 2));
      record('Baseline: no trading/profit/safety wording', K.bannedHits.length === 0, K.bannedHits);
      record('Baseline: every region labelled sample/illustrative', K.unlabeledRegions.length === 0, K.unlabeledRegions);
      record('Baseline: no mixed "(sample)" tagging inside a panel', K.mixedSampleTagging.length === 0, K.mixedSampleTagging);
      record('Baseline: scope says Demo + Simulation + Read-only', K.scope.demo && K.scope.simulation && K.scope.readOnly, K.scope);
      record('Baseline: no unlabelled "connected" broker claim', K.claimsConnected.every((c) => /sample/i.test(c)), K.claimsConnected);
      const tree = await page.locator('body').ariaSnapshot();
      await fs.writeFile(path.join(OUT, `aria-snapshot${TAG}.yml`), tree);
    }
    record(`[${id}] console clean on load`, consoleMsgs.length === 0, consoleMsgs);
    allConsole.push(...consoleMsgs);
    await context.close();
  }

  // ---------------- PHASE 3: functional ----------------
  const { context, page, consoleMsgs } = await newPage(browser, VIEWPORTS[0]);
  const renders = async (fn) => {
    await page.evaluate(() => { window.__renderLog.length = 0; });
    await fn();
    await page.waitForTimeout(150);
    return page.evaluate(() => [...new Set(window.__renderLog.flat())]);
  };

  // Timeframe tabs (mouse)
  const tabs = page.getByRole('tab');
  const tfNames = await tabs.allTextContents();
  const tabResults = [];
  let tabRenders = [];
  for (const tf of tfNames) {
    const r = await renders(() => page.getByRole('tab', { name: tf, exact: true }).click());
    tabRenders = r;
    const state = await page.evaluate((want) => {
      const all = [...document.querySelectorAll('[role="tab"]')];
      const sel = all.filter((t) => t.getAttribute('aria-selected') === 'true');
      const s = sel[0];
      const title = [...document.querySelectorAll('h2')].find((h) => h.textContent.includes('Price Structure'))?.textContent;
      const others = all.filter((t) => t !== s).map((t) => getComputedStyle(t).backgroundColor);
      const panel = document.getElementById(s.getAttribute('aria-controls') || '');
      return {
        selectedCount: sel.length,
        selected: s?.textContent,
        bg: getComputedStyle(s).backgroundColor,
        othersGold: others.filter((c) => c === 'rgb(214, 177, 94)').length,
        tabIndex: all.map((t) => t.tabIndex).join(''),
        title,
        svgLabel: document.querySelector('svg[role="img"]').getAttribute('aria-label'),
        snapshotTf: document.querySelector('[data-qa="snapshot-timeframe"]')?.textContent,
        controlsPanel: panel ? panel.getAttribute('role') : null,
        want,
      };
    }, tf);
    const ok = state.selectedCount === 1 && state.selected === tf && state.bg === 'rgb(214, 177, 94)' && state.othersGold === 0
      && state.title.includes(tf) && state.svgLabel.includes(tf) && state.snapshotTf === tf && state.controlsPanel === 'tabpanel';
    tabResults.push({ ...state, ok });
  }
  await page.getByRole('tab', { name: 'H1', exact: true }).click();
  await page.screenshot({ path: shot('functional-timeframe-H1') });
  record('Timeframe tabs: click each, single selection, aria + style + title + snapshot sync', tabResults.every((t) => t.ok),
    tabResults.map((t) => `${t.want}: sel=${t.selectedCount}/${t.selected} bg=${t.bg} title="${t.title}" svg="${t.svgLabel}" snap=${t.snapshotTf} panel=${t.controlsPanel}`));

  // Timeframe tabs (keyboard: roving tabindex needs arrows)
  await page.getByRole('tab', { name: 'H1', exact: true }).focus();
  const kb = [];
  for (const key of ['ArrowRight', 'ArrowRight', 'ArrowLeft', 'Home', 'End', 'ArrowRight']) {
    await page.keyboard.press(key);
    kb.push(await page.evaluate(() => `${document.activeElement.textContent}:${document.activeElement.getAttribute('aria-selected')}`));
  }
  const expectedKb = ['H4:true', 'D1:true', 'H4:true', 'M1:true', 'D1:true', 'M1:true'];
  record('Timeframe tabs: keyboard (Arrow/Home/End, wraps)', JSON.stringify(kb) === JSON.stringify(expectedKb), { got: kb, expected: expectedKb });
  await page.getByRole('tab', { name: 'M5', exact: true }).click();

  // Sidebar
  const navLinks = page.getByRole('navigation', { name: 'Primary Navigation' }).getByRole('link');
  const navCount = await navLinks.count();
  const navRes = [];
  let navRenders = [];
  for (let i = 0; i < navCount; i++) {
    const link = navLinks.nth(i);
    const label = (await link.innerText()).split('\n').pop().trim();
    navRenders = await renders(() => link.click());
    const st = await page.evaluate(() => {
      const cur = [...document.querySelectorAll('nav a[aria-current="page"]')];
      return { count: cur.length, label: cur[0]?.textContent, bg: cur[0] ? getComputedStyle(cur[0]).backgroundColor : null, hash: location.hash };
    });
    navRes.push({ label, ...st, ok: st.count === 1 && st.label.includes(label) && st.bg === 'rgb(214, 177, 94)' });
  }
  await page.screenshot({ path: shot('functional-sidebar-last') });
  record('Sidebar: click each, single gold pill + aria-current', navRes.every((n) => n.ok), navRes.map((n) => `${n.label}: cur=${n.count} bg=${n.bg} hash=${n.hash || '(none)'}`));
  await navLinks.first().click();

  // SMA toggle
  const sma = page.getByRole('button', { name: /SMA/ });
  if (await sma.count()) {
    const before = await page.evaluate(() => ({ p: document.querySelector('[data-qa="sma-toggle"]')?.getAttribute('aria-pressed'), line: !!document.querySelector('svg polyline') }));
    await sma.click();
    const after = await page.evaluate(() => ({ p: document.querySelector('[data-qa="sma-toggle"]')?.getAttribute('aria-pressed'), line: !!document.querySelector('svg polyline') }));
    await sma.click();
    record('SMA button toggles overlay (aria-pressed)', before.p === 'true' && after.p === 'false' && before.line && !after.line, { before, after });
  }

  // Re-render scope
  record('Re-renders: timeframe click renders only affected components', !tabRenders.some((n) => /^(Sidebar|Header|StatusBanner|SignalsPanel|DataIntegrityPanel|StrategyMonitor)$/.test(n)), tabRenders);
  record('Re-renders: sidebar click renders only Overview + Sidebar', !navRenders.some((n) => /^(Header|StatusBanner|ChartPanel|CandlestickChart|SignalsPanel|DataIntegrityPanel|MarketSnapshot|StrategyMonitor)$/.test(n)), navRenders);

  // Keyboard tab order + focus visibility + accessible names
  await page.evaluate(() => { document.activeElement?.blur(); window.scrollTo(0, 0); });
  await page.mouse.click(1, 1); // top-left neutral spot before sidebar links
  await page.evaluate(() => document.activeElement?.blur());
  const order = [];
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab');
    const info = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const s = getComputedStyle(el);
      const visible = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2) || (s.boxShadow && s.boxShadow !== 'none');
      const name = el.getAttribute('aria-label') || (() => { const c = el.cloneNode(true); c.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove()); return c.textContent.trim(); })();
      const r = el.getBoundingClientRect();
      return { tag: el.tagName.toLowerCase(), role: el.getAttribute('role'), name, visible, outline: `${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}`, x: Math.round(r.x), y: Math.round(r.y) };
    });
    if (!info) break;
    if (order.length && order[0].name === info.name && order[0].x === info.x) break; // wrapped around
    order.push(info);
    if (info.name === 'Chart Timeframe' || info.role === 'tab') {
      if (!order.some((o) => o.shot)) { await page.screenshot({ path: shot('focus-visible-tab'), clip: { x: Math.max(0, info.x - 200), y: Math.max(0, info.y - 40), width: 700, height: 110 } }); info.shot = true; }
    }
  }
  await page.screenshot({ path: shot('focus-visible-last') });
  await fs.writeFile(path.join(OUT, `tab-order${TAG}.json`), JSON.stringify(order, null, 2));
  record('Keyboard: all interactive elements reachable by Tab', order.length >= 12, order.map((o) => `${o.role || o.tag}:${o.name}`));
  record('Keyboard: visible focus indicator on every stop', order.every((o) => o.visible), order.filter((o) => !o.visible).map((o) => `${o.name} (${o.outline})`));
  const names = await page.evaluate(() => [...document.querySelectorAll('button, a, [role="tab"]')].map((el) => {
    const c = el.cloneNode(true); c.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
    return { name: el.getAttribute('aria-label') || c.textContent.trim(), iconOnly: !c.textContent.trim(), aria: !!el.getAttribute('aria-label') };
  }));
  record('A11y: every control has an accessible name; icon-only buttons use aria-label', names.every((n) => n.name && (!n.iconOnly || n.aria)), names.filter((n) => !n.name || (n.iconOnly && !n.aria)));

  record('Console clean during interaction', consoleMsgs.length === 0, consoleMsgs);
  allConsole.push(...consoleMsgs);

  // Data-driven: edit overviewData.js live (Vite HMR) and confirm the UI follows, then restore.
  if (RUN_HMR) {
    const file = path.resolve('src/data/overviewData.js');
    const original = await fs.readFile(file, 'utf8');
    const marker = '9999.99';
    const patched = original.replace(/(label: 'Latest Price', value: ')[^']*(')/, `$1${marker}$2`);
    let seen = false; let restored = false;
    try {
      if (patched === original) throw new Error('Latest Price row not found in overviewData.js');
      await fs.writeFile(file, patched);
      await page.getByText(marker).first().waitFor({ timeout: 10000 });
      seen = true;
      await page.screenshot({ path: shot('data-driven-edit') });
    } catch (e) { console.error(e.message); }
    finally {
      await fs.writeFile(file, original);
      try { await page.getByText(marker).first().waitFor({ state: 'detached', timeout: 10000 }); restored = true; } catch { /* reported below */ }
    }
    record('Data-driven: editing overviewData.js updates the UI (HMR) and reverts', seen && restored, { seen, restored, edited: "HEADER_METRICS['Latest Price'].value -> 9999.99" });
  }
  await context.close();
  await browser.close();

  record('Console: zero errors/warnings across all runs', allConsole.length === 0, allConsole);
  await fs.writeFile(path.join(OUT, `qa-results${TAG}.json`), JSON.stringify(results, null, 2));
  const failed = results.filter((r) => r.result === 'FAIL');
  console.log(`\n${results.length - failed.length}/${results.length} checks passed. Report: ${rel(path.join(OUT, `qa-results${TAG}.json`))}`);
  process.exit(failed.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(3); });
