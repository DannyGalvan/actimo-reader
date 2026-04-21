"""
news.py — Navigate to the Noticias section and read unread articles.

Flow:
  1. Open a new page in the authenticated context.
  2. Go to the main app URL and navigate to Noticias via sidebar.
  3. Check the engagement percentage from the Insights page.
  4. If already at 100% → done, exit.
  5. If < 100% → navigate to unread list, open each article, scroll to bottom,
      go back, repeat until the unread list is empty.
"""

import asyncio
from playwright.async_api import BrowserContext, Page

from bot.logger import get_logger

logger = get_logger("news")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def check_and_read_news(ctx: BrowserContext, config: dict) -> dict:
    """
    Returns a summary dict:
      { "already_complete": bool, "articles_read": int, "errors": int }
    """
    page = await ctx.new_page()
    result = {"already_complete": False, "articles_read": 0, "errors": 0}

    try:
        base_url = config["actimo_url"].rstrip("/")
        delay_ms = config.get("read_delay_ms", 2500)

        await page.goto(base_url, timeout=30_000)
        
        # Use domcontentloaded instead of networkidle since Angular apps have
        # long-running background requests that may never fully settle
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=8_000)
        except Exception as e:
            logger.warning(f"Page load timeout (continuing anyway): {e}")
        
        await asyncio.sleep(1.0)  # Extra buffer for Angular rendering

        # ── Navigate to Noticias via sidebar ────────────────────────────────
        logger.info("Navigating to Noticias section…")
        await _go_to_noticias(page, base_url)
        
        # Extra wait to ensure Insights page loads (where tabs appear)
        await asyncio.sleep(2.0)

        # ── Check engagement % ───────────────────────────────────────────────
        pct = await _get_news_engagement(page)
        logger.info(f"Current Noticias engagement: {pct}%")

        if pct >= 100:
            logger.info("Already at 100% — nothing to do.")
            result["already_complete"] = True
            return result

        # ── Read all pending articles ────────────────────────────────────────
        articles_read, errors = await _read_all_notifications(page, base_url, delay_ms)
        result["articles_read"] = articles_read
        result["errors"] = errors

        # ── Final check ──────────────────────────────────────────────────────
        final_pct = await _get_news_engagement(page)
        logger.info(f"Final engagement after reading: {final_pct}%")

    except Exception as exc:
        logger.error(f"Unexpected error in check_and_read_news: {exc}", exc_info=True)
        result["errors"] += 1
    finally:
        await page.close()

    return result


# ---------------------------------------------------------------------------
# Navigation helpers
# ---------------------------------------------------------------------------

