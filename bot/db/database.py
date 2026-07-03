"""
Database initialization, WAL mode setup, and migration runner.

⚠️ MAIN PROCESS ONLY — All database operations must run in the main event loop
process. Never import or call this module from ProcessPoolExecutor workers.
"""

import logging
import os
from pathlib import Path
from typing import Optional

import aiosqlite

logger = logging.getLogger(__name__)

# Global connection (set by initialize_db, used by queries)
_db: Optional[aiosqlite.Connection] = None

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


async def initialize_db(db_path: str) -> aiosqlite.Connection:
    """
    Initialize the database connection with WAL mode and run all pending migrations.
    
    Returns:
        The database connection (also stored globally for use by queries.py)
    """
    global _db

    # Ensure parent directory exists
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    # Open connection
    db = await aiosqlite.connect(db_path)
    db.row_factory = aiosqlite.Row  # Enable column access by name

    # Enable WAL mode — prevents "database is locked" errors under concurrent writes
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    await db.execute("PRAGMA synchronous=NORMAL")  # Safe with WAL, faster than FULL
    await db.commit()

    logger.info(f"Database connected: {db_path} (WAL mode enabled)")

    # Run migrations
    await _run_migrations(db)

    _db = db
    return db


async def _run_migrations(db: aiosqlite.Connection) -> None:
    """
    Run all pending migration .sql files in numeric order.
    Tracks applied migrations in schema_versions table.
    Idempotent: skips already-applied migrations.
    """
    # Ensure schema_versions table exists (bootstraps the migration system itself)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS schema_versions (
            version     INTEGER PRIMARY KEY,
            applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    await db.commit()

    # Get already-applied versions
    async with db.execute("SELECT version FROM schema_versions ORDER BY version") as cursor:
        applied = {row[0] for row in await cursor.fetchall()}

    # Find and sort all migration files
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))

    applied_count = 0
    for migration_file in migration_files:
        # Extract version number from filename (e.g., 001_initial.sql → 1)
        version_str = migration_file.stem.split("_")[0]
        try:
            version = int(version_str)
        except ValueError:
            logger.warning(f"Skipping migration file with non-numeric prefix: {migration_file.name}")
            continue

        if version in applied:
            logger.debug(f"Migration {migration_file.name} already applied, skipping")
            continue

        # Apply migration
        sql = migration_file.read_text(encoding="utf-8")
        logger.info(f"Applying migration: {migration_file.name}")

        # Split on semicolons to handle multi-statement migrations
        # Filter out empty statements
        statements = [s.strip() for s in sql.split(";") if s.strip()]
        for statement in statements:
            try:
                await db.execute(statement)
            except Exception as e:
                logger.error(f"Migration {migration_file.name} failed on statement: {statement[:80]}...")
                raise RuntimeError(f"Migration {version} failed: {e}") from e

        # Record this migration as applied
        await db.execute("INSERT INTO schema_versions (version) VALUES (?)", (version,))
        await db.commit()

        logger.info(f"Migration {migration_file.name} applied successfully")
        applied_count += 1

    if applied_count == 0:
        logger.info("Database schema is up to date (no new migrations)")
    else:
        logger.info(f"Applied {applied_count} new migration(s)")


def get_db() -> aiosqlite.Connection:
    """
    Get the active database connection.
    
    ⚠️ Must only be called from the main event loop process.
    Raises RuntimeError if database has not been initialized.
    """
    if _db is None:
        raise RuntimeError(
            "Database not initialized. Call await initialize_db() first in main.py"
        )
    return _db


async def close_db() -> None:
    """Close the database connection gracefully."""
    global _db
    if _db is not None:
        await _db.close()
        _db = None
        logger.info("Database connection closed")
