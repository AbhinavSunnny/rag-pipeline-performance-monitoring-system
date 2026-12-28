"""SQLAlchemy engine and tenant-context helpers."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import URL


def make_engine(url: str | URL, *, echo: bool = False) -> Engine:
    """Create an engine for the local PostgreSQL foundation."""

    return create_engine(url, echo=echo, pool_pre_ping=True)


@contextmanager
def tenant_scope(connection: Connection, tenant_id: str) -> Iterator[Connection]:
    """Set the transaction-local tenant context used by RLS policies.

    Callers must already be inside a transaction. The setting is cleared when
    the transaction ends, preventing tenant context leaking across pooled
    connections.
    """

    connection.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )
    yield connection
