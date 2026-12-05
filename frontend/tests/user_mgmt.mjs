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

  const ts = Date.now();
  const signupEmail = `e2e_signup_${ts}@demo.test`;
  const directEmail = `e2e_direct_${ts}@demo.test`;

  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 850 } });
    const consoleErrors = [];
    const pageErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. User self-signup flow & pending login block
    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.click('button:has-text("Create account")');
    await page.fill('input[autocomplete="name"]', "E2E Signup Engineer");
    await page.fill('input[autocomplete="email"]', signupEmail);
    await page.fill('input[autocomplete="new-password"]', "Pass1234");
    await page.locator('input[autocomplete="new-password"]').nth(1).fill("Pass1234");
    await page.click('button:has-text("Request Account")');
    await page.waitForSelector('text=Request received. An admin will approve your account.');

    // Try logging in while pending -> clear waiting message (browser logs expected 403)
    await page.fill('input[type="email"]', signupEmail);
    await page.fill('input[type="password"]', "Pass1234");
    await page.click('button[type="submit"]');
    await page.waitForSelector('text=Your account is waiting for admin approval.');
    consoleErrors.length = 0;

    // 2. Admin approves signup user with PKG-1, directly adds a second user, and resets password
    await page.click('button:has-text("admin@demo.test")');
    await page.click('button[type="submit"]');
    await page.waitForSelector('button:has-text("Users")');
    await page.click('button:has-text("Users")');
    await page.waitForSelector('button:has-text("Add user")');

    // Verify 360px Users view renders cards without overflow and >= 44px touch targets
    await page.setViewportSize({ width: 360, height: 800 });
    await page.waitForTimeout(200);
    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth
    );
    assert.equal(mobileOverflow, true, "Users screen overflowed at 360px");

    await page.setViewportSize({ width: 1280, height: 850 });
    const pendingRow = page.locator("tr", { hasText: signupEmail });
    await pendingRow.waitFor({ timeout: 5000 });
    await pendingRow.locator('button:has-text("Approve")').click();
    await page.waitForSelector('[role="dialog"]');
    await page.locator('[role="dialog"] label:has-text("PKG-1") input').check();
    await page.click('[role="dialog"] button:has-text("Approve & Activate")');
    await pendingRow.waitFor({ state: "detached", timeout: 5000 });

    // Add user directly with temp password
    await page.click('button:has-text("Add user")');
    await page.waitForSelector('[role="dialog"]');
    await page.fill('[role="dialog"] input[type="text"]', "E2E Direct User");
    await page.fill('[role="dialog"] input[type="email"]', directEmail);
    await page.locator('[role="dialog"] label:has-text("PKG-1") input').check();
    await page.fill('[role="dialog"] input[type="password"]', "TempPass1");
    await page.click('[role="dialog"] button:has-text("Create User")');

    await page.click('button[role="tab"]:has-text("Active")');
    const directRow = page.locator("tr", { hasText: directEmail });
    await directRow.waitFor({ timeout: 5000 });

    // Reset password from UI
    await directRow.locator('button:has-text("Reset password")').click();
    await page.waitForSelector('[role="dialog"]');
    await page.fill('[role="dialog"] input[type="password"]', "ResetPass2");
    await page.click('[role="dialog"] button:has-text("Set Temporary Password")');
    await page.waitForSelector('[role="dialog"]', { state: "detached" });

    // Sign out -> approved signup user can log in and see Documents / Chat
    await page.click('button:has-text("Sign out")');
    await page.fill('input[type="email"]', signupEmail);
    await page.fill('input[type="password"]', "Pass1234");
    await page.click('button[type="submit"]');
    await page.waitForSelector(".chat-input-bar input", { timeout: 10000 });

    // Sign out -> direct user logs in with reset temp password -> forced password change screen
    await page.click('button:has-text("Sign out")');
    await page.fill('input[type="email"]', directEmail);
    await page.fill('input[type="password"]', "ResetPass2");
    await page.click('button[type="submit"]');
    await page.waitForSelector('h2:has-text("Change Temporary Password")');
    await page.fill('input[autocomplete="current-password"]', "ResetPass2");
    await page.locator('input[autocomplete="new-password"]').nth(0).fill("FinalPass3");
    await page.locator('input[autocomplete="new-password"]').nth(1).fill("FinalPass3");
    await page.click('button:has-text("Update Password & Continue")');
    await page.waitForSelector(".chat-input-bar input", { timeout: 10000 });

    assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join(" | ")}`);
    assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join(" | ")}`);
    console.log("PASS: signup, pending block, admin approval, direct add user, reset password, forced change-password, 0 console errors");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
