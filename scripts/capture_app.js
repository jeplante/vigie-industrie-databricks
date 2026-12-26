// Capture the App offline (recorded snapshot, no Databricks) and check the redesign's first-screen promises.
//
//   node scripts/capture_app.js <snapshot.json> <output folder> [python]
//
// Starts the App with VIGIE_OFFLINE_SNAPSHOT, takes life and P&C screenshots at 1440x900, 1280x720 and 390x844,
// and exits 1 if, at 1280x720, the comparison does not end inside the first screen (critical alerts, shown first on
// purpose, are not counted) or scrolls horizontally.
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const [snapshot, out, python = 'python'] = process.argv.slice(2);
if (!snapshot || !out) {
  console.error('usage: node scripts/capture_app.js <snapshot.json> <output folder> [python]');
  process.exit(2);
}
const app = path.resolve(__dirname, '..', 'apps', 'gold_viewer');
const port = 8611;
const url = `http://localhost:${port}`;

async function waitForServer() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try { if ((await fetch(url)).ok) return; } catch (error) { /* not up yet */ }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  throw new Error('the offline App did not start');
}

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const server = spawn(python, ['-m', 'streamlit', 'run', 'app.py', '--server.headless', 'true', '--server.port', String(port)], {
    cwd: app,
    env: { ...process.env, VIGIE_OFFLINE_SNAPSHOT: path.resolve(snapshot), GOLD_CATALOG: 'workspace', GOLD_SCHEMA: 'vigie',
      GOLD_TABLE: 'gold_observations', STREAMLIT_BROWSER_GATHER_USAGE_STATS: 'false' },
    stdio: 'ignore',
  });
  const problems = [];
  try {
    await waitForServer();
    const browser = await chromium.launch();
    for (const [universe, query] of [['vie', 'vie'], ['vie-cumul', 'vie&base=cumul'], ['dommages', 'dommages'],
      ['dommages-cumul', 'dommages&base=cumul']]) {
      for (const [width, height] of [[1440, 900], [1280, 720], [390, 844]]) {
        const page = await browser.newPage({ viewport: { width, height } });
        await page.goto(`${url}/?univers=${query}`, { waitUntil: 'networkidle' });
        await page.waitForSelector('.comparison-wrap', { timeout: 60000 });
        await page.waitForTimeout(2000);
        await page.screenshot({ path: path.join(out, `${universe}-${width}x${height}.png`) });
        if (width === 1280) {
          const box = await page.evaluate(() => {
            const wrap = document.querySelector('.comparison-wrap');
            // Critical alerts come first on purpose; the promise is measured without them.
            const alerts = [...document.querySelectorAll('[data-testid="stAlertContentError"]')]
              .map((node) => node.closest('[data-testid="stElementContainer"]') || node)
              .filter((node) => node.getBoundingClientRect().bottom <= wrap.getBoundingClientRect().top)
              .reduce((total, node) => total + node.getBoundingClientRect().height + 16, 0);
            return { bottom: wrap.getBoundingClientRect().bottom - alerts, alerts,
                     scroll: wrap.scrollWidth, client: wrap.clientWidth };
          });
          if (box.bottom > height) problems.push(`${universe}: comparison ends at ${Math.round(box.bottom)} px, below the ${height} px screen`);
          if (box.scroll > box.client) problems.push(`${universe}: comparison scrolls horizontally (${box.scroll} > ${box.client} px)`);
        }
        await page.close();
      }
    }
    await browser.close();
  } finally {
    server.kill();
  }
  console.log(problems.length ? problems.join('\n') : 'first screen: comparison fully visible, no horizontal scroll');
  process.exit(problems.length ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(1); });
