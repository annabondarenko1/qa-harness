"""Live check of the guest cart. Run with python tests/test_ui_opencode.py."""

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

CATALOG = "https://demo.yupe.ru/store/smartfony"
HOST = urlsplit(CATALOG).netloc
ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evidence" / "ui-opencode.json"
CARDS = "article.product-vertical"
ADD = ".quick-add-product-to-cart"
HEADER = ".header-cart__icon a"
ROWS = ".cart-list__item"
ACTIONS = (("A+", "A", 1), ("B+", "B", 1), ("A−", "A", -1), ("B−", "B", -1))
ACTION_MS = 5_000
SETTLE_S = 7
QUIET_S = 0.6
NAVIGATING = object()

# Read all fields in one browser turn; hidden values are not valid observations.
DOM = r"""(mode) => {
    const visible = el => !!el && el.getClientRects().length > 0 &&
        !!(el.getBoundingClientRect().width && el.getBoundingClientRect().height) &&
        getComputedStyle(el).visibility === 'visible';
    const text = el => visible(el) ?
        ((el.matches('input, select, textarea') ? el.value : el.innerText) || '').trim() : null;
    const read = (root, selector) => {
        const nodes = [...root.querySelectorAll(selector)].filter(visible);
        return nodes.length === 1 ? text(nodes[0]) : null;
    };
    const identity = (root, control) => {
        const ids = [...new Set([root, control, ...root.querySelectorAll('[data-product-id]')]
            .filter(Boolean).map(el => el.getAttribute('data-product-id')).filter(Boolean))];
        const links = [...root.querySelectorAll('a[href]')].filter(a => {
            const url = new URL(a.href, location.href);
            return visible(a) && url.origin === location.origin &&
                url.pathname !== location.pathname && !a.matches('.quick-add-product-to-cart');
        }).map(a => ({path: new URL(a.href).pathname.replace(/\/$/, ''), title: text(a)}));
        const heading = [...root.querySelectorAll('h2, h3, h4, .product-vertical__title, ' +
            '.cart-list__item-title, .cart-list__title')].map(text).find(Boolean);
        return {id: ids.length === 1 ? ids[0] : null, links, title: heading || null};
    };
    if (mode === 'cards') {
        return [...document.querySelectorAll('article.product-vertical')].flatMap((card, index) => {
            const buttons = card.querySelectorAll('.quick-add-product-to-cart');
            if (!visible(card) || buttons.length !== 1) return [];
            const button = buttons[0];
            if (button.matches(':disabled, [aria-disabled="true"], .disabled')) return [];
            const info = identity(card, button);
            info.id ||= button.getAttribute('data-id');
            return [{index, ...info}];
        });
    }
    const icons = [...document.querySelectorAll('.header-cart__icon a')].filter(visible);
    const icon = icons.length === 1 ? icons[0] : null;
    const headerRoot = icon?.closest('.header-cart__icon');
    const header = headerRoot ? (read(headerRoot,
        '[data-cart-count], .header-cart__count, .header-cart__counter, .js-cart__count, .cart-count, .badge') ||
        [text(icon), text(headerRoot)].find(value => /\d/.test(value || '')) || null) : null;
    if (mode === 'header') return header;
    return {
        document: window.__starUiDocument || null,
        header,
        subtotal: read(document, '.js-cart__subtotal'),
        total_count: read(document, '#cart-total-product-count'),
        rows: [...document.querySelectorAll('.cart-list__item')].map((row, index) => ({
            index, visible: visible(row), ...identity(row),
            quantity: read(row, '.position-count'),
            unit_price: read(row, '.position-price'),
            line_total: read(row, '.position-sum-price'),
        })),
    };
}"""


class Blocked(Exception):
    def __init__(self, kind, field, reason):
        super().__init__(reason)
        self.details = {"kind": kind, "field": field, "reason": reason}


def now():
    return datetime.now(timezone.utc).isoformat()


