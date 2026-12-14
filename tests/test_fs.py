import os

import pytest
from werkzeug.exceptions import NotFound

from app import fs


def test_resolve_inside(data_root):
    assert fs.resolve(data_root, "sub/deep.TXT") == str(data_root / "sub" / "deep.TXT")
    assert fs.resolve(data_root, "") == str(data_root)


@pytest.mark.parametrize("rel", ["..", "../outside/escape.txt", "sub/../../outside",
                                 "/etc/passwd", "escape.txt", "missing", "a\x00.txt"])
def test_resolve_rejects(data_root, rel):
    with pytest.raises(NotFound):
        fs.resolve(data_root, rel)


def test_walk_files(data_root):
    names = sorted(rel for _, rel in fs.walk_files(data_root))
    assert names == [".hidden/inside.txt", ".secret.txt", "Uncategorized/groceries.txt",
                     "Uncategorized/work-ideas.txt", "photo.png", "sub/deep.TXT",
                     "to-hidden.txt"]  # never escape.txt


def test_walk_files_hides_dotfiles(data_root):
    names = sorted(rel for _, rel in fs.walk_files(data_root, hide_dotfiles=True))
    assert names == ["Uncategorized/groceries.txt", "Uncategorized/work-ideas.txt", "photo.png",
                     "sub/deep.TXT"]


def test_write_atomic_keeps_mode(data_root):
    path = data_root / "Uncategorized" / "groceries.txt"
    os.chmod(path, 0o640)
    fs.write_atomic(str(path), b"bread\n")
    assert path.read_bytes() == b"bread\n"
    assert os.stat(path).st_mode & 0o777 == 0o640
    assert not [p for p in os.listdir(data_root / "Uncategorized") if p.endswith(".tmp")]


def test_write_atomic_cleans_up_on_failure(data_root, monkeypatch):
    def fail(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(fs.os, "replace", fail)
    with pytest.raises(OSError):
        fs.write_atomic(str(data_root / "Uncategorized" / "groceries.txt"), b"lost")
    assert (data_root / "Uncategorized" / "groceries.txt").read_text() == "milk\neggs\n"
    assert not [p for p in os.listdir(data_root / "Uncategorized") if p.endswith(".tmp")]


def test_remove_empty_dirs(data_root, tmp_path):
    (data_root / "a" / "b" / "c").mkdir(parents=True)   # nested: all go, deepest first
    (data_root / "keep").mkdir()
    (data_root / "keep" / "photo.png").write_bytes(b"x")  # not a note, but still a file
    (data_root / "hidden-only").mkdir()
    (data_root / "hidden-only" / ".stfolder").mkdir()     # holds a dot-folder: kept
    (data_root / ".git" / "empty").mkdir(parents=True)    # inside a dot-folder: untouched
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", data_root / "link")  # symlink to an empty dir: kept
    removed = fs.remove_empty_dirs(data_root)
    assert removed == ["a/b/c", "a/b", "a"]
    for kept in ["keep/photo.png", "hidden-only/.stfolder", ".git/empty", "link", "sub",
                 "Uncategorized"]:
        assert os.path.lexists(data_root / kept)
    assert (tmp_path / "elsewhere").is_dir() and data_root.is_dir()
    assert fs.remove_empty_dirs(data_root) == []
