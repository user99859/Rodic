import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

async function main() {
  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
  });

  try {
    const context = await browser.newContext();
    const page = await context.newPage();

    const consoleErrors = [];
    const pageErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Login
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.click('button[type="submit"]');
    await page.waitForSelector('button:has-text("Documents")');

    // 2. Open PDF from Documents list
    await page.click('button:has-text("Documents")');
    await page.waitForSelector('button:has-text("View PDF")');
    await page.locator('button:has-text("View PDF")').first().click();
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    const docCanvasBox = await page.locator(".pdf-page-box canvas").first().boundingBox();
    assert(docCanvasBox && docCanvasBox.width > 100 && docCanvasBox.height > 100, "Documents PDF canvas did not render");

    // 3. Hard refresh while viewing PDF from Documents
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });

    // 4. Ask a question in Chat and click a citation
    await page.click('button:has-text("Chat")');
    await page.fill(".chat-input-bar input", "What does clause 4.12.3 say about WMM compaction?");
    await page.click('.chat-input-bar button[type="submit"]');
    await page.waitForSelector(".cite-card", { timeout: 60000 });
    await page.locator(".cite-card").first().click();
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    await page.waitForSelector(".pdf-highlight", { timeout: 10000 });
    const highlightCount = await page.locator(".pdf-highlight").count();
    assert(highlightCount >= 1, "Expected at least one highlight box on cited PDF page");

    // 5. Hard refresh on cited PDF page
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    await page.waitForSelector(".pdf-highlight", { timeout: 10000 });

    // Verify zero console errors and zero page errors across valid flows
    assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join("; ")}`);
    assert.equal(pageErrors.length, 0, `Unexpected page errors: ${pageErrors.join("; ")}`);

    // 6. Verify 401 shows clear auth message + Retry button (NOT "worker failed")
    await page.evaluate(() => {
      const saved = JSON.parse(sessionStorage.getItem("rodicrag_session_v1") || "{}");
      saved.token = "invalid.jwt.token";
      sessionStorage.setItem("rodicrag_session_v1", JSON.stringify(saved));
    });
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForSelector(".pdf-state-box .error", { timeout: 10000 });
    const errText = await page.locator(".pdf-state-box .error").innerText();
    assert(errText.includes("401"), `Expected clear 401 message, got: ${errText}`);
    assert(!errText.toLowerCase().includes("worker failed"), `Should not say worker failed: ${errText}`);
    await page.waitForSelector('.pdf-state-box button:has-text("Retry")');

    console.log("Playwright PDF viewer check PASSED (Documents + Citation + Highlights + Hard Refresh + 401 Retry + 0 console errors)");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
