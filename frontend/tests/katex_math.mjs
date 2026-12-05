import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const CHROME_PATH =
  process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";

async function sendMockPrompt(page, answerText, convId, expectedCount) {
  await page.route("**/api/chat", async (route) => {
    const sse =
      `event: token\ndata: ${JSON.stringify({ delta: answerText })}\n\n` +
      `event: citations\ndata: ${JSON.stringify({
        citations: [],
        closest_passages: [],
        validated_answer: answerText,
      })}\n\n` +
      `event: done\ndata: ${JSON.stringify({
        conversation_id: convId,
        message_id: convId * 10,
        no_answer: false,
        latency_ms: 12,
      })}\n\n`;
    await route.fulfill({
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
      body: sse,
    });
  });

  await page.fill(".chat-input-bar input", `math test ${expectedCount}`);
  await page.click('.chat-input-bar button[type="submit"]');
  await page.waitForFunction(
    (count) => document.querySelectorAll(".msg-bubble.assistant").length >= count,
    expectedCount,
    { timeout: 15000 }
  );
  await page.waitForSelector('.chat-input-bar button:has-text("Send")', {
    timeout: 15000,
  });
  await page.unroute("**/api/chat");
}

async function main() {
  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
  });

  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const consoleErrors = [];
    const pageErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.click('button[type="submit"]');
    await page.waitForSelector(".chat-input-bar input");

    // 1. Orbital velocity + inline/display $...$ / $$...$$ math
    const orbitalAnswer =
      "Orbital parameters: inclination $i = 28^\\circ$, semi-major axis $a$, eccentricity $e$.\n\n" +
      "$$v = \\sqrt{\\frac{\\mu}{r}}$$";
    await sendMockPrompt(page, orbitalAnswer, 9001, 1);

    const msg1 = page.locator(".msg-bubble.assistant").nth(0).locator(".md-body");
    await msg1.locator(".katex").first().waitFor({ timeout: 5000 });
    const katexCount1 = await msg1.locator(".katex").count();
    assert(katexCount1 >= 4, `Expected >= 4 .katex elements (i=28°, a, e, v), got ${katexCount1}`);

    const renderedText1 = await msg1.innerText();
    assert(
      !renderedText1.includes("$"),
      `Expected zero literal '$' in rendered math output, got: ${renderedText1}`
    );
    assert(
      renderedText1.includes("28") &&
        (renderedText1.includes("∘") || renderedText1.includes("°")),
      `Expected rendered degree symbol for 28°, got: ${renderedText1}`
    );
    await page.screenshot({
      path: "C:/Users/jithe/.gemini/antigravity/brain/e07221b6-1734-4189-8fc8-29ee51283d12/scratch/screenshots/katex-math.png",
    });
    assert(
      (await msg1.locator(".katex .mfrac").count()) >= 1,
      "Expected KaTeX fraction (.mfrac) for \\frac{\\mu}{r}"
    );
    assert(
      (await msg1.locator(".katex .sqrt").count()) >= 1,
      "Expected KaTeX square root (.sqrt) for \\sqrt{...}"
    );
    assert.equal(await msg1.locator(".katex-error").count(), 0);

    // 2. Bracket/paren delimiter normalization: \( ... \) and \[ ... \]
    const mixedDelims =
      "Inclination \\( i = 28^\\circ \\), eccentricity \\(e\\), and equation:\n\n" +
      "\\[ v = \\sqrt{\\frac{\\mu}{r}} \\]";
    await sendMockPrompt(page, mixedDelims, 9001, 2);

    const msg2 = page.locator(".msg-bubble.assistant").nth(1).locator(".md-body");
    await msg2.locator(".katex").first().waitFor({ timeout: 5000 });
    const renderedText2 = await msg2.innerText();
    assert(!renderedText2.includes("$"), `Unexpected literal '$': ${renderedText2}`);
    assert(!renderedText2.includes("\\("), `Unexpected literal '\\(': ${renderedText2}`);
    assert(!renderedText2.includes("\\["), `Unexpected literal '\\[': ${renderedText2}`);
    assert((await msg2.locator(".katex-display").count()) >= 1, "Expected .katex-display from \\[...\\]");

    // 3. Invalid LaTeX does not throw/crash (throwOnError: false)
    await sendMockPrompt(page, "Fallback text with invalid $\\undefinedmacro{$ works.", 9001, 3);
    const msg3 = page.locator(".msg-bubble.assistant").nth(2).locator(".md-body");
    const txt3 = await msg3.innerText();
    assert(txt3.includes("Fallback text with invalid"), "Expected surrounding text to still render");

    // 4. Display math scrolls horizontally inside .katex-display on 360px mobile + dark mode readable
    const wideFormula =
      "Wide display formula:\n\n$$\nv = \\sqrt{\\frac{\\mu_1 + \\mu_2 + \\mu_3 + \\mu_4 + \\mu_5 + \\mu_6 + \\mu_7 + \\mu_8}{r_1 + r_2 + r_3 + r_4 + r_5}}\n$$";
    await sendMockPrompt(page, wideFormula, 9001, 4);
    await page.setViewportSize({ width: 360, height: 800 });
    await page.waitForTimeout(150);
    const overflowMetrics = await page.evaluate(() => ({
      innerWidth: window.innerWidth,
      docScroll: document.documentElement.scrollWidth,
      katexOverflowX: getComputedStyle(document.querySelector(".md-body .katex-display")).overflowX,
    }));
    assert(
      overflowMetrics.docScroll <= overflowMetrics.innerWidth,
      `Body overflowed 360px on wide equation: ${JSON.stringify(overflowMetrics)}`
    );
    assert.equal(overflowMetrics.katexOverflowX, "auto");

    // Dark mode check on .katex ink color
    await page.click('button[aria-label="Switch to dark mode"]');
    await page.waitForTimeout(100);
    const darkKatexColor = await page.evaluate(() =>
      getComputedStyle(document.querySelector(".md-body .katex")).color
    );
    assert.notEqual(darkKatexColor, "rgb(15, 23, 42)", "Dark mode KaTeX color should not remain dark ink");

    // 5. Incremental streaming: unclosed '$' stays plain without layout break until closing '$' arrives
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.evaluate(() => {
      const origFetch = window.fetch.bind(window);
      window.fetch = (input, init) => {
        if (typeof input === "string" && input.endsWith("/api/chat")) {
          window.fetch = origFetch;
          const encoder = new TextEncoder();
          const stream = new ReadableStream({
            start(controller) {
              const part1 =
                'event: token\ndata: {"delta": "Streaming inclination $i = 28^"}\n\n';
              controller.enqueue(encoder.encode(part1));
              setTimeout(() => {
                const part2 =
                  'event: token\ndata: {"delta": "\\\\circ$ complete."}\n\n' +
                  'event: citations\ndata: {"citations": [], "closest_passages": [], "validated_answer": "Streaming inclination $i = 28^\\\\circ$ complete."}\n\n' +
                  'event: done\ndata: {"conversation_id": 9001, "message_id": 9005, "no_answer": false, "latency_ms": 10}\n\n';
                controller.enqueue(encoder.encode(part2));
                controller.close();
              }, 500);
            },
          });
          return Promise.resolve(
            new Response(stream, {
              status: 200,
              headers: { "Content-Type": "text/event-stream" },
            })
          );
        }
        return origFetch(input, init);
      };
    });
    await page.fill(".chat-input-bar input", "streaming unclosed math");
    await page.click('.chat-input-bar button[type="submit"]');
    const streamMsg = page.locator(".msg-bubble.assistant").nth(4).locator(".md-body");
    await page.waitForFunction(
      () => {
        const el = document.querySelectorAll(".msg-bubble.assistant .md-body")[4];
        return el && el.textContent && el.textContent.includes("$i = 28^");
      },
      null,
      { timeout: 5000 }
    );
    // Mid-stream: unclosed '$' must render plain without KaTeX error
    assert.equal(await streamMsg.locator(".katex").count(), 0);
    assert.equal(await streamMsg.locator(".katex-error").count(), 0);
    // Once completed: KaTeX renders and literal '$' disappears
    await page.waitForSelector('.chat-input-bar button:has-text("Send")', { timeout: 5000 });
    await streamMsg.locator(".katex").first().waitFor({ timeout: 5000 });
    assert(!(await streamMsg.innerText()).includes("$"));

    assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join(" | ")}`);
    assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join(" | ")}`);
    console.log(
      "PASS: KaTeX inline/display math, fraction+sqrt, delimiter normalization, streaming unclosed-$ guard, throwOnError=false, 360px katex-display scroll, dark mode color, 0 console errors"
    );
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
