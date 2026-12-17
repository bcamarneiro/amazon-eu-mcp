# amazon-eu-mcp

An MCP server that reads Amazon search and product pages for Spain, France, Germany, Italy, the Netherlands,
Belgium, Poland, Sweden, the UK and the US. It drives a real Google Chrome window (Playwright, own profile)
and never logs in. Read-only.

## Before you use it

- Amazon's robots.txt on these sites disallows several AI agent user agents, including Anthropic's
  Claude-User and ClaudeBot.
- Amazon's Conditions of Use prohibit robots and data-gathering tools.
- This tool is meant for personal, low-volume use, at your own risk.
- It never logs in, never adds to a cart or buys, and does not solve image CAPTCHAs. On any challenge it
  cannot pass by waiting or one click, it stops for the day.
- It opens a visible Chrome window for a few seconds per page.

Amazon changes its markup often. This is maintained on a best-effort basis, with no support. PRs are welcome.

## Requirements

- Google Chrome installed (it is launched with `channel="chrome"`, not a bundled Chromium).
- [uv](https://docs.astral.sh/uv/).

## Register it with Claude Code

```
claude mcp add amazon -- uvx --from git+https://github.com/OWNER/amazon-eu-mcp amazon-eu-mcp
```

From a local checkout:

```
claude mcp add amazon -- /path/to/amazon-eu-mcp/amazon_eu_mcp.py
```

The file is a single-file uv script with inline dependencies, so it also runs directly.

## Tools

All tools return JSON. A refusal comes back as a tool error with the reason; do not retry through another route.

**`search`**: `query`, `market`, `count` (1-30, default 10), `page` (max 7), `order`, `min_price`,
`max_price`, `min_rating`, `include_sponsored` (default `false`).
- Sponsored results are left out unless `include_sponsored` is true. They are recognised by the sponsored
  label, the `AdHolder` class, or a link to `/sspa/click`.
- `order`: `relevance`, `price_asc`, `price_desc`, `rating`, `newest`.
- The price filters are sent to Amazon as URL parameters and also applied locally; the rating filter is local.
- Result fields: `name`, `asin`, `link`, `price`, `currency`, `list_price` and `list_price_label` (the
  struck-through price and the name the page gives it, e.g. "Recommended", "RRP", "Median"), `unit_price` and
  `unit` (e.g. 9.15 per "count"), `rating`, `rating_count`, `badge`, `coupon`, `prime`, `delivery`,
  `other_offers`, `sponsored`.
- Top level: `market`, `page`, `delivery_to`, `delivery_warning`, `page_warning`, `results`.

**`product`**: `link_or_asin`, `market`. An explicit market wins over the one in the link.
- `link_or_asin` is an ASIN (lowercase is fine), a product link, or the share text from the Amazon app with a
  short link (`amzn.eu`, `amzn.to`, `a.co`). A short link is resolved with one request that does not follow
  the redirect; it counts against the daily cap.
- Fields: `name`, `asin`, `link`, `market`, `brand`, `has_buy_box`, `price`, `currency`, `seller`,
  `list_price`, `list_price_label`, `discount_percent`, `unit_price`, `unit`, `shipped_by`, `delivery`,
  `availability`, `other_offers`, `delivery_to`, `delivery_warning`, `rating`, `rating_count`,
  `bought_recently`, `features`, `details` (technical details, field names in the page's language),
  `bestseller_rank`, `category` (breadcrumb), `image`, `variants` (colour, size... each with its own `asin`
  and a `current` flag), `reviews` (top reviews from the page: `stars`, `title`, `date`, `text`),
  `page_warning`.
- With no buy box it does one extra search for the ASIN in the same market to get the other offers. It never
  opens `/gp/offer-listing`.

**`compare`**: `link_or_asin` (same inputs as `product`), `markets` (default `es`, `de`, `fr`, `it`, `nl`, `be`).
- Opens exactly one product page per market and returns `offers` sorted by price plus shipping, `cheapest`,
  and `left_out` with a reason for each market dropped.
- Free shipping that is only for the first order counts as unknown: that offer has `shipping` and `total`
  null, goes last, and carries a `note`.
- A market is dropped when it has no buy box, no price in EUR, or (if a delivery country is set) a
  delivery warning. It stops early on a challenge or when the daily cap is reached.

**`status`**: no arguments, opens no page. Returns the day's state (`day`, `pages`, `challenge`) plus `cap`
(the daily page cap), `pages_left_today` and `stopped` (the reason, or null).

`page_warning` is set when more than half of the search results have no price, or a buy box has no price.
It usually means Amazon changed the markup.

## Command line

```
amazon-eu-mcp                      # stdio MCP server
amazon-eu-mcp search "ssd 500gb" de
amazon-eu-mcp product B08M25YBY3 es
amazon-eu-mcp compare B08M25YBY3 es de fr
amazon-eu-mcp status               # today's page count, pages left and any recorded challenge
amazon-eu-mcp resume               # clear a recorded challenge, by hand
```

## Configuration

| variable | default | meaning |
|---|---|---|
| `AMAZON_MCP_HOME` | `~/.local/share/amazon-eu-mcp` | holds `profile/` (Chrome profile), `state.json` and the lock file |
| `AMAZON_MCP_MARKET` | `de` | default market when none is given |
| `AMAZON_MCP_DAILY_PAGES` | `40` | page cap per day, summed over all markets |
| `AMAZON_MCP_DELIVERY_COUNTRY` | unset | e.g. `Portugal`. If set, a result whose delivery location text (`#glow-ingress-line2`) does not contain it gets a `delivery_warning`, and `compare` leaves that market out with the reason. If unset, there is no warning. |

## Limits

- One page at a time (`flock`), also across several sessions. A session waits at most 180 seconds for the
  lock, then refuses with a message.
- A page that opened fine is kept in memory (at most 10 pages, per process) for 30 minutes: asking for the same
  URL again returns it without a new request and without counting it. Failed pages are never kept.
- A daily page cap, counted before each page is opened.
- Only `/dp/<ASIN>` and `/s?k=` URLs. No `rh=` filters, no offer listing, no cart, no login.
- Challenges: `bm-verify` is waited out; the soft "continue shopping" `validateCaptcha` form with no image
  gets one click. Anything else (image captcha, AWS WAF, HTTP 429/503) is recorded for the day and every
  page is refused until the next day or `resume`. Only small pages (under 20000 bytes) count as challenges.
  The 404 "dog page" is recognised first and is not a challenge.
- A product page answered with the home page (canonical pointing at the site root) is how Amazon turns
  away a client it does not accept; it is recorded for the day like a challenge.

## Tests

```
uvx --with beautifulsoup4 pytest -q tests/
```

They are offline.

## Credit

The ideas for telling Amazon's challenge pages apart came from
[thenabbu/amazon-mcp](https://github.com/thenabbu/amazon-mcp) (MIT). No code was copied.

## License

MIT, see `LICENSE`.
