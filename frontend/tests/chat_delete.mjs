import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

async function askOneQuestion(page, text, expectedAssistantCount) {
  await page.fill(".chat-input-bar input", text);
  await page.click('.chat-input-bar button[type="submit"]');
  await page.waitForFunction(
    (count) => document.querySelectorAll(".msg-bubble.assistant").length >= count,
    expectedAssistantCount,
    { timeout: 60000 }
  );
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

    // Log in via API to inspect initial sidebar and create two real DB conversations cleanly
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.fill('input[type="email"]', "eng2@demo.test");
    await page.fill('input[type="password"]', "Demo@1234");
    await page.click('button[type="submit"]');
    await page.waitForSelector(".chat-input-bar input");

    // Create 2 real backend conversations using a real chat call or lightweight DB seed via /api/chat
    // Using /api/chat against the live stack creates real DB conversations with real IDs.
    await askOneQuestion(page, "What does clause 13.3 say about Retention Money?", 1);
    await page.waitForSelector(".conv-row");
    const firstRowsCount = await page.locator(".conv-row").count();

    await page.click('button:has-text("+ New Chat")');
    await page.waitForSelector(".empty-state");
    await askOneQuestion(page, "What is the M40 minimum cement content?", 1);
    await page.waitForFunction(
      (minCount) => document.querySelectorAll(".conv-row").length >= minCount,
      firstRowsCount + 1,
      { timeout: 10000 }
    );
    const totalBeforeDelete = await page.locator(".conv-row").count();
    assert(totalBeforeDelete >= 2, `Expected >= 2 conversations, got ${totalBeforeDelete}`);

    // Cancel check on trash icon
    await page.locator(".conv-row.active .conv-delete-btn").click();
    await page.waitForSelector('[role="dialog"]');
    await page.click('[role="dialog"] button:has-text("Cancel")');
    assert.equal(await page.locator('[role="dialog"]').count(), 0);
    assert.equal(await page.locator(".conv-row").count(), totalBeforeDelete);

    // Delete active conversation -> dialog confirm -> row removed & active view resets to empty chat
    await page.locator(".conv-row.active .conv-delete-btn").click();
    await page.waitForSelector('[role="dialog"]');
    await page.click('[role="dialog"] button:has-text("Delete")');
    await page.waitForFunction(
      (expected) => document.querySelectorAll(".conv-row").length === expected,
      totalBeforeDelete - 1,
      { timeout: 10000 }
    );
    await page.waitForSelector(".empty-state", { timeout: 5000 });
    assert.equal(await page.locator(".msg-bubble").count(), 0);

    // Verify persistence after reload
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForSelector(".conv-row");
    assert.equal(await page.locator(".conv-row").count(), totalBeforeDelete - 1);

    // Clear all chats -> confirms dialog -> all rows removed & empty chat shown
    await page.click('button:has-text("Clear all chats")');
    await page.waitForSelector('[role="dialog"]');
    await page.click('[role="dialog"] button:has-text("Clear All")');
    await page.waitForFunction(
      () => document.querySelectorAll(".conv-row").length === 0,
      null,
      { timeout: 10000 }
    );
    await page.waitForSelector(".empty-state", { timeout: 5000 });

    assert.equal(
      consoleErrors.length,
      0,
      `Expected 0 console errors, saw: ${consoleErrors.join(" | ")}`
    );
    console.log("PASS: sidebar delete trash icon, confirm dialog, active chat reset, Clear all chats, 0 console errors");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
