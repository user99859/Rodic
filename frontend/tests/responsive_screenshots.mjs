import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const OUT_DIR =
  process.env.SCREENSHOT_DIR ??
  path.resolve(
    "C:/Users/jithe/.gemini/antigravity/brain/e07221b6-1734-4189-8fc8-29ee51283d12/scratch/screenshots"
  );

const VIEWPORTS = [
  { name: "360", width: 360, height: 800 },
  { name: "768", width: 768, height: 1024 },
  { name: "1024", width: 1024, height: 768 },
  { name: "1440", width: 1440, height: 900 },
];

async function assertNoHorizontalOverflow(page, label) {
  const metrics = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    docScrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
  }));
  assert(
    metrics.docScrollWidth <= metrics.innerWidth && metrics.bodyScrollWidth <= metrics.innerWidth,
    `${label}: horizontal overflow detected (innerWidth=${metrics.innerWidth}, doc=${metrics.docScrollWidth}, body=${metrics.bodyScrollWidth})`
  );
}

async function assertTouchTargetsAt360(page, label) {
  const smallButtons = await page.evaluate(() => {
    const issues = [];
    for (const btn of document.querySelectorAll("button")) {
      const style = window.getComputedStyle(btn);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const r = btn.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right <= 0 || r.left >= window.innerWidth) continue;
      if (r.height < 43.9 || r.width < 43.9) {
        issues.push({
          text: (btn.textContent || btn.getAttribute("aria-label") || "").trim().slice(0, 40),
          width: Math.round(r.width * 10) / 10,
          height: Math.round(r.height * 10) / 10,
        });
      }
    }
    return issues;
  });
  assert.equal(
    smallButtons.length,
    0,
    `${label}: buttons < 44px touch target at 360px: ${JSON.stringify(smallButtons)}`
  );
}

async function checkScreen(page, vp, screenName) {
  await assertNoHorizontalOverflow(page, `${screenName}@${vp.width}`);
  if (vp.width === 360) {
    await assertTouchTargetsAt360(page, `${screenName}@${vp.width}`);
  }
  await page.screenshot({
    path: path.join(OUT_DIR, `${screenName}-${vp.width}.png`),
    fullPage: false,
  });
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
  });

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const consoleErrors = [];
    const pageErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // Mock /api/chat so chat screenshot & chat layout checks run deterministically offline/quickly
    await page.route("**/api/chat", async (route) => {
      const answer =
        "### WMM Compaction Summary\n\n" +
        "- Compact WMM layers to **98% MDD** as amended [P1].\n\n" +
        "| Layer | Test | Frequency |\n|---|---|---|\n| GSB | Gradation | 1 per 200 m3 |\n| WMM | Density | 1 per 1000 m2 |\n";
      const sse =
        `event: token\ndata: ${JSON.stringify({ delta: answer })}\n\n` +
        `event: citations\ndata: ${JSON.stringify({
          citations: [],
          closest_passages: [],
          validated_answer: answer,
        })}\n\n` +
        `event: done\ndata: ${JSON.stringify({
          conversation_id: 1,
          message_id: 1,
          no_answer: false,
          latency_ms: 42,
        })}\n\n`;
      await route.fulfill({
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
        body: sse,
      });
    });

    // 1. Login screen across all 4 widths
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(100);
      await checkScreen(page, vp, "login");
    }

    // Sign in as admin so all screens (including admin feedback) are accessible
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.click('button:has-text("admin@demo.test")');
    await page.click('button[type="submit"]');
    await page.waitForSelector(".chat-input-bar input");

    // Populate a sample chat message with a Markdown table so overflow & max-width are tested
    await page.fill(".chat-input-bar input", "Show WMM compaction table");
    await page.click('.chat-input-bar button[type="submit"]');
    await page.waitForSelector(".md-table-wrap table", { timeout: 10000 });
    await page.waitForSelector('.chat-input-bar button:has-text("Send")', { timeout: 10000 });

    // 2. Chat screen across all 4 widths + mobile drawer check at 360px
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(350);
      if (vp.width === 360) {
        const sidebarRect = await page.locator(".chat-sidebar").boundingBox();
        assert(
          sidebarRect && sidebarRect.x + sidebarRect.width <= 1,
          `Sidebar should start closed off-canvas at 360px, got ${JSON.stringify(sidebarRect)}`
        );
        await page.click('button[aria-label="Open conversations menu"]');
        await page.waitForTimeout(350);
        await page.screenshot({ path: path.join(OUT_DIR, "chat-drawer-360.png") });
        await page.click('button[aria-label="Close menu"]');
        await page.waitForTimeout(350);
      } else {
        const sidebarRect = await page.locator(".chat-sidebar").boundingBox();
        assert(sidebarRect && sidebarRect.x >= 0 && sidebarRect.width > 150, `Sidebar should be visible at ${vp.width}px`);
      }
      const msgBox = await page.locator(".messages-inner").boundingBox();
      assert(msgBox && msgBox.width <= 720.5, `Messages container exceeded 720px: ${msgBox?.width}`);
      await checkScreen(page, vp, "chat");
    }

    // Verify Dark mode toggle works cleanly at 1440px
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.click('button[aria-label="Switch to dark mode"]');
    await page.waitForTimeout(100);
    assert(
      await page.evaluate(() => document.documentElement.classList.contains("dark")),
      "Expected .dark class on <html> after toggling dark mode"
    );
    await page.screenshot({ path: path.join(OUT_DIR, "chat-dark-1440.png") });
    await page.click('button[aria-label="Switch to light mode"]');
    await page.waitForTimeout(100);

    // 3. Documents screen across all 4 widths + PDF modal check at 360px
    await page.click('button:has-text("Documents")');
    await page.waitForSelector('button:has-text("View PDF")', { timeout: 15000 });
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(150);
      if (vp.width === 360) {
        const theadVisible = await page.locator("table.data-table thead").isVisible();
        assert.equal(theadVisible, false, "Table header should be hidden in mobile card mode at 360px");
      } else {
        const theadVisible = await page.locator("table.data-table thead").isVisible();
        assert.equal(theadVisible, true, `Desktop table header should be visible at ${vp.width}px`);
      }
      await checkScreen(page, vp, "documents");
    }

    // Open PDF viewer at 360px -> full-screen modal with Close button + zero overflow
    await page.setViewportSize({ width: 360, height: 800 });
    await page.locator('button:has-text("View PDF")').first().click();
    await page.waitForSelector(".pdf-page-box canvas", { timeout: 15000 });
    const pdfPaneBox = await page.locator(".pdf-pane").boundingBox();
    assert(
      pdfPaneBox && pdfPaneBox.width === 360 && pdfPaneBox.height >= 790,
      `PDF viewer should open full-screen modal at 360px, got ${JSON.stringify(pdfPaneBox)}`
    );
    await assertNoHorizontalOverflow(page, "pdf-modal@360");
    await assertTouchTargetsAt360(page, "pdf-modal@360");
    await page.screenshot({ path: path.join(OUT_DIR, "pdf-modal-360.png") });
    await page.click('.pdf-header button:has-text("Close")');

    // 4. Admin Feedback screen across all 4 widths
    await page.click('button:has-text("Feedback")');
    await page.waitForSelector('h3:has-text("User Answer Feedback")');
    await page.waitForTimeout(300);
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(150);
      await checkScreen(page, vp, "admin-feedback");
    }

    assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join(" | ")}`);
    assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join(" | ")}`);
    console.log(`PASS: responsive checks + 16 viewport screenshots saved to ${OUT_DIR}`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
