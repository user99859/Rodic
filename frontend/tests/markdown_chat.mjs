import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

async function askAndWait(page, question, expectedCount) {
  await page.fill(".chat-input-bar input", question);
  await page.click('.chat-input-bar button[type="submit"]');
  await page.waitForFunction(
    (count) => document.querySelectorAll(".msg-bubble.assistant").length >= count,
    expectedCount,
    { timeout: 60000 }
  );
  // Wait until streaming finishes and button text returns to Send
  await page.waitForSelector('.chat-input-bar button:has-text("Send")', {
    timeout: 60000,
  });
}

async function main() {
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

    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.click('button[type="submit"]');
    await page.waitForSelector(".chat-input-bar input");

    // 1. List / clause question renders real Markdown list/headings + clickable citation chips
    await askAndWait(page, "What does clause 4.12.3 say about WMM compaction?", 1);
    const firstMsg = page.locator(".msg-bubble.assistant").nth(0);
    const listItems = await firstMsg.locator(".md-body li").count();
    assert(listItems >= 1, "Expected rendered Markdown bullet list items (<li>) in assistant answer");
    const chipCount1 = await firstMsg.locator(".md-body .cite-chip").count();
    assert(chipCount1 >= 1, "Expected inline .cite-chip button(s) inside Markdown answer");

    // Click inline chip -> opens PDF at exact page with highlight
    await firstMsg.locator(".md-body .cite-chip").first().click();
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    await page.waitForSelector(".pdf-highlight", { timeout: 10000 });

    // 2. Table question renders a real scrollable HTML table inside .md-table-wrap
    await askAndWait(
      page,
      "Show the Quality Control test frequency table for all road layers as a table.",
      2
    );
    const secondMsg = page.locator(".msg-bubble.assistant").nth(1);
    const tableCount = await secondMsg.locator(".md-body .md-table-wrap table").count();
    const rowCount = await secondMsg.locator(".md-body .md-table-wrap table tr").count();
    assert(tableCount >= 1 && rowCount >= 2, "Expected rendered HTML table with rows");
    await secondMsg.locator(".md-body .cite-chip").first().click();
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    const headerText = await page.locator(".pdf-header").innerText();
    assert(headerText.includes("Page 1"), `Expected Page 1 for QC frequency table, got: ${headerText}`);

    // 3. No-answer question renders distinct .no-answer styling and .closest-box cards
    await askAndWait(page, "What is the toll plaza ETC RFID lane bandwidth specification?", 3);
    const thirdMsg = page.locator(".msg-bubble.assistant").nth(2);
    await thirdMsg.locator(".no-answer-badge").waitFor({ timeout: 5000 });
    const isNoAnswerClass = await thirdMsg.evaluate((el) => el.classList.contains("no-answer"));
    assert(isNoAnswerClass, "Expected .no-answer class on assistant refusal bubble");
    const closestCards = await thirdMsg.locator(".closest-box .closest-card").count();
    assert(closestCards >= 1, "Expected closest-passage cards on refusal");

    // 4. HTML sanitization: verify raw <script>/<img> HTML injection is stripped/not in DOM
    await page.route("**/api/chat", async (route) => {
      const sse =
        'event: token\ndata: {"delta": "- Safe text <script>window.__xss=1</script><img src=x onerror=window.__xss=2> [P1]."}\n\n' +
        'event: citations\ndata: {"citations": [], "closest_passages": [], "validated_answer": "- Safe text <script>window.__xss=1</script><img src=x onerror=window.__xss=2>."}\n\n' +
        'event: done\ndata: {"conversation_id": 999999, "message_id": 999999, "no_answer": false, "latency_ms": 1}\n\n';
      await route.fulfill({
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
        body: sse,
      });
    });
    await askAndWait(page, "test xss sanitization", 4);
    const xssCheck = await page.evaluate(() => ({
      xss: window.__xss ?? null,
      scriptsInMd: document.querySelectorAll(".md-body script").length,
      imgsInMd: document.querySelectorAll(".md-body img").length,
    }));
    assert.equal(xssCheck.xss, null, "XSS payload executed!");
    assert.equal(xssCheck.scriptsInMd, 0, "Raw <script> element found in .md-body");
    assert.equal(xssCheck.imgsInMd, 0, "Raw <img> element found in .md-body");
    await page.unroute("**/api/chat");

    assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join("; ")}`);
    console.log(
      "Playwright Markdown Chat check PASSED (lists, scrollable table, inline cite-chips, PDF page+highlight, no-answer/closest styling, HTML sanitization, 0 console errors)"
    );
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
