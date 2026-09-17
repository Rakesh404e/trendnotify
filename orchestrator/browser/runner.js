/**
 * TrendNotify Autonomous Browser Automation Runner (Playwright-based)
 *
 * Receives JSON execution payload from stdin and outputs structured inspection / test results to stdout.
 * Sanitizes all output to ensure zero credential or sensitive token leakage.
 */

const { chromium } = require('playwright');
const fs = require('fs');

// Redaction patterns
const SENSITIVE_PATTERNS = [
  /sk-[a-zA-Z0-9_-]{20,}/g,
  /AKIA[0-9A-Z]{16}/g,
  /Bearer\s+[a-zA-Z0-9._-]+/gi,
  /[a-f0-9]{32,64}/gi, // tokens / hashes
];

function sanitize(text) {
  if (!text || typeof text !== 'string') return text;
  let out = text;
  for (const pat of SENSITIVE_PATTERNS) {
    out = out.replace(pat, '[REDACTED]');
  }
  return out;
}

async function run() {
  const inputChunks = [];
  for await (const chunk of process.stdin) {
    inputChunks.push(chunk);
  }
  const rawInput = Buffer.concat(inputChunks).toString('utf-8');
  let config;
  try {
    config = JSON.parse(rawInput);
  } catch (err) {
    console.log(JSON.stringify({
      status: 'failure',
      error: `Invalid JSON input: ${err.message}`,
      console_errors: [],
      network_errors: [],
    }));
    process.exit(0);
  }

  const targetUrl = config.url;
  const viewport = config.viewport || { width: 1440, height: 900 };
  const timeoutMs = Math.min(config.timeout_ms || 25000, 30000);
  const maxActions = Math.min(config.max_actions || 25, 30);
  const screenshotPath = config.screenshot_path || null;
  const steps = config.steps || [];

  const consoleErrors = [];
  const networkErrors = [];
  const stepResults = [];
  const startTime = Date.now();

  let browser = null;
  try {
    browser = await chromium.launch({
      headless: true,
      args: [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-gpu',
      ],
    });

    const context = await browser.newContext({
      viewport: viewport,
      userAgent: 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 (TrendNotify-BrowserQA/1.0)',
    });

    const page = await context.newPage();
    page.setDefaultTimeout(timeoutMs);

    // Console listeners
    page.on('console', msg => {
      const type = msg.type();
      if (type === 'error') {
        consoleErrors.push(sanitize(msg.text()));
      }
    });

    page.on('pageerror', err => {
      consoleErrors.push(sanitize(`Uncaught exception: ${err.message}`));
    });

    // Network error listeners
    page.on('requestfailed', req => {
      networkErrors.push({
        url: sanitize(req.url()),
        failure: sanitize(req.failure() ? req.failure().errorText : 'Unknown failure'),
        method: req.method(),
      });
    });

    page.on('response', resp => {
      if (resp.status() >= 400) {
        networkErrors.push({
          url: sanitize(resp.url()),
          status: resp.status(),
          statusText: resp.statusText(),
        });
      }
    });

    // Navigate to target
    const navResp = await page.goto(targetUrl, {
      waitUntil: 'networkidle',
      timeout: timeoutMs,
    });

    const httpStatus = navResp ? navResp.status() : 200;
    const pageTitle = await page.title();

    // Visual layout & overflow detection
    const layoutInfo = await page.evaluate(() => {
      const doc = document.documentElement;
      const body = document.body;
      const scrollWidth = Math.max(doc.scrollWidth, body.scrollWidth);
      const clientWidth = doc.clientWidth;
      const hasHorizontalOverflow = scrollWidth > clientWidth + 2; // small epsilon
      return {
        has_horizontal_overflow: hasHorizontalOverflow,
        scroll_width: scrollWidth,
        client_width: clientWidth,
      };
    });

    // DOM Summary
    const domSummary = await page.evaluate(() => {
      return {
        buttons_count: document.querySelectorAll('button, [role="button"]').length,
        inputs_count: document.querySelectorAll('input, textarea, select').length,
        modals_count: document.querySelectorAll('[role="dialog"], .modal, [id*="modal"]').length,
        links_count: document.querySelectorAll('a[href]').length,
        images_count: document.querySelectorAll('img').length,
      };
    });

    // Execute optional interaction steps up to maxActions
    let actionCount = 0;
    for (const step of steps.slice(0, maxActions)) {
      actionCount++;
      const stepStart = Date.now();
      let stepSuccess = false;
      let stepDetail = '';

      try {
        if (step.type === 'click' && step.selector) {
          await page.click(step.selector, { timeout: 4000 });
          stepSuccess = true;
          stepDetail = `Clicked ${step.selector}`;
        } else if (step.type === 'type' && step.selector && step.text !== undefined) {
          await page.fill(step.selector, step.text, { timeout: 4000 });
          stepSuccess = true;
          stepDetail = `Filled ${step.selector}`;
        } else if (step.type === 'wait' && step.ms) {
          await page.waitForTimeout(Math.min(step.ms, 5000));
          stepSuccess = true;
          stepDetail = `Waited ${step.ms}ms`;
        } else if (step.type === 'check_text' && step.text) {
          const content = await page.content();
          stepSuccess = content.toLowerCase().includes(step.text.toLowerCase());
          stepDetail = stepSuccess ? `Text '${step.text}' found` : `Text '${step.text}' not found`;
        } else if (step.type === 'assert_visible' && step.selector) {
          stepSuccess = await page.locator(step.selector).first().isVisible();
          stepDetail = stepSuccess ? `${step.selector} is visible` : `${step.selector} not visible`;
        }
      } catch (stepErr) {
        stepSuccess = false;
        stepDetail = `Error: ${sanitize(stepErr.message)}`;
      }

      stepResults.push({
        type: step.type,
        selector: step.selector || null,
        success: stepSuccess,
        detail: stepDetail,
        duration_ms: Date.now() - stepStart,
      });
    }

    // Capture screenshot if requested
    let screenshotSaved = false;
    if (screenshotPath) {
      try {
        await page.screenshot({ path: screenshotPath, fullPage: false });
        screenshotSaved = true;
      } catch (scErr) {
        consoleErrors.push(`Screenshot failed: ${scErr.message}`);
      }
    }

    await browser.close();
    browser = null;

    const result = {
      status: 'success',
      http_status: httpStatus,
      title: sanitize(pageTitle),
      url: targetUrl,
      duration_ms: Date.now() - startTime,
      viewport: viewport,
      has_horizontal_overflow: layoutInfo.has_horizontal_overflow,
      scroll_width: layoutInfo.scroll_width,
      client_width: layoutInfo.client_width,
      dom_summary: domSummary,
      step_results: stepResults,
      console_errors: consoleErrors,
      network_errors: networkErrors,
      screenshot_saved: screenshotSaved,
      error: null,
    };

    console.log(JSON.stringify(result));
  } catch (fatalErr) {
    if (browser) {
      try { await browser.close(); } catch (_) {}
    }
    console.log(JSON.stringify({
      status: 'failure',
      http_status: 0,
      title: '',
      url: targetUrl,
      duration_ms: Date.now() - startTime,
      viewport: viewport,
      has_horizontal_overflow: false,
      dom_summary: {},
      step_results: stepResults,
      console_errors: consoleErrors,
      network_errors: networkErrors,
      screenshot_saved: false,
      error: sanitize(fatalErr.message),
    }));
  }
}

run();
