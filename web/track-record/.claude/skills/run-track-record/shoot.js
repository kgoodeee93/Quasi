// Load the track-record page in Chromium, print what rendered, screenshot it.
//   node .claude/skills/run-track-record/shoot.js [baseUrl] [outDir]
// Shots: desktop (1280x900), phone (390x844), desktop-dark. Exits 1 on any page/console error.
const { chromium } = require('playwright');

(async () => {
  const base = process.argv[2] || 'http://127.0.0.1:8766';
  const out = process.argv[3] || '/tmp/track-shots';
  require('fs').mkdirSync(out, { recursive: true });
  let browser;
  try { browser = await chromium.launch(); }
  catch (e) { browser = await chromium.launch({ executablePath: '/opt/pw-browsers/chromium' }); }
  const errors = [];
  const shots = [['desktop', { width: 1280, height: 900 }, 'light'], ['phone', { width: 390, height: 844 }, 'light'],
                 ['desktop-dark', { width: 1280, height: 900 }, 'dark']];
  for (const [name, viewport, colorScheme] of shots) {
    const page = await browser.newPage({ viewport, colorScheme, deviceScaleFactor: 1 });
    page.on('pageerror', e => errors.push(`${name}: ${e.message}`));
    page.on('console', m => { if (m.type() === 'error') errors.push(`${name}: ${m.text()}`); });
    await page.goto(base + '/', { waitUntil: 'networkidle' });
    await page.waitForFunction(() => document.getElementById('c-count').textContent !== '–'
      || !document.getElementById('empty').hidden, null, { timeout: 15000 });
    const seen = await page.evaluate(() => ({
      alerts: document.getElementById('c-count').textContent,
      listed: [...document.querySelectorAll('#recent tbody tr a')].map(a => a.textContent),
      empty: document.getElementById('empty').hidden ? null : document.getElementById('empty').textContent,
      cta: document.getElementById('join').hidden ? null : document.getElementById('join').href,
      overflow: document.documentElement.scrollWidth > window.innerWidth,
    }));
    await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
    console.log(name, JSON.stringify(seen));
  }
  await browser.close();
  console.log(errors.length ? 'errors:\n  ' + errors.join('\n  ') : 'errors: (none)');
  process.exit(errors.length ? 1 : 0);
})();
