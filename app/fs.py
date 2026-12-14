"""Filesystem access confined to a root directory.

Only plain os calls are used, so this works on any filesystem the OS can mount.
"""
import os
import stat
import tempfile

from flask import abort


def is_within(root, path):
    """True if `path` is `root` or lies beneath it. Both must be real paths."""
    return os.path.commonpath([root, path]) == root


def resolve(root, rel):
    """Resolve `rel` under `root`, following symlinks, or abort with 404.

    Rejects `..` traversal, absolute paths and symlinks that escape `root`.
    """
    real_root = os.path.realpath(root)
    try:
        target = os.path.realpath(os.path.join(real_root, rel or ""))
    except ValueError:  # e.g. embedded NUL byte
        abort(404)
    if not is_within(real_root, target) or not os.path.exists(target):
        abort(404)
    return target


def relative(root, path):
    """Path of `path` relative to `root`, with "" for the root itself."""
    rel = os.path.relpath(path, os.path.realpath(root))
    return "" if rel == "." else rel


def is_hidden(rel):
    """True if any component of relative path `rel` is a dotfile or dot-directory."""
    return any(part.startswith(".") for part in rel.split(os.sep))


def walk_files(root, hide_dotfiles=False):
    """Yield (absolute_path, relative_name) for every file under `root`.

    Symlinked directories are not descended into; symlinked files are only
    included when they resolve inside `root`. With `hide_dotfiles`, dotfiles,
    dot-directories and symlinks to them are left out.
    """
    real_root = os.path.realpath(root)
    for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
        if hide_dotfiles:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]
        for name in filenames:
            full = os.path.join(dirpath, name)
            target = os.path.realpath(full)
            if hide_dotfiles and is_hidden(relative(real_root, target)):
                continue
            if is_within(real_root, target) and os.path.isfile(target):
                yield target, os.path.relpath(full, real_root)


def write_atomic(path, data):
    """Replace file `path` with bytes `data`, keeping its permissions.

    Written to a hidden temp file beside it and renamed over it, so a crash or
    full disk never leaves a half-written note. `path` must be a real path.
    """
    directory, name = os.path.split(path)
    mode = stat.S_IMODE(os.stat(path).st_mode)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def remove_empty_dirs(root):
    """Delete every empty folder under `root`, deepest first; returns their relative paths.

    Only truly empty folders go (os.rmdir refuses anything else), so no file is
    ever deleted. Dot-folders, what's inside them, symlinks and `root` itself are
    left alone.
    """
    real_root = os.path.realpath(root)
    found = []
    for dirpath, dirnames, _files in os.walk(real_root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        found.extend(os.path.join(dirpath, d) for d in dirnames)
    removed = []
    for path in reversed(found):  # children before their parents
        try:
            os.rmdir(path)
        except OSError:  # not empty (or vanished meanwhile)
            continue
        removed.append(relative(real_root, path))
    return removed
