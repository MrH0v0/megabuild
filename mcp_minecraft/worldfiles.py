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

        import ctypes
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [
                ('internal', ctypes.c_size_t),
                ('internal_high', ctypes.c_size_t),
                ('offset', wintypes.DWORD),
                ('offset_high', wintypes.DWORD),
                ('event', wintypes.HANDLE),
            ]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        native = wintypes.HANDLE(msvcrt.get_osfhandle(handle.fileno()))
        offset = ctypes.byref(Overlapped())
        if not kernel.LockFileEx(native, 1 if shared else 3, 0, 1, 0, offset):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            if not kernel.UnlockFileEx(native, 0, 1, 0, offset):
                raise ctypes.WinError(ctypes.get_last_error())
    else:
        import fcntl

        fcntl.lockf(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB, 1)
        try:
            yield
        finally:
            fcntl.lockf(handle, fcntl.LOCK_UN, 1)


# POSIX record locks belong to the process. Keep one descriptor open until
# the last local reader leaves, including when checking Java's session.lock.
_active_locks = {}


@contextmanager
def _path_lock(path, mode, shared):
    key = os.path.normcase(str(path.resolve()))
    with _instance_guard:
        entry = _active_locks.get(key)
        if entry is not None:
            if not (shared and entry[0]):
                raise WorldBusyError('Another Minecraft world operation is active.')
            entry[1] += 1
        else:
            with ExitStack() as stack:
                handle = stack.enter_context(path.open(mode))
                try:
                    stack.enter_context(file_lock(handle, shared=shared))
                except OSError as exc:
                    raise WorldBusyError('Another Minecraft world operation is active.') from exc
                entry = _active_locks[key] = [shared, 1, stack.pop_all()]
    try:
        yield
    finally:
        with _instance_guard:
            entry[1] -= 1
            if not entry[1]:
                del _active_locks[key]
                entry[2].close()


@contextmanager
def instance_lock(server_dir, *, shared=False):
    directory = Path(server_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with _path_lock(directory / '.mcb-world-operation.lock', 'a+b', shared):
        yield


@contextmanager
def offline_world(world):
    lock_path = world / 'session.lock'
    if is_link(world) or is_link(lock_path):
        raise ValueError(f'World directory or session lock is a link: {world}')
    with ExitStack() as stack:
        try:
            stack.enter_context(_path_lock(lock_path, 'rb', True))
        except FileNotFoundError:
            pass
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
