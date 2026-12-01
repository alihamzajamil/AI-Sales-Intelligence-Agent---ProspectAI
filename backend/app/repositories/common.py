"""Shared repository helpers.

Every `SELECT ... FOR UPDATE` in this package also sets `populate_existing=True`. Without
it SQLAlchemy returns an object already in the session's identity map without refreshing
it, so code could hold the row lock while reading stale values. Locking is only useful if
the locked row is re-read.
"""

from typing import Any

from sqlalchemy import Select

# A SELECT of any column shape (SQLAlchemy 2.1's Select is variadic over its columns).
AnySelect = Select[*tuple[Any, ...]]
