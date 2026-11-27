from typing import Any

from sqlalchemy import Select

# A SELECT of any column shape (SQLAlchemy 2.1's Select is variadic over its columns).
AnySelect = Select[*tuple[Any, ...]]
