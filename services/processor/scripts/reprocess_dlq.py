"""`make reprocess-dlq`: re-publish dead-lettered messages to `ais.raw.v1`.

uv run python services/processor/scripts/reprocess_dlq.py [--error-type X] [--dry-run]
"""

from harbor_processor.reprocess import main

if __name__ == "__main__":
    main()