class Traffic:
    """Only top-frame navigations and application requests to the demo host."""

    def __init__(self, page):
        self.page = page
        self.pending = set()
        self.failures = []
        self.changed = monotonic()
        self.started = 0
        page.on("request", self.start)
        page.on("requestfinished", self.finish)
        page.on("requestfailed", self.fail)
        page.on("response", self.response)

    def start(self, req):
        if urlsplit(req.url).netloc != HOST:
            return
        if req.resource_type in {"xhr", "fetch"} or (
            req.is_navigation_request() and req.frame == self.page.main_frame
        ):
            self.started += 1
            self.pending.add(req)
            self.changed = monotonic()

    def finish(self, req):
        if req in self.pending:
            self.pending.remove(req)
            self.changed = monotonic()

    def fail(self, req):
        if req in self.pending:
            self.failures.append(f"Не завершился запрос типа {req.resource_type}")
        self.finish(req)

    def response(self, response):
        if response.request in self.pending and response.status >= 400:
            self.failures.append(f"HTTP {response.status} ({response.request.resource_type})")

    def check(self):
        if self.failures:
            raise Blocked("network", "traffic", "; ".join(self.failures))


def number(raw, money=False):
    if not raw:
        return None
    pattern = r"[−-]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?"
    tokens = re.findall(pattern, raw)
    if len(tokens) != 1:
        return None
    value = Decimal(re.sub(r"\s", "", tokens[0]).replace(",", ".").replace("−", "-"))
    if money:
        return value
    return int(value) if value == value.to_integral_value() else None


def normalize(text):
    return " ".join((text or "").casefold().split())


def product_from_card(card):
    heading = normalize(card["title"])
    link = next((item for item in card["links"] if heading and normalize(item["title"]) == heading), None)
    if not link:
        titled = [item for item in card["links"] if normalize(item["title"])]
        if len({item["path"] for item in titled}) == 1:
            link = titled[0]
    if not link and len({item["path"] for item in card["links"]}) == 1:
        link = card["links"][0]
    title = card["title"] or (link and link["title"])
    if not title or not (card["id"] or link):
        return None
    return {"title": title, "id": card["id"], "path": link["path"] if link else None}


def matches(product, row):
    if not row["visible"]:
        return False
    if product["id"] and row["id"]:
        return product["id"] == row["id"]
    return any(product["path"] == link["path"] for link in row["links"]) or (
        normalize(product["title"]) in {normalize(row["title"]), *(
            normalize(link["title"]) for link in row["links"]
        )}
    )


def decode(raw, products):
    actual = {"visible_rows": sum(row["visible"] for row in raw["rows"])}
    issues, bindings = [], {}

    def read(field, value, money=False):
        actual[field] = number(value, money)
        if actual[field] is None:
            issues.append({"kind": "locator", "field": field,
                           "reason": "Нет одного видимого и однозначного числового значения"})

    for label, product in products.items():
        rows = [row for row in raw["rows"] if matches(product, row)]
        actual[f"{label}.rows"] = len(rows)
        row = rows[0] if len(rows) == 1 else None
        if row:
            bindings[label] = row
        for field in ("quantity", "unit_price", "line_total"):
            if row:
                read(f"{label}.{field}", row[field], field != "quantity")
            else:
                actual[f"{label}.{field}"] = None
    if len(bindings) == 2 and bindings["A"]["index"] == bindings["B"]["index"]:
        issues.append({"kind": "locator", "field": "rows", "reason": "A и B совпали с одной строкой"})
        bindings.clear()
    read("subtotal", raw["subtotal"], True)
    read("header_count", raw["header"])
    read("total_count", raw["total_count"])
    return actual, issues, bindings


def settle(page, traffic, sample, ready, *, required=False):
    """Allow delayed UI updates, then require a quiet network and stable sample."""
    deadline = monotonic() + SETTLE_S
    last, stable_since = None, monotonic()
    while True:
        traffic.check()
        current = sample()
        timestamp = monotonic()
        if current != last:
            last, stable_since = current, timestamp
        quiet = not traffic.pending and timestamp - traffic.changed >= QUIET_S
        stable = timestamp - stable_since >= QUIET_S
        if current is not NAVIGATING and quiet and stable and ready(current):
            return current
        if timestamp >= deadline:
            if traffic.pending:
                raise Blocked("network", "traffic", "Запрос не завершился за отведённое время")
            if current is NAVIGATING or not (quiet and stable):
                raise Blocked("synchronization", "ui", "Интерфейс не стабилизировался")
            if required:
                raise Blocked("setup", "cart_add", "Нет наблюдаемого подтверждения добавления")
            return current
        # A polling interval, not a fixed wait for an update. Pumps Playwright events.
        page.wait_for_timeout(100)


