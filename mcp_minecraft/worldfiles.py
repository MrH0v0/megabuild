"""Local world copies and their file locks."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile
from threading import Lock


_instance_guard = Lock()
JOB_WORLD_MARKER = '.mcb-job-world-id'


class WorldBusyError(OSError):
    """Another MCB operation is using the world."""


def leaf_name(name, label):
    if not isinstance(name, str) or not name or name in ('.', '..') or any(c in name for c in '/\\:\0'):
        raise ValueError(f'{label} must be a single folder name')
    if os.name == 'nt' and name.rstrip(' .') != name:
        raise ValueError(f'{label} must not end in a dot or space on Windows')
    return name


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT != 0
    )


@contextmanager
def file_lock(handle, *, shared):
    if os.name == 'nt':
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBRLCK if shared else msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.lockf(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB, 1)
        try:
            yield
        finally:
            fcntl.lockf(handle, fcntl.LOCK_UN, 1)


@contextmanager
def instance_lock(server_dir):
    directory = Path(server_dir)
    directory.mkdir(parents=True, exist_ok=True)
    message = 'Another Minecraft world operation is active. Retry after it finishes.'
    if not _instance_guard.acquire(blocking=False):
        raise WorldBusyError(message)
    try:
        with (directory / '.mcb-world-operation.lock').open('a+b') as lock, ExitStack() as stack:
            try:
                stack.enter_context(file_lock(lock, shared=False))
            except OSError as exc:
                raise WorldBusyError(message) from exc
            yield
    finally:
        _instance_guard.release()


@contextmanager
def offline_world(world):
    lock_path = world / 'session.lock'
    if is_link(world) or is_link(lock_path):
        raise ValueError(f'World directory or session lock is a link: {world}')
    try:
        handle = lock_path.open('rb')
    except FileNotFoundError:
        # Archived worlds can omit the lock. A read-only copy must not create it.
        yield
        return
    with handle, file_lock(handle, shared=True):
        yield


def copy_world(src, dst):
    def ignore(directory, names):
        for name in names:
            if is_link(Path(directory, name)):
                raise ValueError(f'Linked world entry cannot be copied: {Path(directory, name)}')
        return {'session.lock', JOB_WORLD_MARKER}.intersection(names)

    with offline_world(src):
        shutil.copytree(src, dst, ignore=ignore)


def publish_world(stage, destination, backup):
    """Publish a prepared copy, restoring the previous directory if the rename fails."""
    if is_link(destination):
        raise ValueError(f'World destination is a link: {destination}')
    if backup is not None:
        with offline_world(destination):
            pass  # Windows cannot rename a directory while its lock file is open.
        destination.rename(backup)
    try:
        stage.rename(destination)
    except OSError as publish_error:
        if backup is not None:
            try:
                if os.path.lexists(destination):
                    raise FileExistsError(destination)
                backup.rename(destination)
            except OSError as restore_error:
                raise OSError(f'Could not publish or restore {destination}. '
                              f'The previous world is at {backup}: {restore_error}') from publish_error
        raise


def atomic_write(path, data):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}-', suffix='.partial', delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