async def _go_to_noticias(page: Page, base_url: str) -> None:
    """Open Noticias engagement using the Insights tab card (not sidebar)."""
    try:
        # The Noticias insights tab only renders once Angular has loaded the profile
        # section — it does NOT exist on the initial landing page.
        # Strategy 1: wait up to 10s for the tab to appear after page load.
        noticias_locator = page.locator(
            "a[ao-tab]:has(ao-insights-title:has-text('Noticias'))"
        ).first

        href: str | None = None
        try:
            await noticias_locator.wait_for(state="attached", timeout=10_000)
            href = await noticias_locator.get_attribute("href")
            logger.debug(f"Found Noticias insights tab (href={href}), navigating…")
        except Exception:
            logger.debug("Noticias insights tab not found after wait — trying DOM href scan")

        # Strategy 2: extract the engagement href directly from the DOM via JS.
        # Matches any <a ao-tab> whose ao-insights-title text includes 'Noticias'.
        if not href:
            href = await page.evaluate("""
                () => {
                    const tabs = Array.from(document.querySelectorAll('a[ao-tab]'));
                    for (const tab of tabs) {
                        const title = tab.querySelector('ao-insights-title');
                        if (title && title.textContent.trim().toLowerCase().includes('noticias')) {
                            return tab.getAttribute('href');
                        }
                    }
                    return null;
                }
            """)
            if href:
                logger.debug(f"Found Noticias href via DOM scan: {href}")

        # Strategy 3: generic /engagement tab as last resort (still better than crash).
        if not href:
            generic_tab = page.locator("a[ao-tab][href*='/engagement']").first
            if await generic_tab.count() > 0:
                href = await generic_tab.get_attribute("href")
                logger.debug(f"Using generic engagement tab href: {href}")

        if not href:
            raise RuntimeError("Noticias insights tab not found")

        # Normalize href: the real URL uses /insights/engagement but some DOM links
        # may expose /engagement only — ensure the canonical path is used.
        if "/engagement" in href and "/insights/engagement" not in href:
            href = href.replace("/engagement", "/insights/engagement")

        # Navigate directly — avoids intercept/overlay issues with click().
        full_href = href if href.startswith("http") else base_url.split("/c/")[0] + href
        await page.goto(full_href, timeout=20_000)
        
        # Wait for navigation with lenient timeout
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=8_000)
        except Exception:
            logger.debug("Page load timeout in _go_to_noticias (continuing)")
        
        # Ensure we actually enter the Insights page for Noticias.
        # In some sessions sidebar click lands on a generic home/content page first.
        gauge = page.locator("ao-gauge, .ao-gauge__detail").first
        if await gauge.count() == 0:
            try:
                insights_news_link = page.locator(
                    "a[href*='/insights/engagement']:has-text('Noticias'), a[href*='/profile/'][href*='/engagement']:has-text('Noticias')"
                ).first
                if await insights_news_link.count() > 0:
                    logger.debug("Opening Noticias insights link explicitly...")
                    await insights_news_link.click(timeout=8_000)
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=8_000)
                    except Exception:
                        pass
            except Exception:
                pass

        try:
            await gauge.wait_for(timeout=6_000)
            logger.debug("Engagement gauge found - we're on the insights page")
        except Exception as e:
            logger.warning(f"Could not find engagement gauge: {e}")
        
        await asyncio.sleep(1.5)
        logger.info("Navigated to Noticias insights section")
    except Exception as e:
        logger.error(f"Failed to navigate to Noticias: {e}")


async def _go_to_insights(page: Page, base_url: str) -> None:
    """Navigate to the Insights > engagement page for Noticias."""
    # The URL pattern seen in the screenshots:
    # disresa.actimo.com/c/{code}/profile/{id}/insights/engagement
    # We reach it by clicking the progress circle on the main page.
    try:
        # Look for the percentage indicator at top of main content
        progress_link = page.locator("a[href*='insights'], [class*='insight']").first
        await progress_link.wait_for(timeout=5_000)
        await progress_link.click()
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=8_000)
        except Exception:
            pass
    except Exception:
        logger.debug("No insights link found — using Noticias direct click.")


# ---------------------------------------------------------------------------
# Engagement percentage
# ---------------------------------------------------------------------------

def _parse_pct(text: str) -> float | None:
    """Extract a float percentage from a text that may contain &nbsp; or \\xa0."""
    import re as _re
    cleaned = text.replace("&nbsp;", " ").replace("\xa0", " ").replace("%", "").strip()
    m = _re.search(r"(\d+(?:[.,]\d+)?)", cleaned)
    if m:
        return float(m.group(1).replace(",", "."))
    return None


