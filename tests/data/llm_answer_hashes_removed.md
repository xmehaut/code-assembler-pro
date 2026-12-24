Voici l'instantané complet mis à jour avec les modifications demandées.

---
type: source-bundle
generator: code-assembler-pro
generator_version: "4.7.1"
source_repo: https://github.com/xmehaut/code-assembler-pro
agents_doc: https://github.com/xmehaut/code-assembler-pro/blob/v4.7.1/AGENTS.md
rebuild: 'pip install "code-assembler-pro>=4.8" && code-assembler --rebuild <this-file> --output-dir <dir>'
generated_at: "2026-12-23T12:08:00"
files: 9
tokens_estimate: 605
---

# Consolidated Codebase

> **Snapshot:** 2026-12-23 12:08 | **Files:** 9 | **Tokens:** ~605

---

## Table of Contents

- `src/`
  - `shop/`
    - `__init__.py` | 2026-12-23 12:08
    - `cart.py` | 2026-12-23 12:08
    - `labels.py` | 2026-12-23 12:08
    - `prices.py` | 2026-12-23 12:08
    - `promotions.py` | 2026-12-23 12:08
    - `shipping.py` | 2026-12-23 12:08
- `tests/`
  - `test_cart.py` | 2026-12-23 12:08
- `docs/`
  - `guide.md` | 2026-12-23 12:08
- `README.md` | 2026-12-23 12:08


---

## Architecture

**Components:**
- `docs/` (1 file)
- `src/` (6 files)
- `tests/` (1 file)

**File types:**
- `.py` (python): 7 — 77.8%
- `.md` (markdown): 2 — 22.2%


---

## Stats

**9** files | **98** lines | ~**605** tokens | Extensions: md, py


---

9 source files follow below.

---


# `src/`

## `shop/`

#### `src/shop/__init__.py`

```python

```

#### `src/shop/cart.py`

```python
"""A shopping cart."""

from shop.prices import PRICES
from shop.promotions import apply_discount


class Cart:
    """Items chosen by a customer, with their quantities."""

    def __init__(self) -> None:
        self.items: dict[str, int] = {}

    def add(self, name: str, quantity: int = 1) -> None:
        """Add an item. Raises KeyError if it is not sold."""
        if name not in PRICES:
            raise KeyError(name)
        self.items[name] = self.items.get(name, 0) + quantity

    def remove(self, name: str) -> None:
        """Remove an item from the cart."""
        self.items.pop(name, None)

    def total(self, code: str | None = None) -> float:
        """Price of the cart, after the discount of `code`."""
        amount = sum(PRICES[name] * quantity for name, quantity in self.items.items())
        return apply_discount(amount, code)

```

#### `src/shop/labels.py`

```python
# -*- coding: latin-1 -*-
"""Libellés affichés au client."""

LABELS = {"pen": "Stylo", "notebook": "Cahier d'écolier", "backpack": "Sac à dos"}

```

#### `src/shop/prices.py`

```python
"""Prices, in euros."""

PRICES = {
    "pen": 1.50,
    "notebook": 4.20,
    "backpack": 39.00,
}

```

#### `src/shop/promotions.py`

```python
"""Discount codes."""

CODES = {"WELCOME": 0.10, "STUDENT": 0.15}


def apply_discount(amount: float, code: str | None) -> float:
    """Amount after the discount of `code`. An unknown code changes nothing."""
    return round(amount * (1 - CODES.get(code or "", 0.0)), 2)

```

#### `src/shop/shipping.py`

```python
"""Shipping cost calculation."""


def shipping_cost(total: float) -> float:
    """Shipping cost: 5 euros, free starting from 50 euros."""
    if total >= 50:
        return 0.0
    return 5.0

```

# `tests/`

### `tests/test_cart.py`

```python
import pytest

from shop.cart import Cart


def test_total():
    cart = Cart()
    cart.add("pen", 2)
    cart.add("notebook")
    assert cart.total() == 7.20


def test_unknown_item():
    with pytest.raises(KeyError):
        Cart().add("car")

```

# `docs/`

### `docs/guide.md`

````markdown
# Guide

## Fill a cart

```python
from shop.cart import Cart

cart = Cart()
cart.add("pen", 2)
print(cart.total("WELCOME"))
```

## Shipping

```python
from shop.shipping import shipping_cost

print(shipping_cost(30.0))  # 5.0
print(shipping_cost(55.0))  # 0.0
```

## Add a product

Products are in one file:

### `src/shop/prices.py`

```python
PRICES = {
    "pen": 1.50,
    "ruler": 2.00,
}
```

````

## `README.md`

````markdown
# Shop

A small shop, to try things.

```bash
pytest
```

````



<!-- CODE_ASSEMBLER_METADATA below: only code-assembler 4.8 or later can rebuild this snapshot-->
<!-- CODE_ASSEMBLER_METADATA
{
  "version": "4.7.1",
  "generated_at": "2026-12-23 12:08:00",
  "files": {
    "src/shop/__init__.py": "2026-12-23 12:08",
    "src/shop/cart.py": "2026-12-23 12:08",
    "src/shop/labels.py": "2026-12-23 12:08",
    "src/shop/prices.py": "2026-12-23 12:08",
    "src/shop/promotions.py": "2026-12-23 12:08",
    "src/shop/shipping.py": "2026-12-23 12:08",
    "tests/test_cart.py": "2026-12-23 12:08",
    "docs/guide.md": "2026-12-23 12:08",
    "README.md": "2026-12-23 12:08"
  },
  "formats": {
    "src/shop/labels.py": {
      "encoding": "iso8859-1"
    },
    "src/shop/prices.py": {
      "eol": "crlf"
    }
  }
}
-->
