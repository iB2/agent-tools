# Where the records live

Look for data the site already structured before you write a single CSS selector. Selectors break with every redesign. The JSON the site's own UI renders from changes far less often.

## Order of preference

1. **JSON the page loads (XHR or fetch).** The browser rungs keep every JSON response in `page.json`. GraphQL lists usually arrive as `edges[*].node`.
2. **Data shipped for the app.** `__NEXT_DATA__` (Next.js), `window.__INITIAL_STATE__`, `window.__NUXT__`, inline `application/json` scripts, and plain script assignments such as `_n.ctx.r = {...}`. Some sites put JSON inside a JSON string. `WS` decodes those in place.
3. **Structured data for search engines.** JSON-LD (`Product`, `ItemList`, `Offer`), then OpenGraph. Good for names and links. Check prices against the screen (see below).
4. **Sitemaps** for catalog-level monitoring.
5. **HTML selectors** only when none of the above carries the records.

`WS inspect <url> --rung <rung>` lists every source on the page with the number of record-like objects in it, and prints the first few as `{id, name, price, url}`. Its choice is a first guess. A third-party widget (reviews, ads, recommendations from another host) can look like a product list. Pick the source the main grid renders from.

## Declarative extract spec

Most sources need no code:

```yaml
extract:
  from: next_data            # next_data | window:<name> | assign:<name> | xhr:<url part> | jsonld | script-json | body | sitemap | auto
  items: "props.pageProps.data.products[*]"   # optional path to the list. Without it, the largest record-like list is used
  fields:                    # dotted paths inside each item. "a|b" takes the first that exists
    id: sku
    name: name
    price: "offer.priceWithDiscount|priceWithDiscount"
    url: productSlug
  price_divisor: 100         # when prices come in cents
  url_base: https://www.example.com
  url_template: "https://www.example.com/p/{code}/{slug}"   # build links from item fields
  keep: [brand, listPrice, available]                         # extra fields stored with each record
```

`from: body` is for URLs that return JSON directly. `from: sitemap` turns `<url><loc>` and `<lastmod>` into records.

## Parser file

When the records need logic (unwrapping, joining several calls, fixing links), write `parsers/<source>.py` next to the monitor:

```python
def parse(page):
    """page.text is the HTML, page.json the browser's JSON responses ({url, status, data}),
    page.final_url the URL after redirects. Return a list of {id, name, price, url, data}."""
```

`from wscrape import extract` works inside a parser. It gives you `next_data`, `window_state`, `script_assignments`, `jsonld`, `find_records`, `get_path` and `decode_nested`.

Keep parsers short and comment why each choice was made (which call, which price field and why).

## Check values against the screen

A wrong field looks healthy forever. Two real mistakes this check caught in testing:

- **The installment total stored as the price.** A marketplace's JSON-LD `offers.price` was the card total in 10 installments, while the big price on the card was the cash price. Only 31 of 48 matched the screen. Reading `current_price` from the page's own state fixed it (54 of 54).
- **A flash sale missed.** A shop's `priceWithDiscount` was the regular discounted price, but cards in a flash sale showed `offer.priceWithDiscount`. 37 of 59 matched before, 59 of 59 after the `offer.priceWithDiscount|priceWithDiscount` fallback.

`WS monitor verify <monitor.yaml>` renders each source in a browser and checks every extracted price whose product name is on screen. It accepts `1.234,56` and `1,234.56` styles, integer and cents in separate elements, and hidden zero cents. Grids that lazy-load or hide prices below the fold ("see price") are not counted against you.

## Units and meaning

- Cents as integers (`79999` for 799.99) are common. Compare one record with the screen before you trust any number.
- Shops show several prices: list price, discounted price, cash price, installment total, member price, coupon price. Decide which one the owner means, say it, store the others in `keep`.
- Prices change during the day on sale days. Verify within minutes of the extraction, or compare the same render.
