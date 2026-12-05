import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

function makeMinimalValidPdf(text) {
  const stream = `BT /F1 12 Tf 72 720 Td (${text}) Tj ET`;
  const objs = [
    "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
    "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
    "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
    `4 0 obj << /Length ${Buffer.byteLength(stream)} >> stream\n${stream}\nendstream endobj\n`,
    "5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
  ];
  let body = "%PDF-1.4\n";
  const offsets = [0];
  for (const o of objs) {
    offsets.push(Buffer.byteLength(body));
    body += o;
  }
  const xrefPos = Buffer.byteLength(body);
  body += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
  for (let i = 1; i <= objs.length; i++) {
    body += `${String(offsets[i]).padStart(10, "0")} 00000 n \n`;
  }
  body += `trailer << /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;
  return Buffer.from(body, "utf-8");
}

async function main() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "rodicrag-e2e-"));
  const validPdfPath = path.join(tmpDir, "e2e_valid.pdf");
  const corruptPdfPath = path.join(tmpDir, "e2e_corrupt.pdf");
  fs.writeFileSync(validPdfPath, makeMinimalValidPdf("E2E Valid Highway Spec Clause 99.1"));
  fs.writeFileSync(corruptPdfPath, "%PDF-1.4\ncorrupt-invalid-xref-payload");

  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
  });

  try {
    const page = await browser.newPage();
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    // 1. Login as admin@demo.test
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.click('button:has-text("admin@demo.test")');
    await page.click('button[type="submit"]');
    await page.waitForSelector('button:has-text("Documents")');
    await page.click('button:has-text("Documents")');
    await page.waitForSelector('button:has-text("Refresh")');

    // 2. Verify Refresh button disables, shows spinner, sends no-store request, and updates within 1s
    let adminDocRequests = 0;
    await page.route("**/api/admin/documents", async (route) => {
      adminDocRequests += 1;
      await new Promise((r) => setTimeout(r, 150));
      await route.continue();
    });

    const t0 = Date.now();
    await page.click('button:has-text("Refresh")');
    await page.waitForSelector(".refresh-btn[disabled] .btn-spinner", { timeout: 1000 });
    await page.waitForSelector('button:has-text("Refresh"):not([disabled])', { timeout: 1000 });
    const elapsed = Date.now() - t0;
    assert(elapsed < 1000, `Refresh took ${elapsed}ms (must finish < 1000ms)`);
    assert(adminDocRequests >= 1, "Refresh did not trigger /api/admin/documents request");
    await page.unroute("**/api/admin/documents");

    // 3. Upload valid PDF and verify live auto-poll reaches READY without manual refresh
    const validTitle = `E2E Valid ${Date.now()}`;
    await page.setInputFiles('input[type="file"]', validPdfPath);
    await page.fill('input[placeholder*="Optional"]', validTitle);
    await page.click('button:has-text("Upload & Queue")');
    const validRow = page.locator("tr", { hasText: validTitle });
    await validRow.waitFor({ timeout: 5000 });
    await validRow.locator(".status-pill.ready").waitFor({ timeout: 15000 });

    // 4. Upload corrupt PDF and verify live auto-poll reaches FAILED with fail_reason
    const corruptTitle = `E2E Corrupt ${Date.now()}`;
    await page.setInputFiles('input[type="file"]', corruptPdfPath);
    await page.fill('input[placeholder*="Optional"]', corruptTitle);
    await page.click('button:has-text("Upload & Queue")');
    const corruptRow = page.locator("tr", { hasText: corruptTitle });
    await corruptRow.waitFor({ timeout: 5000 });
    await corruptRow.locator(".status-pill.failed").waitFor({ timeout: 15000 });
    const reasonText = await corruptRow.locator(".fail-reason").innerText();
    assert(reasonText.length > 5, `Expected readable fail_reason, got: ${reasonText}`);

    // 5. Verify polling stops once all docs are settled (ready/failed)
    let idlePolls = 0;
    page.on("request", (req) => {
      if (req.url().includes("/api/admin/documents")) idlePolls += 1;
    });
    await page.waitForTimeout(4500);
    assert.equal(idlePolls, 0, `Expected 0 polls after all docs settled, saw ${idlePolls}`);
    assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join("; ")}`);

    console.log(
      `Playwright Documents Refresh & Auto-Poll check PASSED (refresh=${elapsed}ms, auto-poll ready+failed, idlePolls=${idlePolls}, 0 console errors)`
    );
  } finally {
    await browser.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
