from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.core.database import Base
import app.models  # noqa: F401  確保所有 SQLAlchemy Models 已註冊至 Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_database_url() -> str:
    # 允許外部透過 -x db_url=... 傳入測試資料庫連線字串
    x_args = context.get_x_argument(as_dictionary=True)
    raw_url = x_args.get("db_url") or config.get_main_option("sqlalchemy.url") or settings.DATABASE_URL
    # Alembic DDL 遷移統一使用同步驅動（aiomysql -> pymysql；aiosqlite -> sqlite），
    # 避免額外啟動 async event loop 造成跨平台阻塞或重複迴圈衝突。
    if raw_url.startswith("mysql+aiomysql://"):
        return "mysql+pymysql://" + raw_url[len("mysql+aiomysql://"):]
    if raw_url.startswith("sqlite+aiosqlite://"):
        return "sqlite://" + raw_url[len("sqlite+aiosqlite://"):]
    return raw_url


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    cfg = config.get_section(config.config_ini_section, {})
    cfg["sqlalchemy.url"] = get_database_url()
    connectable = engine_from_config(
        cfg,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