async def _get_news_engagement(page: Page) -> float:
    """
    Return the Noticias engagement percentage (0-100).
    Tries multiple strategies to find the value.
    """
    # Strategy 0 (most reliable): extract via JS directly from the gauge DOM.
    # ao-gauge__label contains ao-animated-number with text like "100\xa0%"
    try:
        value = await page.evaluate("""
            () => {
                // Primary: gauge label (Insights/engagement page)
                const gaugeLabel = document.querySelector(
                    '.ao-gauge__detail .ao-gauge__label ao-animated-number, ao-gauge ao-animated-number'
                );
                if (gaugeLabel) {
                    const raw = (gaugeLabel.textContent || '').replace(/\\u00a0/g, ' ').replace(/%/g, '').trim();
                    const num = parseFloat(raw);
                    if (!isNaN(num)) return num;
                }
                // Secondary: insights tab card for Noticias
                const tabs = Array.from(document.querySelectorAll('a[ao-tab]'));
                for (const tab of tabs) {
                    const title = tab.querySelector('ao-insights-title');
                    if (title && title.textContent.toLowerCase().includes('noticias')) {
                        const num_el = tab.querySelector('ao-animated-number');
                        if (num_el) {
                            const raw = (num_el.textContent || '').replace(/\\u00a0/g, ' ').replace(/%/g, '').trim();
                            const num = parseFloat(raw);
                            if (!isNaN(num)) return num;
                        }
                    }
                }
                return null;
            }
        """)
        if value is not None:
            logger.info(f"Found engagement % via JS eval: {value}%")
            return float(value)
    except Exception as e:
        logger.debug(f"JS eval percentage extraction failed: {e}")

    # Strategy 1: Playwright locator on gauge label (waits for element).
    try:
        pct_node = page.locator(
            ".ao-gauge__detail .ao-gauge__label ao-animated-number, ao-gauge ao-animated-number"
        ).first
        await pct_node.wait_for(timeout=5_000)
        text = await pct_node.inner_text(timeout=3_000)
        value = _parse_pct(text)
        if value is not None:
            logger.info(f"Found engagement % in gauge label: {value}%")
            return value
    except Exception as e:
        logger.debug(f"Gauge label extraction failed: {e}")

    # Strategy 2: Any ao-animated-number on the page that contains a % nearby.
    try:
        all_nums = page.locator("ao-animated-number")
        count = await all_nums.count()
        for i in range(count):
            try:
                el = all_nums.nth(i)
                text = await el.inner_text(timeout=1_000)
                value = _parse_pct(text)
                if value is not None and 0 <= value <= 100:
                    # Check parent contains "%" to confirm it's a percentage
                    parent_text = await el.locator("xpath=..").inner_text(timeout=1_000)
                    if "%" in parent_text:
                        logger.info(f"Found engagement % in ao-animated-number[{i}]: {value}%")
                        return value
            except Exception:
                continue
    except Exception as e:
        logger.debug(f"ao-animated-number scan failed: {e}")

    # Strategy 3: Scan raw HTML for the gauge value.
    try:
        import re
        content = await page.content()
        # Matches: ao-gauge__label...>100&nbsp;%< or >100 %<
        match = re.search(
            r'ao-gauge__label[^>]*>.*?<ao-animated-number[^>]*>([\d\s\xa0&;nbsp]+%?)</ao-animated-number',
            content, re.DOTALL
        )
        if match:
            value = _parse_pct(match.group(1))
            if value is not None:
                logger.info(f"Found engagement % in raw HTML gauge: {value}%")
                return value
    except Exception as e:
        logger.debug(f"HTML gauge scan failed: {e}")

    logger.warning("Could not determine engagement %. Returning 0%.")
    return 0.0


# ---------------------------------------------------------------------------
# Read all pending articles
# ---------------------------------------------------------------------------

async def _read_all_pending(page: Page, base_url: str, delay_ms: int) -> tuple[int, int]:
    """Backward-compatible wrapper for the news reading flow."""
    return await _read_all_notifications(page, base_url, delay_ms)


async def _read_all_notifications(page: Page, base_url: str, delay_ms: int) -> tuple[int, int]:
    """
    Find and read only unread news articles.
    Returns (articles_read, errors).
    """
    articles_read = 0
    errors = 0

    tab_label = "Sin leer"
    logger.info(f"Processing '{tab_label}' tab…")
    await _navigate_to_news_tab(page, tab_label)

    max_iterations = 100  # safety cap
    for _ in range(max_iterations):
        targets = await _collect_article_targets(page)
        if not targets:
            logger.info(f"No more articles found in '{tab_label}'.")
            break

        logger.info(f"Found {len(targets)} article(s) in '{tab_label}'.")

        # Process one item at a time and then refresh the list.
        # This avoids stale nth() indexes after navigation/back.
        target = targets[0]
        try:
            await _open_article_target(page, target, delay_ms)
            articles_read += 1
            logger.info(f"  ✓ Opened article ({articles_read} total)")
        except Exception as exc:
            errors += 1
            logger.error(f"  ✗ Error opening article: {exc}")

        await _navigate_to_news_tab(page, tab_label)
        await asyncio.sleep(0.5)

        has_more = await _has_more_articles(page)
        if not has_more:
            break

    return articles_read, errors