def expected_state(prices, quantities):
    result = {"visible_rows": 2, "document_reloaded": False}
    totals = []
    for label, price in prices.items():
        qty = quantities[label]
        line_total = None if price is None else qty * price
        result.update({f"{label}.rows": 1, f"{label}.quantity": qty,
                       f"{label}.unit_price": price, f"{label}.line_total": line_total})
        totals.append(line_total)
    subtotal = None if None in totals else sum(totals, Decimal(0))
    result.update(subtotal=subtotal, header_count=sum(quantities.values()),
                  total_count=sum(quantities.values()))
    return result


def observation(report, step, expected, actual, issues):
    differences = [
        {"field": field, "expected": value, "actual": actual[field]}
        for field, value in expected.items()
        if value is not None and actual[field] is not None and actual[field] != value
    ]
    path = f"evidence/ui-opencode.json#/observations/{len(report['observations'])}"
    report["observations"].append({"step": step, "time_utc": now(), "snapshot": path, "expected": expected,
                                   "actual": actual, "differences": differences, "issues": issues})
    report["last_observed_step"] = step


def run(page, report, playwright_error):
    traffic = Traffic(page)
    products = report["products"]

    def action(field, callback):
        traffic.check()
        try:
            return callback()
        except playwright_error:
            traffic.check()
            if traffic.pending:
                raise Blocked("network", field, "Действие прервано при незавершённом запросе") from None
            raise Blocked("locator", field, "Не удалось выполнить действие с видимым элементом") from None

    def sample(mode):
        if urlsplit(page.url).netloc != HOST:
            raise Blocked("navigation", mode, "Страница покинула согласованный стенд")
        try:
            return page.evaluate(DOM, mode)
        except playwright_error as exc:
            if "Execution context was destroyed" in str(exc):
                return NAVIGATING  # The settling loop will sample the new document.
            traffic.check()
            raise Blocked("execution", mode, "Не удалось прочитать интерфейс") from None

    try:
        page.goto(CATALOG, wait_until="domcontentloaded", timeout=15_000)
    except playwright_error:
        traffic.check()
        raise Blocked("navigation", "catalog", "Не удалось открыть каталог") from None
    traffic.check()
    if urlsplit(page.url).netloc != HOST:
        raise Blocked("navigation", "catalog", "Каталог покинул согласованный стенд")
    action("catalog.cards", lambda: page.locator(CARDS + ":visible").first.wait_for(timeout=ACTION_MS))
    report["last_observed_step"] = "catalog"
    for label in ("A", "B"):
        for candidate in settle(page, traffic, lambda: sample("cards"), bool):
            product = product_from_card(candidate)
            if not product or any(
                (product["id"] and product["id"] == other["id"]) or
                (product["path"] and product["path"] == other["path"]) or
                normalize(product["title"]) == normalize(other["title"])
                for other in products.values()
            ):
                continue
            card = page.locator(CARDS).nth(candidate["index"])
            button = card.locator(ADD)
            action(f"{label}.card", lambda: card.hover(timeout=ACTION_MS))
            if not button.is_visible() or not button.is_enabled():
                try:
                    button.wait_for(state="visible", timeout=1_000)
                except playwright_error:
                    traffic.check()
                    continue
                if not button.is_enabled():
                    continue
            before = number(action("header_count", lambda: page.evaluate(DOM, "header")))
            started = traffic.started
            action(f"{label}.quick_add", lambda: button.click(timeout=ACTION_MS))

            def added(raw_count):
                count = number(raw_count)
                return (count is not None and count != before) or traffic.started > started

            settle(page, traffic, lambda: sample("header"), added,
                   required=True)
            products[label] = product
            report["last_observed_step"] = f"add_{label}"
            break
        else:
            raise Blocked("locator", f"{label}.card", "Нет доступной отличимой карточки с видимой кнопкой")

    header = page.locator(HEADER + ":visible")
    href = action("header_cart", lambda: header.evaluate("el => el.href", timeout=ACTION_MS))
    if urlsplit(href).netloc != HOST or urlsplit(href).scheme != "https":
        raise Blocked("navigation", "header_cart", "Ссылка корзины ведёт за пределы стенда")
    action("header_cart", lambda: header.click(timeout=ACTION_MS))

    def cart_ready(state):
        _, issues, rows = decode(state, products)
        return len(rows) == 2 and not issues

    raw = settle(page, traffic, lambda: sample("cart"), cart_ready)
    actual, issues, bindings = decode(raw, products)
    quantities = {"A": 1, "B": 1}
    prices = {label: actual[f"{label}.unit_price"] for label in quantities}
    for label, product in products.items():
        product["initial_unit_price"] = prices[label]
        if not product["id"] and label in bindings:
            product["id"] = bindings[label]["id"]
        if not product["id"]:
            issues.append({"kind": "locator", "field": f"{label}.id",
                           "reason": "Публичный ID товара не найден; путь сохранён отдельно"})
    initial_expected = expected_state(prices, quantities)
    del initial_expected["document_reloaded"]
    observation(report, "initial", initial_expected, actual, issues)
    initial_document = raw["document"]

    for step, label, delta in ACTIONS:
        report["attempted_step"] = step
        traffic.check()
        before = settle(page, traffic, lambda: sample("cart"), lambda _: True)
        _, _, bindings = decode(before, products)
        if label not in bindings:
            raise Blocked("locator", f"{label}.row", "Строка для клика не найдена однозначно")
        row = page.locator(ROWS).nth(bindings[label]["index"])
        button = ".cart-quantity-increase" if delta > 0 else ".cart-quantity-decrease"
        action(f"{step}.button", lambda: row.locator(button).click(timeout=ACTION_MS))
        quantities[label] += delta
        expected = expected_state(prices, quantities)

        def updated(state):
            values, errors, _ = decode(state, products)
            if errors or not state["document"]:
                return False
            values["document_reloaded"] = state["document"] != initial_document
            return values == expected

        raw = settle(page, traffic, lambda: sample("cart"), updated)
        actual, issues, _ = decode(raw, products)
        if initial_document and before["document"] and raw["document"]:
            actual["document_reloaded"] = not (initial_document == before["document"] == raw["document"])
        else:
            actual["document_reloaded"] = None
            issues.append({"kind": "synchronization", "field": "document_reloaded",
                           "reason": "Маркер документа недоступен"})
        observation(report, step, expected, actual, issues)


