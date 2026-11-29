"""Americanas search: the product grid comes from a GraphQL query the page calls
(operationName=ClientManyProductsQueryWithSearchId), one edge per product."""


def parse(page):
    out = []
    for r in page.json:
        if "ClientManyProductsQueryWithSearchId" not in r["url"]:
            continue
        for e in (((r["data"] or {}).get("data") or {}).get("search") or {}).get("products", {}).get("edges", []):
            n = e.get("node") or {}
            sku = str(n.get("sku") or n.get("id"))
            slug = n.get("slug") or ""
            if slug.endswith("-" + sku):  # the link drops the trailing sku
                slug = slug[: -len(sku) - 1]
            offers = n.get("offers") or {}
            out.append({"id": sku, "name": n.get("name"), "price": offers.get("lowPrice"),
                        "url": f"https://www.americanas.com.br/{slug}/p" if slug else None,
                        "data": {"brand": (n.get("brand") or {}).get("name"),
                                 "list_price": ((offers.get("offers") or [{}])[0]).get("listPrice")}})
    return out
