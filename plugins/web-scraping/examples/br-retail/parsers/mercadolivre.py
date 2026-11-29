"""Mercado Livre search: every card lives in the renderer state assigned as `_n.ctx.r = {...}`.
The headline price is components[type=price].price.current_price.value (the price shown big,
often the cash price). The JSON-LD offers.price is the card/installment total, so it is not used."""
from wscrape import extract  # the CLI puts the plugin's tools folder on sys.path


def _cards(o, out):
    if isinstance(o, dict):
        if "components" in o and "metadata" in o:
            out.append(o)
            return
        for v in o.values():
            _cards(v, out)
    elif isinstance(o, list):
        for v in o:
            _cards(v, out)


def parse(page):
    st = extract.script_assignments(page.text).get("_n.ctx.r")
    cards = []
    _cards(st, cards)
    out = []
    for c in cards:
        md = c["metadata"]
        comp = {x.get("type"): x for x in c["components"] if isinstance(x, dict)}
        title = ((comp.get("title") or {}).get("title") or {}).get("text")
        price = (((comp.get("price") or {}).get("price") or {}).get("current_price") or {}).get("value")
        if not title or price is None:
            continue
        pid = md.get("product_id")
        url = f"https://www.mercadolivre.com.br/p/{pid}" if pid else \
            f"https://produto.mercadolivre.com.br/{md['id'][:3]}-{md['id'][3:]}"
        out.append({"id": md["id"], "name": title, "price": float(price), "url": url,
                    "data": {"ad": "is_advertising=true" in (md.get("url_fragments") or "")}})
    return out