def serialize(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value).__name__)


def main():
    report = {"started_at_utc": now(), "browser_channel": "msedge", "browser_version": None,
              "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "products": {}, "observations": [], "last_observed_step": None, "failure": None}
    try:
        from playwright.sync_api import Error as PlaywrightError, sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=False, timeout=15_000)
            report["browser_version"] = browser.version
            try:
                context = browser.new_context(locale="ru-RU", viewport={"width": 1440, "height": 960})
                try:
                    context.add_init_script("window.__starUiDocument = Math.random().toString(36);")
                    page = context.new_page()
                    page.set_default_timeout(ACTION_MS)
                    run(page, report, PlaywrightError)
                finally:
                    context.close()
            finally:
                browser.close()
    except Blocked as exc:
        report["failure"] = exc.details
    except ImportError:
        report["failure"] = {"kind": "environment", "reason": "Playwright недоступен"}
    except Exception as exc:
        # Avoid dumping Playwright call logs, URLs with query strings, or page data.
        report["failure"] = {"kind": "environment" if not report["browser_version"] else "execution",
                             "reason": type(exc).__name__}

    observations = report["observations"]
    if report["failure"] or len(observations) != 5 or any(item["issues"] for item in observations):
        code = 2
    elif any(item["differences"] for item in observations):
        code = 1
    else:
        code = 0
    report.update(finished_at_utc=now(), exit_code=code)
    try:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=serialize) + "\n",
                          encoding="utf-8")
    except OSError as exc:
        print(f"Не удалось записать {REPORT}: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"evidence/ui-opencode.json — код {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
