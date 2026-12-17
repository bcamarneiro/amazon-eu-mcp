"""amazon_eu_mcp: limits, markets, challenges and page parsing, offline.

    uvx --with beautifulsoup4 pytest -q tests/
"""
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("bs4")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import amazon_eu_mcp as am  # noqa: E402


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(am, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(am, "PROFILE", tmp_path / "x/profile")
    monkeypatch.setattr(am, "LOCK", tmp_path / "x/lock")
    monkeypatch.setattr(am, "_recent", {})  # pages read a moment ago: each test starts with none
    monkeypatch.delenv("AMAZON_MCP_DELIVERY_COUNTRY", raising=False)
    monkeypatch.delenv("AMAZON_MCP_MARKET", raising=False)


# ---- markets ----------------------------------------------------------------------------------

def test_asin_from_each_market_and_only_those():
    assert am.parse_asin("B08M25YBY3") == (None, "B08M25YBY3")
    assert am.parse_asin("https://www.amazon.es/PNY-CS1030/dp/B08M25YBY3/ref=sr_1_1?k=a") == ("es", "B08M25YBY3")
    assert am.parse_asin("amazon.es/gp/product/B08M25YBY3?th=1") == ("es", "B08M25YBY3")
    for k, (host, _) in am.MARKETS.items():
        assert am.parse_asin(f"https://{host}/x/dp/B08M25YBY3") == (k, "B08M25YBY3")
        assert am.parse_asin(f"{host.removeprefix('www.')}/gp/aw/d/B08M25YBY3") == (k, "B08M25YBY3")
        with pytest.raises(am.Refusal):
            am.parse_asin(f"https://{host}.evil.example/dp/B08M25YBY3")
    for bad in ("https://evil.example/dp/B08M25YBY3", "https://www.amazon.ca/dp/B08M25YBY3",
                "https://www.amazon.es/gp/cart/view.html", "ssd 500gb", ""):
        with pytest.raises(am.Refusal):
            am.parse_asin(bad)


@pytest.mark.parametrize("t,k", [("ES", "es"), ("de", "de"), ("amazon.co.uk", "uk"), ("co.uk", "uk"),
                                 ("com", "us"), ("www.amazon.com.be", "be"), ("se", "se")])
def test_market(t, k):
    assert am.market(t) == k


def test_default_market_comes_from_the_environment(monkeypatch):
    assert am.market(None) == "de"
    monkeypatch.setenv("AMAZON_MCP_MARKET", "fr")
    assert am.market(None) == "fr" and am.market("it") == "it"


def test_unknown_market():
    with pytest.raises(am.Refusal, match="Known: es"):
        am.market("ca")


@pytest.mark.parametrize("t,v", [("472,77 €", 472.77), ("1.234,56\xa0€", 1234.56), ("76,24€", 76.24),
                                 ("1299,00 €", 1299.0), ("15 €", 15.0),
                                 ("€406.60", 406.6), ("€1,234.56", 1234.56), ("€1,234", 1234.0), ("1.234 €", 1234.0),
                                 ("1 234,56 zł", 1234.56), ("1 234,56 kr", 1234.56), ("£12.99", 12.99),
                                 ("$1,299.00", 1299.0),
                                 ("", None), ("Envío gratis", None), (None, None)])
def test_parse_price(t, v):
    assert am.parse_price(t) == v


@pytest.mark.parametrize("t,m", [("€406.60", "EUR"), ("£12.99", "GBP"), ("1 234,56 zł", "PLN"), ("123,00 kr", "SEK"),
                                 ("$5.00", "USD"), ("EUR 5,00", "EUR"), (None, "GBP")])
def test_parse_currency(t, m):
    assert am.parse_currency(t, "GBP" if t is None else "XXX") == m


def test_stars_and_counts():
    assert am.parse_stars("4.6 out of 5 stars") == 4.6 and am.parse_stars("4,5 de 5 estrellas") == 4.5
    assert am.parse_stars("5 von 5 Sternen") == 5.0 and am.parse_stars(None) is None
    assert am.parse_count("(7,191)") == 7191 and am.parse_count("1.234 valoraciones") == 1234
    assert am.parse_count("(1.2K)") == 1200 and am.parse_count("66 ratings") == 66 and am.parse_count("") is None
    assert am.parse_count("1,5 tys.") == 1500 and am.parse_count("7,1 mil") == 7100


def test_delivery_warning_only_with_a_delivery_country(monkeypatch):
    assert am.delivery_warning("Update location") is None and am.delivery_warning(None) is None
    monkeypatch.setenv("AMAZON_MCP_DELIVERY_COUNTRY", "Spain")
    assert am.delivery_warning("Spain") is None and am.delivery_warning("Madrid 28001, spain") is None
    assert "Update location" in am.delivery_warning("Update location") and am.delivery_warning(None)


# ---- limits -----------------------------------------------------------------------------------

def test_daily_cap():
    for _ in range(am.DAILY_PAGES):
        with am.turn():
            pass
    with pytest.raises(am.Refusal, match="cap"):
        with am.turn():
            pass


def test_challenge_recorded_for_the_day():
    am.write_state(am.read_state() | {"challenge": "image, HTTP 503"})
    with pytest.raises(am.Refusal, match="turned me away"):
        with am.turn():
            pass
    assert am.read_state()["pages"] == 0


HOME = ('<html><head><title>Amazon.es: compra online</title>'
        '<link rel="canonical" href="https://www.amazon.es/"></head><body>pageType=g</body></html>')


def test_product_swapped_for_the_home_page_stops_the_day(monkeypatch):
    monkeypatch.setattr(am, "navigate", lambda url: (HOME, 200, "https://www.amazon.es/"))
    with pytest.raises(am.Refusal, match="home page"):
        am.open_page("https://www.amazon.es/dp/B09NHV3CK9")
    assert "home page" in am.read_state()["challenge"]
    with pytest.raises(am.Refusal, match="turned me away"):
        am.open_page("https://www.amazon.es/dp/B09NHV3CK9")


def test_search_with_a_root_canonical_is_not_a_redirect(monkeypatch):
    monkeypatch.setattr(am, "navigate", lambda url: (HOME, 200, url))
    assert am.open_page("https://www.amazon.es/s?k=ssd") == HOME
    assert am.read_state()["challenge"] is None


def test_parse_product_names_the_home_page_redirect():
    with pytest.raises(am.Refusal, match="home page"):
        am.parse_product(HOME, "B09NHV3CK9", "es")
    with pytest.raises(am.Refusal, match="markup"):
        am.parse_product("<html></html>", "B09NHV3CK9", "es")


def test_tomorrow_starts_again():
    am.write_state({"day": "2026-01-01", "pages": 40, "challenge": "HTTP 503"})
    s = am.read_state()
    assert (s["pages"], s["challenge"]) == (0, None)


def test_status_and_resume(capsys):
    am.write_state(am.read_state() | {"challenge": "waf, HTTP 200"})
    assert am.main(["status"]) == 0 and "waf" in capsys.readouterr().out
    assert am.main(["resume"]) == 0 and am.read_state()["challenge"] is None
    assert am.main(["nonsense"]) == 2


# ---- challenges -------------------------------------------------------------------------------

DEAD = ("<html><head><title>Page Not Found</title></head><body><!-- To discuss automated access to Amazon "
        "data please contact api-services-support@amazon.com. --><img src='/x-locale/common/kailey-kitty._TTD_.gif'>"
        "We're sorry. The Web address you entered is not a functioning page on our site.</body></html>")
SOFT = ('<form method="get" action="/errors/validateCaptcha"><input type="hidden" name="amzn" value="a">'
        '<input type="hidden" name="field-keywords" value="b"><button type="submit">Continue shopping</button></form>')
IMAGE = ('<!-- api-services-support@amazon.com --><form action="/errors/validateCaptcha">'
         '<img src="https://images-na.ssl-images-amazon.com/captcha/usvmgloq/Captcha_kwrrnqwkph.jpg">'
         '<input id="captchacharacters" name="field-keywords"><button type="submit">Continue shopping</button></form>')
BM = '<script>fetch("/", {method: "POST", body: JSON.stringify({"bm-verify": "abc", "pow": 1})})</script>'
WAF = '<script src="https://abc.token.awswaf.com/abc/challenge.js"></script>'
PAGE = '<span id="productTitle">SSD 500 GB</span>'


def test_challenge_type():
    assert am.challenge_type(DEAD, 404) is None and am.challenge_type(DEAD, 200) is None
    assert am.dead_page(DEAD, 200) and am.dead_page("", 404) and not am.dead_page(PAGE, 200)
    assert am.challenge_type(SOFT) == "continue"
    assert am.challenge_type(IMAGE, 503) == "image"
    assert am.challenge_type(BM) == "verify"
    assert am.challenge_type(WAF) == "waf"
    assert am.challenge_type("", 503) == "block" and am.challenge_type("", 429) == "block"
    assert am.challenge_type(PAGE) is None
    big = PAGE + '<script>var u="/errors/validateCaptcha";</script>' + "x" * 30_000  # a real product page
    assert am.challenge_type(big) is None


class FakePage:
    """A pretend Chrome: every action that navigates moves on to the next page."""

    def __init__(self, *pages):
        self.pages, self.done = list(pages), []

    def content(self):
        return self.pages[0]

    def _next(self, what):
        self.done.append(what)
        if len(self.pages) > 1:
            self.pages.pop(0)

    def wait_for_timeout(self, ms):
        pass

    def wait_for_load_state(self, state):
        self._next("wait")

    @contextmanager
    def expect_navigation(self, timeout):
        yield

    def click(self, sel):
        self._next("click")

    def fill(self, sel, text):
        self.done.append(("fill", text))

    def press(self, sel, key):
        self._next("enter")


def test_chrome_waits_out_the_javascript_check_and_clicks_continue():
    assert am.pass_challenge(FakePage(BM, PAGE), 200) == (PAGE, 200)
    pg = FakePage(SOFT, PAGE)
    assert am.pass_challenge(pg, 200) == (PAGE, 200) and pg.done == ["click"]


@pytest.mark.parametrize("html,code,kind", [(IMAGE, 503, "image"), (IMAGE, 200, "image"), (WAF, 200, "waf"),
                                            ("", 503, "block"), ("", 429, "block")])
def test_anything_else_stops_the_day_without_touching_the_page(html, code, kind):
    pg = FakePage(html, PAGE)
    with pytest.raises(am.Refusal, match="robot"):
        am.pass_challenge(pg, code)
    assert pg.done == [] and am.read_state()["challenge"].startswith(kind)
    with pytest.raises(am.Refusal):
        with am.turn():
            pass


def test_a_soft_form_that_keeps_coming_back_stops_after_three_tries():
    pg = FakePage(SOFT, SOFT, SOFT, SOFT)
    with pytest.raises(am.Refusal):
        am.pass_challenge(pg, 200)
    assert pg.done == ["click"] * 3 and am.read_state()["challenge"].startswith("continue")


# ---- reading pages ----------------------------------------------------------------------------

CARD = """<div data-component-type="s-search-result" data-asin="{a}">{extra}
<div data-cy="title-recipe"><div><h2><span>BRAND</span></h2></div><a href="/x"><h2><span>{n}</span></h2></a></div>
<div data-cy="reviews-block"><span class="a-icon-alt">4.6 out of 5 stars</span> <span>(1,066)</span></div>
<span class="a-badge-text">30-day low price</span>
<span class="a-price a-text-price"><span class="a-offscreen">99,00 €</span></span>
<span class="a-price"><span class="a-offscreen">{p}</span></span>
<div data-cy="delivery-recipe">Livraison <b>22 déc</b></div></div>"""


def test_search_parses_the_cards():
    html = (CARD.format(a="B000000001", n="One", p="10,50 €", extra='<span class="puis-sponsored-label-text">Sponsored</span>')
            + CARD.format(a="", n="empty", p="1 €", extra="")
            + CARD.format(a="B000000002", n="Two", p="£1,020.00", extra=""))
    r = am.parse_search(html, 10, "uk")
    assert [(x["asin"], x["price"], x["currency"], x["sponsored"]) for x in r] == [
        ("B000000001", 10.5, "EUR", True), ("B000000002", 1020.0, "GBP", False)]
    assert (r[0]["name"], r[0]["delivery"], r[0]["rating"], r[0]["rating_count"], r[0]["badge"]) == (
        "One", "Livraison 22 déc", 4.6, 1066, "30-day low price")
    assert r[1]["link"] == "https://www.amazon.co.uk/dp/B000000002"
    assert len(am.parse_search(html, 1)) == 1


def test_search_with_filters_and_order(monkeypatch):
    opened = []
    html = "".join(CARD.format(a=f"B00000000{i}", n=f"P{i}", p=f"{p} €", extra="") for i, p in enumerate((5, 50, 500)))
    html += '<div id="glow-ingress-line2">Spain</div>'
    monkeypatch.setattr(am, "open_page", lambda url: opened.append(url) or html)
    r = am.search("ssd", "de", 10, 2, "price_asc", 10, 100)
    assert opened == ["https://www.amazon.de/s?k=ssd&s=price-asc-rank&page=2&low-price=10&high-price=100"]
    assert [x["price"] for x in r["results"]] == [50.0] and r["delivery_to"] == "Spain" and r["market"] == "de"
    assert r["delivery_warning"] is None
    with pytest.raises(am.Refusal, match="none passed"):
        am.search("ssd", "de", min_rating=4.9)
    with pytest.raises(am.Refusal, match="order"):
        am.search("ssd", order="cheap")
    monkeypatch.setenv("AMAZON_MCP_DELIVERY_COUNTRY", "Germany")
    assert "Germany" in am.search("ssd", "de")["delivery_warning"]


def test_search_uses_the_default_market(monkeypatch):
    opened = []
    monkeypatch.setattr(am, "open_page", lambda url: opened.append(url) or CARD.format(a="B000000001", n="One", p="5 €", extra=""))
    monkeypatch.setenv("AMAZON_MCP_MARKET", "it")
    am.search("ssd")
    assert opened[0].startswith("https://www.amazon.it/s?")


REVIEWS = """<div data-hook="review" id="carouselModal_IMAGE_R1"><i data-hook="review-star-rating">1 out of 5 stars</i></div>
<div data-hook="review" id="R3HFOFTBZHWKTC"><i data-hook="review-star-rating"><span class="a-icon-alt">5 out of 5 stars</span></i>
<h5 data-hook="reviewTitle">Excelente calidad</h5><span data-hook="review-date">Reviewed in Spain on 8 December 2026</span>
<div data-hook="reviewRichContentContainer">Todo correcto, buenos discos.</div></div>"""


def test_product_with_and_without_a_buy_box():
    full = """<span id="productTitle"> PNY </span><div id="corePriceDisplay_desktop_feature_div">
    <span class="a-price priceToPay"><span class="a-offscreen"> </span><span class="a-price-whole">76<span>,</span></span>
    <span class="a-price-fraction">24</span></span></div><a id="sellerProfileTriggerId">Shop</a>
    <span id="acrPopover" title="4.6 out of 5 stars"></span><span id="acrCustomerReviewText">(7,191)</span>
    <div id="feature-bullets"><ul><li><span>NAS</span></li><li><span> </span></li></ul></div>""" + REVIEWS
    r = am.parse_product(full, "B08M25YBY3", "de")
    assert (r["price"], r["currency"], r["seller"], r["has_buy_box"]) == (76.24, "EUR", "Shop", True)
    assert (r["rating"], r["rating_count"], r["features"], r["link"]) == (
        4.6, 7191, ["NAS"], "https://www.amazon.de/dp/B08M25YBY3")
    assert r["reviews"] == [{"stars": 5.0, "title": "Excelente calidad", "date": "Reviewed in Spain on 8 December 2026",
                             "text": "Todo correcto, buenos discos."}]
    none = full + '<div id="buybox-see-all-buying-choices">Ver todas las opciones</div>'
    r = am.parse_product(none, "B0D2K9J5TY")
    assert r["price"] is None and r["seller"] is None and r["other_offers"] == "Ver todas las opciones"


def test_page_without_product_details_says_so():
    with pytest.raises(am.Refusal):
        am.parse_product("<html></html>", "B08M25YBY3")


def test_no_buy_box_falls_back_to_a_search_in_the_same_market_and_never_the_offer_list(monkeypatch):
    opened = []
    card = CARD.format(a="B0D2K9J5TY", n="NAS", p="", extra='<div data-cy="secondary-offer-recipe">472,77 € (1 offer)</div>')

    def fake_open(url):
        opened.append(url)
        return card if "/s?k=" in url else '<span id="productTitle">NAS</span><div id="unqualifiedBuyBox">See</div>'
    monkeypatch.setattr(am, "open_page", fake_open)
    r = am.product("https://www.amazon.fr/dp/B0D2K9J5TY")
    assert r["other_offers"] == "472,77 € (1 offer)" and r["price"] is None and "note" in r
    assert opened == ["https://www.amazon.fr/dp/B0D2K9J5TY", "https://www.amazon.fr/s?k=B0D2K9J5TY"]
    opened.clear()
    am.product("https://www.amazon.fr/dp/B0D2K9J5TY", "it")  # the requested market wins over the link's
    assert opened[0] == "https://www.amazon.it/dp/B0D2K9J5TY"
    assert all("offer-listing" not in u for u in opened)


@pytest.mark.parametrize("t,v", [("FREE delivery Tuesday, 22 December . Details", 0.0),
                                 ("€10.41 delivery 24 - 28 December . Details", 10.41),
                                 ("EUR 18.09 delivery 19 - 21 December", 18.09), ("Livraison à 3,99 € mardi", 3.99),
                                 ("Envío GRATIS el lunes", 0.0), ("Livraison GRATUITE", 0.0),
                                 ("Delivery 22 December", None), (None, None),
                                 # free only for people who never bought: without an account the normal cost does not show
                                 ("FREE delivery Saturday, 26 December on your first order", None),
                                 ("FREE delivery on your first eligible order.", None),
                                 ("Envío GRATIS en tu primer pedido", None)])
def test_shipping_cost(t, v):
    assert am.shipping_cost(t) == v


def product_page(p, delivery, to="Spain", extra=""):
    return (f'<span id="productTitle">IronWolf</span><div id="corePriceDisplay_desktop_feature_div">'
            f'<span class="a-price priceToPay"><span class="a-offscreen">{p}</span></span></div>'
            f'<a id="sellerProfileTriggerId">Shop</a><div id="deliveryBlockMessage">{delivery}</div>'
            f'<div id="glow-ingress-line2">{to}</div>{extra}')


def test_compare_sorts_by_total_with_shipping(monkeypatch):
    opened = []
    monkeypatch.setenv("AMAZON_MCP_DELIVERY_COUNTRY", "Spain")
    pages = {"www.amazon.es": product_page("230,13 €", "FREE delivery Tuesday"),
             "www.amazon.de": product_page("209,90 €", "€10.41 delivery 24 - 28 December"),
             "www.amazon.fr": product_page("", "", extra='<div id="unqualifiedBuyBox">x</div>'),
             "www.amazon.nl": product_page("199,00 €", "FREE delivery", to="Update location"),
             "www.amazon.co.uk": product_page("£150.00", "FREE delivery")}

    def fake_open(url):
        opened.append(url)
        host = url.split("/")[2]
        if host == "www.amazon.it":
            raise am.Refusal("Amazon says this page does not exist.")
        return pages[host]
    monkeypatch.setattr(am, "open_page", fake_open)
    r = am.compare("https://www.amazon.es/dp/B09NHV3CK9", ["es", "de", "fr", "it", "nl", "uk"])
    assert [(o["market"], o["total"]) for o in r["offers"]] == [("de", 220.31), ("es", 230.13)]
    assert r["cheapest"]["market"] == "de" and r["name"] == "IronWolf"
    assert {f["market"]: f["reason"][:12] for f in r["left_out"]} == {
        "fr": "No buy box i", "it": "Amazon says ", "nl": "Delivery is ", "uk": "No price in "}
    assert all("/dp/B09NHV3CK9" in u for u in opened) and len(opened) == 6  # one page per market


def test_compare_defaults_to_the_euro_markets_and_ignores_delivery_without_a_country(monkeypatch):
    opened = []

    def fake_open(url):
        opened.append(url)
        return product_page("10,00 €", "FREE delivery", to="Update location")
    monkeypatch.setattr(am, "open_page", fake_open)
    r = am.compare("B09NHV3CK9")
    assert [u.split("/")[2] for u in opened] == [f"www.amazon.{t}" for t in ("es", "de", "fr", "it", "nl", "com.be")]
    assert len(r["offers"]) == 6 and r["left_out"] == []


def test_compare_stops_on_a_challenge(monkeypatch):
    opened = []

    def fake_open(url):
        opened.append(url)
        am.write_state(am.read_state() | {"challenge": "image, HTTP 200"})
        raise am.Refusal("challenge")
    monkeypatch.setattr(am, "open_page", fake_open)
    r = am.compare("B09NHV3CK9")
    assert len(opened) == 1 and r["offers"] == [] and r["left_out"][0]["market"] == "es"
    with pytest.raises(am.Refusal, match="market"):
        am.compare("B09NHV3CK9", ["ca"])


def test_compare_stops_at_the_cap(monkeypatch):
    opened = []

    def fake_open(url):
        opened.append(url)
        am.write_state(am.read_state() | {"pages": am.DAILY_PAGES})
        raise am.Refusal("cap")
    monkeypatch.setattr(am, "open_page", fake_open)
    am.compare("B09NHV3CK9")
    assert len(opened) == 1


def test_warns_when_the_page_seems_to_have_changed(monkeypatch):
    no_price = "".join(CARD.format(a=f"B00000000{i}", n=f"P{i}", p="", extra="") for i in range(3))
    one = CARD.format(a="B000000009", n="P9", p="5 €", extra="")
    monkeypatch.setattr(am, "open_page", lambda url: no_price + one)
    assert "3 of 4" in am.search("ssd")["page_warning"]
    monkeypatch.setattr(am, "open_page", lambda url: one * 4)
    assert am.search("ssd")["page_warning"] is None
    r = am.parse_product(product_page("", "FREE delivery"), "B09NHV3CK9")
    assert r["has_buy_box"] and r["price"] is None and "changed" in r["page_warning"]
    assert am.parse_product(product_page("1 €", ""), "B09NHV3CK9")["page_warning"] is None


# ---- real pages (17/12), cut down to the parts that are read: tests/fixtures/ -------------------

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PRODUCT_ES = (FIXTURES / "product-es.html").read_text()
SEARCH_ES = (FIXTURES / "search-es.html").read_text()
PRODUCT_GROCERY_ES = (FIXTURES / "product-grocery-es.html").read_text()
PRODUCT_DE = (FIXTURES / "product-de.html").read_text()


def test_real_product_reads_what_it_already_read():
    r = am.parse_product(PRODUCT_ES, "B0FNWCYLZN", "es")
    assert r["name"].startswith("Soundcore P31i") and r["price"] == 30.49 and r["currency"] == "EUR"
    assert (r["seller"], r["shipped_by"], r["delivery_to"]) == ("AnkerDirect ES", "Amazon", "Portugal")
    assert (r["rating"], r["rating_count"]) == (4.7, 14385)


def test_real_product_list_price_and_discount():
    r = am.parse_product(PRODUCT_ES, "B0FNWCYLZN", "es")
    assert r["brand"] == "Soundcore"  # no #bylineInfo: it comes from the overview table
    assert (r["list_price"], r["list_price_label"], r["discount_percent"]) == (71.14, "Recommended Price", 57)


def test_real_product_details_category_image_and_bestseller_rank():
    r = am.parse_product(PRODUCT_ES, "B0FNWCYLZN", "es")
    d = r["details"]
    assert d["Model Number"] == "D1202" and d["Product Dimensions"] == "5.75 x 5.75 x 2.93 cm; 59 g"
    assert d["Impedance (in Ohms)"] == "14.2 Ohms" and "ASIN" not in d and "Customer Reviews" not in d
    assert len(d) <= 40 and all(len(v) <= 200 for v in d.values())
    assert r["bestseller_rank"] == "2 in Headphones & Earphones" and "Best Sellers Rank" not in d
    assert r["category"] == ["Electronics", "Headphones, Earphones & Accessories", "Headphones & Earphones"]
    assert r["image"] == "https://m.media-amazon.com/images/I/51nHT2kQ1bL._AC_SL1500_.jpg"


def test_real_product_variants():
    v = am.parse_product(PRODUCT_ES, "B0FNWCYLZN", "es")["variants"]
    assert len(v) == 8
    assert {"asin": "B0FNWCYLZN", "Colour Name": "Black", "Set name": "P31i", "current": True} in v
    assert {"asin": "B0GZZ6DCSB", "Colour Name": "Azul Marino", "Set name": "P42i", "current": False} in v


def test_product_without_variants_or_tables_does_not_fail():
    r = am.parse_product(PAGE, "B09NHV3CK9")
    assert (r["variants"], r["details"], r["category"], r["bestseller_rank"]) == ([], {}, [], None)
    assert (r["list_price"], r["discount_percent"], r["image"]) == (None, None, None)


def test_text_without_the_repeated_price_or_the_details_link():
    r = am.parse_product(PRODUCT_ES, "B0FNWCYLZN", "es")
    assert "€ 29 . 99" not in r["other_offers"] and "€29.99" in r["other_offers"]
    assert r["delivery"] == "FREE delivery Saturday, 26 December on your first order"


def test_real_search_whole_badge_list_price_and_unit_price():
    r = {x["asin"]: x for x in am.parse_search(SEARCH_ES, 10, "es")}
    assert r["B0FNWCYLZN"]["badge"] == "Amazon's Choice"
    assert (r["B0FNWCYLZN"]["price"], r["B0FNWCYLZN"]["list_price"], r["B0FNWCYLZN"]["list_price_label"]) == (30.49, 71.14, "Recommended")
    p20 = r["B0BTYCRJSS"]
    assert (p20["price"], p20["list_price"], p20["list_price_label"]) == (18.29, 23.37, "Median")
    assert (p20["unit_price"], p20["unit"]) == (9.15, "count")
    assert (r["B0HRV6NDD3"]["list_price"], r["B0HRV6NDD3"]["unit_price"]) == (None, None)


def test_status_reads_pages_left():
    s = am.read_state()
    s["pages"] = 36
    am.write_state(s)
    r = am.status()
    assert r["pages_left_today"] == am.DAILY_PAGES - 36 and r["cap"] == am.DAILY_PAGES and r["stopped"] is None
    am.write_state(s | {"challenge": "waf, HTTP 200"})
    assert am.status()["stopped"] == "waf, HTTP 200"


def test_real_grocery_product_list_price_unit_price_and_new_table():
    # Coffee: #corePrice comes before the block with the strike-through, and the technical table is the "voyager" one.
    r = am.parse_product(PRODUCT_GROCERY_ES, "B00XA1QNAM", "es")
    assert (r["price"], r["list_price"], r["list_price_label"], r["discount_percent"]) == (14.94, 18.95, "Recommended Price", 21)
    assert (r["unit_price"], r["unit"]) == (14.94, "kg")
    assert r["bestseller_rank"] == "28 in Grocery · 4 in Roasted Whole Coffee Beans"
    assert r["details"]["Coffee Roast Level"] == "Medium Roast" and r["brand"] == "Bonka"
    assert r["category"][:3] == ["Grocery", "Drinks", "Coffee"]
    assert any(v.get("Size Name") == "1 kg (Paquete de 2)" for v in r["variants"])


def test_real_german_product_rrp_and_paid_shipping():
    # The same P31i on the de site: 37.99 EUR plus 7.64 EUR shipping, against 30.49 EUR and free shipping on es.
    r = am.parse_product(PRODUCT_DE, "B0FNWCYLZN", "de")
    assert (r["price"], r["list_price"], r["list_price_label"], r["discount_percent"]) == (37.99, 69.99, "RRP", 46)
    assert r["delivery"] == "€7.64 delivery Saturday, 26 December" and am.shipping_cost(r["delivery"]) == 7.64
    assert r["bestseller_rank"] == "33 in Electronics & Photo · 2 in In-Ear Headphones"
    assert r["seller"] == "AnkerDirect DE" and r["delivery_to"] == "Portugal"


def test_compare_does_not_count_the_free_shipping_of_the_first_order(monkeypatch):
    pages = {"www.amazon.es": product_page("30,49 €", "FREE delivery Saturday, 26 December on your first order"),
             "www.amazon.de": product_page("37,99 €", "€7.64 delivery Saturday, 26 December")}
    monkeypatch.setattr(am, "open_page", lambda url: pages[url.split("/")[2]])
    r = am.compare("B0FNWCYLZN", ["es", "de"])
    assert [(o["market"], o["shipping"], o["total"]) for o in r["offers"]] == [("de", 7.64, 45.63), ("es", None, None)]
    assert "first order" in r["offers"][1]["note"] and r["offers"][0]["note"] is None


# ---- recent pages, lowercase ASINs, short links, sponsored results, waiting limit ----------------

def test_open_page_reuses_the_same_page_for_half_an_hour(monkeypatch):
    calls = []

    def navigate(url):
        calls.append(url)
        return "<html>" + "x" * 30_000 + "</html>", 200, url
    monkeypatch.setattr(am, "navigate", navigate)
    u = "https://www.amazon.es/dp/B0FNWCYLZN"
    assert am.open_page(u) == am.open_page(u)
    assert len(calls) == 1 and am.read_state()["pages"] == 1
    am._recent[u] = (am.time.time() - am.RECENT_MIN * 60 - 1, "old")
    assert am.open_page(u) != "old" and len(calls) == 2


def test_open_page_keeps_at_most_ten_pages(monkeypatch):
    monkeypatch.setattr(am, "navigate", lambda url: ("<html>" + "x" * 30_000 + "</html>", 200, url))
    for i in range(12):
        am.open_page(f"https://www.amazon.es/dp/B0000000{i:02d}")
    assert len(am._recent) == 10 and "https://www.amazon.es/dp/B000000000" not in am._recent


def test_open_page_does_not_keep_what_failed(monkeypatch):
    monkeypatch.setattr(am, "navigate", lambda url: ("<title>Page Not Found</title>", 404, url))
    u = "https://www.amazon.es/dp/B000000000"
    for _ in range(2):
        with pytest.raises(am.Refusal):
            am.open_page(u)
    assert am.read_state()["pages"] == 2 and not am._recent


def test_lowercase_asin_but_not_any_word():
    assert am.parse_asin("b08m25yby3") == (None, "B08M25YBY3")
    assert am.parse_asin(" 840827868x ") == (None, "840827868X")  # ISBN-10
    assert am.parse_asin("https://www.amazon.es/dp/b08m25yby3?th=1") == ("es", "B08M25YBY3")
    with pytest.raises(am.Refusal):
        am.parse_asin("headphones")  # ten letters do not make an ASIN


class Opener:
    """amzn.eu answers with a 301; urllib, not following it, raises it as an HTTPError."""
    def __init__(self, target):
        self.target, self.requests = target, []

    def open(self, req, timeout):
        self.requests.append(req.full_url)
        raise am.urllib.error.HTTPError(req.full_url, 301, "Moved", {"Location": self.target}, None)


def test_short_link_from_the_phone(monkeypatch):
    op = Opener("https://www.amazon.es/dp/B0FNWCYLZN?ref=cm_sw_r_cp_ud_dp_X&th=1")
    monkeypatch.setattr(am.urllib.request, "build_opener", lambda *a: op)
    share = "Soundcore by Anker P31i Wireless Earbuds https://amzn.eu/d/0aBcDeF "
    assert am.resolve_target(share) == ("es", "B0FNWCYLZN")
    assert op.requests == ["https://amzn.eu/d/0aBcDeF"] and am.read_state()["pages"] == 1
    assert am.resolve_target("B0FNWCYLZN") == (None, "B0FNWCYLZN") and len(op.requests) == 1  # no network


def test_short_link_pointing_elsewhere_or_looking_short(monkeypatch):
    monkeypatch.setattr(am.urllib.request, "build_opener", lambda *a: Opener("https://evil.example/dp/B0FNWCYLZN"))
    with pytest.raises(am.Refusal):
        am.resolve_target("https://amzn.eu/d/0aBcDeF")
    with pytest.raises(am.Refusal):
        am.resolve_target("https://amzn.eu.evil.example/d/0aBcDeF")  # not amzn.eu: not even requested


def test_short_link_without_a_target(monkeypatch):
    class Empty:
        def open(self, req, timeout):
            raise am.urllib.error.HTTPError(req.full_url, 200, "OK", {}, None)
    monkeypatch.setattr(am.urllib.request, "build_opener", lambda *a: Empty())
    with pytest.raises(am.Refusal, match="full link"):
        am.resolve_target("amzn.eu/d/0aBcDeF")


def test_product_and_compare_take_short_links(monkeypatch):
    monkeypatch.setattr(am.urllib.request, "build_opener", lambda *a: Opener("https://www.amazon.de/dp/B0FNWCYLZN"))
    opened = []
    monkeypatch.setattr(am, "open_page", lambda url: opened.append(url) or product_page("10 €", "FREE delivery"))
    assert am.product("https://a.co/d/xyz")["asin"] == "B0FNWCYLZN"
    assert am.compare("https://amzn.to/xyz", ["es"])["asin"] == "B0FNWCYLZN"
    assert opened == ["https://www.amazon.de/dp/B0FNWCYLZN", "https://www.amazon.es/dp/B0FNWCYLZN"]


def sponsor_card(asin, cls="", href=None):
    return (f'<div data-component-type="s-search-result" data-asin="{asin}" class="s-result-item {cls}">'
            f'<a href="{href or "/dp/" + asin}"><h2>Product {asin}</h2></a>'
            f'<span class="a-price"><span class="a-offscreen">10,00 €</span></span></div>')


def test_search_leaves_out_sponsored_results_unless_asked(monkeypatch):
    html = (sponsor_card("B000000001") + sponsor_card("B000000002", cls="AdHolder")
            + sponsor_card("B000000003", href="/sspa/click?spc=x") + sponsor_card("B000000004"))
    monkeypatch.setattr(am, "open_page", lambda url: html)
    assert [x["asin"] for x in am.search("ssd")["results"]] == ["B000000001", "B000000004"]
    everything = am.search("ssd", include_sponsored=True)["results"]
    assert [x["sponsored"] for x in everything] == [False, True, True, False]


def test_turn_gives_up_if_another_session_has_amazon(monkeypatch):
    import fcntl
    monkeypatch.setattr(am, "WAIT_TURN", 0.3)
    am.LOCK.parent.mkdir(parents=True)
    with open(am.LOCK, "w") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(am.Refusal, match="Another session"):
            with am.turn():
                pass
    assert am.read_state()["pages"] == 0
    with am.turn():  # released, goes through
        pass
    assert am.read_state()["pages"] == 1
