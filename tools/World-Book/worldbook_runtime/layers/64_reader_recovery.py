READER_RESTORE_MARKER = "eveos.worldbook.reader-restore.v1\n"


def reader_restore_journal() -> Path:
    return NARRATION_DOCUMENTS_DIR.with_name(".reader-restore-v1")


def reader_restore_reparse(path: Path) -> bool:
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(attributes & 0x400)


def reconcile_reader_restore() -> None:
    """Restore the predecessor after interrupted publication, or finalize a completed promotion."""
    with LOCK:
        journal = reader_restore_journal()
        if not journal.exists() and not journal.is_symlink():
            return
        marker = journal / "owner"
        incoming, previous = journal / "incoming", journal / "previous"
        if (reader_restore_reparse(journal) or reader_restore_reparse(marker) or not marker.is_file()
                or marker.read_text(encoding="utf-8") != READER_RESTORE_MARKER
                or {path.name for path in journal.iterdir()} - {"owner", "incoming", "previous"}):
            raise ValueError("Reader restore journal could not be authenticated. Preserved for recovery.")
        if any(reader_restore_reparse(path) or (path.exists() and not path.is_dir())
               for path in (incoming, previous, NARRATION_DOCUMENTS_DIR)):
            raise ValueError("Reader restore paths contain an unexpected object. Preserved for recovery.")
        if previous.exists():
            if not NARRATION_DOCUMENTS_DIR.exists():
                previous.replace(NARRATION_DOCUMENTS_DIR)
            elif incoming.exists():
                raise ValueError("Reader restore has competing active data. Preserved for recovery.")
        # The owner marker remains visible until both journal payloads are gone.
        # A crash during cleanup can therefore repeat this exact reconciliation.
        for directory in (incoming, previous):
            if directory.exists():
                shutil.rmtree(directory)
        RECOVERY_TEMP_DIR.mkdir(parents=True, exist_ok=True)
        retired = RECOVERY_TEMP_DIR / new_id("reader-restore-retired")
        journal.replace(retired)
        shutil.rmtree(retired)


def reader_library_access(operation):
    @wraps(operation)
    def access(*args, **kwargs):
        with LOCK:
            reconcile_reader_restore()
            return operation(*args, **kwargs)
    return access


def publish_reader_restore(staging: Path) -> str:
    with LOCK:
        reconcile_reader_restore()
        if reader_restore_reparse(NARRATION_DOCUMENTS_DIR) or (
                NARRATION_DOCUMENTS_DIR.exists() and not NARRATION_DOCUMENTS_DIR.is_dir()):
            raise ValueError("Reader library must be an ordinary directory. Preserved for recovery.")
        rollback = archive_current_narration_documents()
        journal = reader_restore_journal()
        (staging / "owner").write_text(READER_RESTORE_MARKER, encoding="utf-8")
        staging.replace(journal)
        try:
            if NARRATION_DOCUMENTS_DIR.exists():
                NARRATION_DOCUMENTS_DIR.replace(journal / "previous")
            (journal / "incoming").replace(NARRATION_DOCUMENTS_DIR)
        except OSError:
            reconcile_reader_restore()
            raise
        reconcile_reader_restore()
        return rollback