async def _navigate_to_news_tab(page: Page, tab_label: str) -> None:
    """Go to the requested tab inside Insights > Noticias."""
    try:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=5_000)
        except Exception:
            pass

        candidates = [
            page.locator("a[ao-tab]", has_text=tab_label).first,
            page.get_by_role("tab", name=tab_label).first,
            page.locator(f"a[ao-tab]:has-text('{tab_label}')").first,
            page.get_by_text(tab_label, exact=True).locator("xpath=ancestor::a[@ao-tab][1]").first,
        ]

        tab = None
        for candidate in candidates:
            try:
                if await candidate.count() > 0:
                    tab = candidate
                    break
            except Exception:
                continue

        if tab is None:
            raise RuntimeError(f"Tab '{tab_label}' not found")

        try:
            await tab.scroll_into_view_if_needed(timeout=2_000)
        except Exception:
            pass

        await tab.wait_for(state="attached", timeout=6_000)
        logger.debug(f"Found '{tab_label}' tab")

        is_active = await tab.get_attribute("class") or ""
        if "active" not in is_active.lower():
            logger.debug(f"'{tab_label}' not active, clicking...")
            await tab.click()
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5_000)
            except Exception:
                pass
            await asyncio.sleep(0.8)
        else:
            logger.debug(f"'{tab_label}' tab already active")
        return
    except Exception as e:
        logger.error(f"Failed to navigate to '{tab_label}' tab: {e}")

    # Fallback: tab label is rendered inside .ao-tab__content > span.
    try:
        clicked = await page.evaluate(
            """
            (label) => {
              const wanted = (label || '').toLowerCase().trim();
              const spans = Array.from(document.querySelectorAll('.ao-tab__content span'));
              for (const span of spans) {
                const text = (span.textContent || '').toLowerCase().replace(/\s+/g, ' ').trim();
                if (!text || text !== wanted) {
                  continue;
                }
                const anchor = span.closest('a[ao-tab], [role="tab"]');
                const target = anchor || span;
                target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
                return true;
              }
              return false;
            }
            """,
            tab_label,
        )
        if clicked:
            logger.debug(f"Fallback tab click succeeded for '{tab_label}'")
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5_000)
            except Exception:
                pass
            await asyncio.sleep(0.8)
        else:
            logger.error(f"Fallback tab click did not find '{tab_label}'")
    except Exception as js_exc:
        logger.debug(f"Fallback tab click failed for '{tab_label}': {js_exc}")


