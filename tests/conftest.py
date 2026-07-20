import os

# Must run before `app.config` (and therefore `app.db`) is imported anywhere,
# so the lifespan's create_all() has something reachable to talk to instead
# of trying a real Postgres connection. Test bodies use their own isolated
# in-memory sqlite session via dependency override — this only covers the
# lifespan startup hook.
os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_lifespan.db")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
