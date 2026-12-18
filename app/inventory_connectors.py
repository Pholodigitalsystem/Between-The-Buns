"""Where vendor and POS connections will plug in later (Inventory Management, Phase 2).

Today nothing is connected, on purpose: there is no agreed process yet with any vendor platform
(Sysco, GFS, ...) or POS. Invoices and sales are typed in or uploaded (see app/inventory.py and
app/routers/inventory.py), and that keeps working when connectors are added.

To add one later, write a class with the same methods as Connector, give it a key that is already
listed in inventory.CONNECTIONS (vendors) or inventory.SALE_SOURCES (sales), and register it in
REGISTRY. A connector only hands the System rows in the same shape a person would type:
- invoices(): [{"number", "day", "lines": [{"code", "name", "qty", "unit_price"}], "tax", "total"}]
  saved as draft invoices that a manager still checks against the delivery and posts;
- sales(day): [{"name", "code", "category", "qty", "gross", "discounts", "voids", "net", "channel",
  "modifiers"}] saved with source "pos".
No connector may post an invoice or approve anything by itself.
"""


class NotConnected(RuntimeError):
    pass


class Connector:
    key = ""
    name = ""

    def invoices(self, vendor, since):            # pragma: no cover - for later connectors
        raise NotConnected(f"{self.name or self.key} is not connected yet: enter invoices by hand or upload them")

    def sales(self, location, day):               # pragma: no cover - for later connectors
        raise NotConnected(f"{self.name or self.key} is not connected yet: enter sales by hand or upload them")


class Manual(Connector):
    key, name = "manual", "Entered by hand or uploaded"


REGISTRY: dict[str, Connector] = {"manual": Manual()}


def available(key: str) -> bool:
    """True only for a connection that actually works today (just "manual" for now)."""
    return key in REGISTRY


def status() -> list[dict]:
    from .inventory import CONNECTIONS, SALE_SOURCES
    return ([{"kind": "vendor", "key": k, "name": v, "connected": available(k)} for k, v in CONNECTIONS.items()]
            + [{"kind": "sales", "key": k, "name": v, "connected": k in ("manual", "upload")}
               for k, v in SALE_SOURCES.items()])
