"""
Database layer for Telegram Text Extractor Bot.

⚠️ CRITICAL: All functions in this package MUST be called from the main event loop
process ONLY. Never call any database function from ProcessPoolExecutor workers.
Database connections and aiosqlite objects are NOT picklable and will not cross
process boundaries.
"""