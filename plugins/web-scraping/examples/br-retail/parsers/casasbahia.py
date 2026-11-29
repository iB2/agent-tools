"""Casas Bahia home: the showcases load from the first-party recommendations API. Each call is one
showcase of about 10 products. The union is the home's offer set for this visit."""


def parse(page):
    out = []
    for r in page.json:
        if "recs.casasbahia.com.br" not in r["url"]:
            continue
        stack = [r["data"]]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                if "skuElected" in o and "price" in o:
                    out.append({"id": str(o.get("skuElected")), "name": o.get("title"), "price": o.get("price"),
                                "url": o.get("url"),
                                "data": {"old_price": o.get("oldPrice"), "available": o.get("availability")}})
                else:
                    stack.extend(o.values())
            elif isinstance(o, list):
                stack.extend(o)
    return out
