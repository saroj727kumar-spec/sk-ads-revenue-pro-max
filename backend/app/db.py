from contextlib import contextmanager
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from .config import settings

_pool = None

def pool():
    global _pool
    if _pool is None:
        if not settings.DATABASE_URL:
            raise RuntimeError("DATABASE_URL is not configured")
        # Supabase pooler (transaction mode): no prepared statements.
        _pool = ConnectionPool(settings.DATABASE_URL, min_size=1, max_size=5,
                               kwargs={"row_factory": dict_row, "prepare_threshold": None},
                               open=True)
    return _pool

@contextmanager
def tx():
    """One DB transaction: commit on success, rollback on any error."""
    with pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                yield cur