async def _collect_article_targets(page: Page) -> list[dict]:
    """Return clickable article targets currently visible."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=5_000)
    except Exception:
        pass

    targets: list[dict] = []

    selectors = [
        "ao-messagelist-item article",
        "ao-messagelist-item .ao-messagelist-item__link",
        "ao-messagelist-item [role='button']",
        "ao-module-grid-ui .ao-module-grid__cell-content--pointer",
        "ao-generic-list-item a",
        "ao-generic-list-item [role='button']",
        "ao-module-messagelist-ui a",
        "ao-module-messagelist-ui [role='button']",
        "[data-viewer-module-id] a",
        "[data-viewer-module-id] [role='button']",
        "a[href*='/message/']",
        "a[href*='/news/']",
        "a[href*='/article/']",
        "[role='listitem'] a",
    ]

    for sel in selectors:
        try:
            elements = page.locator(sel)
            count = await elements.count()
            if count == 0:
                continue

            logger.debug(f"Found {count} elements with selector: {sel}")
            for index in range(count):
                try:
                    element = elements.nth(index)
                    text = (await element.inner_text(timeout=1_500)).strip()
                    href = await element.get_attribute("href")
                    if not text or text in {"Sin leer", "Leídos", "Noticias", "Mostrar todo"}:
                        continue
                    targets.append({"text": text, "href": href, "selector": sel, "index": index})
                except Exception:
                    pass

            if targets:
                logger.info(f"Collected {len(targets)} article target(s) using selector: {sel}")
                break
        except Exception as exc:
            logger.debug(f"Selector failed ({sel}): {exc}")

    if not targets:
        try:
            logger.debug("Using DOM scan to find article targets...")
            all_targets = await page.evaluate("""
                () => {
                  const items = [];

                  const push = (element, kind) => {
                    const text = (element.innerText || '').trim();
                    if (!text || ['Sin leer', 'Leídos', 'Noticias', 'Mostrar todo'].includes(text)) {
                      return;
                    }
                    items.push({ href: element.href || null, text, selector: kind });
                  };

                  document.querySelectorAll('ao-messagelist-item article, ao-messagelist-item .ao-messagelist-item__link, ao-module-grid-ui .ao-module-grid__cell-content--pointer').forEach((element) => {
                    push(element, element.matches('ao-module-grid-ui .ao-module-grid__cell-content--pointer') ? 'grid-card' : 'message-card');
                  });

                  return items.filter((item, idx, arr) => {
                    if (item.href) {
                      return arr.findIndex((entry) => entry.href === item.href) === idx;
                    }
                    return arr.findIndex((entry) => entry.text === item.text && entry.selector === item.selector) === idx;
                  });
                }
            """)
            targets = list(all_targets) if all_targets else []
            if targets:
                logger.info(f"DOM scan found {len(targets)} article target(s)")
        except Exception as exc:
            logger.debug(f"DOM scan failed: {exc}")

    if not targets:
        logger.info("No unread articles found")

    return targets


async def _open_article_target(page: Page, target: dict, delay_ms: int) -> None:
    """Open an article target whether it is a link or a clickable card."""
    href = target.get("href")
    if href:
        await _read_article(page, href, delay_ms)
        return

    selector = target.get("selector")
    index = target.get("index")
    if selector is None or index is None:
        raise ValueError("Invalid article target: missing selector/index")

    element = page.locator(selector).nth(index)
    label = target.get("text") or selector
    logger.debug(f"Clicking article card: {label}")
    origin_url = page.url
    await element.scroll_into_view_if_needed(timeout=3_000)
    await element.click(timeout=10_000, force=True)

    try:
        await page.wait_for_load_state("domcontentloaded", timeout=8_000)
    except Exception:
        pass

    await asyncio.sleep(delay_ms / 1000)
    await _scroll_to_bottom(page)
    await asyncio.sleep(1.0)

    # Return to list view if click opened a detail page.
    if page.url != origin_url:
        try:
            await page.go_back(timeout=15_000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=8_000)
            except Exception:
                pass
        except Exception as e:
            logger.debug(f"Could not go back after article click: {e}")


async def _read_article(page: Page, href: str, delay_ms: int) -> None:
    """
    Open an article, scroll to the bottom to register it as read, then go back.
    """
    # Ensure absolute URL
    if href.startswith("/"):
        base = page.url.split("/c/")[0]
        href = base + href

    origin_url = page.url
    logger.debug(f"Opening article: {href}")
    await page.goto(href, timeout=20_000)
    
    # Use domcontentloaded instead of networkidle
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=8_000)
    except Exception as e:
        logger.warning(f"Article page load timeout (continuing): {e}")

    # Allow content to fully render
    await asyncio.sleep(delay_ms / 1000)

    # Scroll through the article to register as read
    await _scroll_to_bottom(page)

    # Extra wait to ensure the read event is registered
    await asyncio.sleep(1.0)

    # Return to previous list page.
    try:
        if page.url != origin_url:
            await page.go_back(timeout=15_000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=8_000)
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"Could not go back after href article: {e}")


async def _scroll_to_bottom(page: Page) -> None:
    """Smoothly scroll to the bottom of the article."""
    try:
        await page.evaluate("""
            () => new Promise(resolve => {
                const totalHeight = document.body.scrollHeight;
                const step = Math.max(200, totalHeight / 15);
                let scrolled = 0;
                const timer = setInterval(() => {
                    window.scrollBy(0, step);
                    scrolled += step;
                    if (scrolled >= totalHeight) {
                        clearInterval(timer);
                        resolve();
                    }
                }, 200);
            })
        """)
        await asyncio.sleep(0.5)
    except Exception as exc:
        logger.debug(f"Scroll error (non-fatal): {exc}")


async def _has_more_articles(page: Page) -> bool:
    """Check if there are more articles to process in the current tab."""
    try:
        # "Nada que ver aquí" means empty list
        empty = page.locator("text=Nada que ver aquí")
        if await empty.count() > 0:
            return False
        empty_list = page.locator("text=No tiene mensajes sin leer")
        if await empty_list.count() > 0:
            return False
        # Check if there are still article targets
        targets = await _collect_article_targets(page)
        return len(targets) > 0
    except Exception:
        return False
