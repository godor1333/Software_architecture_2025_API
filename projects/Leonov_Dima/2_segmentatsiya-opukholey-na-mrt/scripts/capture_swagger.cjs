/* Real screenshots of the API's Swagger UI, without generated HTML or mocked responses. */
const fs = require('fs');
const path = require('path');
const [base, sid, root, browserPath, playwrightPath] = process.argv.slice(2);
const {chromium} = require(playwrightPath || 'playwright');

(async () => {
  const browser = await chromium.launch({headless: true, ...(browserPath ? {executablePath: browserPath} : {})});
  try {
    // A compact viewport keeps the actual JSON text readable in an A4 report.
    const context = await browser.newContext({viewport: {width: 800, height: 1100}, deviceScaleFactor: 1});
    const page = await context.newPage();
    await page.goto(base + '/docs', {waitUntil: 'networkidle'});
    await page.locator('.swagger-ui').waitFor({timeout: 60000});

    async function execute(pathname, values) {
      const block = page.locator('.opblock').filter({has: page.locator(`.opblock-summary-path[data-path="${pathname}"]`)});
      await block.locator('.opblock-summary').click();
      await block.getByRole('button', {name: 'Try it out', exact: true}).click();
      for (const [parameter, value] of Object.entries(values)) {
        await block.locator(`input[placeholder="${parameter}"]`).fill(value);
      }
      await block.getByRole('button', {name: 'Execute', exact: true}).click();
      await block.locator('.responses-wrapper .response-col_status', {hasText: '200'}).first().waitFor();
      await block.locator('.live-responses-table').waitFor();
      return block;
    }

    const health = await execute('/health', {});
    await health.screenshot({path: path.join(root, 'docs/img/service_swagger_health.png')});
    await health.locator('.opblock-summary').click();
    const result = await execute('/v1/studies/{sid}', {sid, 'x-api-token': 'dev-token'});
    const responseText = await result.locator('.live-responses-table').innerText();
    if (!responseText.includes('done') || !responseText.includes(sid) || !responseText.includes('unet')) {
      throw new Error('Swagger did not show the expected live study result: ' + responseText);
    }
    await result.screenshot({path: path.join(root, 'docs/img/service_swagger_result.png')});
    await result.locator('.live-responses-table').screenshot({path: path.join(root, 'docs/img/service_swagger_response_body.png')});
    fs.writeFileSync(path.join(root, 'docs/evidence/swagger_response.txt'), responseText);
    fs.writeFileSync(path.join(root, 'docs/evidence/browser_capture.json'), JSON.stringify({
      browser: await browser.version(), url: page.url(), study_id: sid,
      screenshots: ['docs/img/service_swagger_health.png', 'docs/img/service_swagger_result.png', 'docs/img/service_swagger_response_body.png'],
      captured_at_utc: new Date().toISOString(), response_from_real_server: true
    }, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
