import os
from collections import defaultdict
from datetime import datetime, timezone

from flask import (
    Blueprint, abort, current_app, render_template, request, send_file, url_for,
)

from . import fs
from .auth import login_required
from .db import get_db

bp = Blueprint("notes", __name__)

NOTE_EXT = ".txt"  # added to a new note's name when it has none of NOTE_EXTS
NOTE_EXTS = (".txt", ".md")  # Markdown is shown as plain text too, never rendered
# Notes without tags live here; a tagged note lives in the folder of its first tag
UNCATEGORIZED = "Uncategorized"
MAX_NAME = 128
MAX_TAG = 32
# Shown raw in the view-mode iframe: plain text can't run anything, and the
# sandbox makes sure of it. Framing is allowed only by this app's own pages.
RAW_CSP = "sandbox; default-src 'none'; frame-ancestors 'self'"


def is_partial_request():
    """HTMX swap request, as opposed to a full page load or history restore."""
    return bool(request.headers.get("HX-Request")) and not request.headers.get(
        "HX-History-Restore-Request"
    )


def _root():
    return current_app.config["FROOGLEKEEP_ROOT"]


def _is_note_file(rel):
    return rel.lower().endswith(NOTE_EXTS)


def _note_files():
    return {
        rel: path for path, rel in fs.walk_files(_root(), hide_dotfiles=True)
        if _is_note_file(rel)
    }


def sync():
    """{rel_path: real_path} of every note file, adding rows for new ones.

    Untagged notes lying loose in the top of the root are filed into Uncategorized.
    Rows for files that have gone are kept, so their tags come back if the file does.
    """
    files = _note_files()
    db = get_db()
    known = {r["rel_path"] for r in db.execute("SELECT rel_path FROM notes")}
    now = datetime.now(timezone.utc).isoformat()
    new = sorted(files.keys() - known)
    if new:
        db.executemany("INSERT INTO notes (rel_path, created_at) VALUES (?, ?)",
                       [(rel, now) for rel in new])
        db.commit()
    loose = [
        r for r in db.execute(
            "SELECT id, rel_path FROM notes WHERE id NOT IN (SELECT note_id FROM note_tags)")
        if r["rel_path"] in files and os.sep not in r["rel_path"]
    ]
    moved = False
    for r in loose:
        try:
            move_note(r, UNCATEGORIZED)
            moved = True
        except OSError:
            pass  # e.g. a file named Uncategorized is in the way; leave the note where it is
    return _note_files() if moved else files


def folder_path(folder):
    """Real path of top-level `folder`, created if missing.

    OSError if it can't be: a file is in the way, or it's a symlink (which could
    lead outside the root).
    """
    path = os.path.join(_root(), folder)
    if os.path.lexists(path) and not os.path.isdir(path):
        raise NotADirectoryError(f"“{folder}” is a file, not a folder")
    os.makedirs(path, exist_ok=True)
    if os.path.realpath(path) != path:
        raise NotADirectoryError(f"“{folder}” is a link, not a folder")
    return path


def free_rel_path(folder, name):
    """`folder/name`, or `folder/name (2)` and so on if that's taken on disk or in the DB."""
    stem, ext = os.path.splitext(name)
    db = get_db()
    n = 1
    while True:
        rel = os.path.join(folder, name if n == 1 else f"{stem} ({n}){ext}")
        taken = os.path.lexists(os.path.join(_root(), rel)) or db.execute(
            "SELECT 1 FROM notes WHERE rel_path = ?", (rel,)).fetchone()
        if not taken:
            return rel
        n += 1


def move_note(row, folder):
    """Move note `row`'s file into top-level `folder`; returns its new rel_path.

    Never overwrites: a clashing name gets a " (2)" suffix. Raises OSError when
    the move isn't possible, leaving file and row as they were.
    """
    old = row["rel_path"]
    if os.path.dirname(old) == folder:
        return old
    src = os.path.join(_root(), old)
    if os.path.islink(src):  # moving a relative link would break it
        raise OSError(f"“{old}” is a link, so it can't be moved")
    folder_path(folder)
    rel = free_rel_path(folder, os.path.basename(old))
    os.rename(src, os.path.join(_root(), rel))
    db = get_db()
    db.execute("UPDATE notes SET rel_path = ? WHERE id = ?", (rel, row["id"]))
    db.commit()
    return rel


def tags_of(note_id):
    rows = get_db().execute("SELECT tag FROM note_tags WHERE note_id = ? ORDER BY tag", (note_id,))
    return [r["tag"] for r in rows]


def note_view(row, path):
    st = os.stat(path)
    return {
        "id": row["id"],
        "rel_path": row["rel_path"],
        "name": os.path.basename(row["rel_path"]),
        "tags": tags_of(row["id"]),
        "size": st.st_size,
        "mtime": st.st_mtime,
        "version": str(st.st_mtime_ns),
    }


def matches(terms, rel_path, tags):
    """Every search term must appear in the file name or in one of the tags."""
    name = rel_path.lower()
    return all(t in name or any(t in tag for tag in tags) for t in terms)


def search(query):
    files = sync()
    db = get_db()
    tags = defaultdict(list)
    for r in db.execute("SELECT note_id, tag FROM note_tags ORDER BY tag"):
        tags[r["note_id"]].append(r["tag"])
    terms = query.lower().split()
    found = []
    for row in db.execute("SELECT id, rel_path FROM notes"):
        if row["rel_path"] in files and matches(terms, row["rel_path"], tags[row["id"]]):
            found.append(note_view(row, files[row["rel_path"]]))
    found.sort(key=lambda n: n["rel_path"].lower())
    return found


def get_note(note_id):
    """(row, real_path) for a note whose file still exists, otherwise 404."""
    row = get_db().execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        abort(404)
    path = fs.resolve(_root(), row["rel_path"])
    if not os.path.isfile(path) or fs.is_hidden(fs.relative(_root(), path)):
        abort(404)
    return row, path


def normalize_tag(raw):
    """Lowercase with single spaces; None when empty, too long, or unusable as a
    URL segment or folder name (tags become folders, see move_note)."""
    tag = " ".join(raw.split()).lower()
    if (
        not tag or len(tag) > MAX_TAG or tag.startswith(".") or any(c in tag for c in "/\\")
        or any(c < " " or c == "\x7f" for c in tag)
    ):
        return None
    return tag


TAG_RULES = ("Tags can't contain “/” or “\\”, start with a dot, "
             f"or be longer than {MAX_TAG} characters.")


def parse_tags(raw):
    """Normalised tags from comma-separated `raw`, in typed order; None if any is unusable."""
    tags = [normalize_tag(t) for t in raw.split(",") if t.strip()]
    return None if None in tags else tags


def render_view(note_id):
    row, path = get_note(note_id)
    return render_template("partials/_note_view.html", note=note_view(row, path))


def render_edit(note_id, content=None, error=None):
    row, path = get_note(note_id)
    note = note_view(row, path)
    if content is None:
        try:
            with open(path, encoding="utf-8", newline="") as f:
                content = f.read()
        except UnicodeDecodeError:
            error = "This file isn't UTF-8 text, so it can't be edited here."
    return render_template("partials/_note_edit.html", note=note, content=content, error=error)


def render_tags(note_id, error=None, moved=False, removed_dirs=()):
    row, path = get_note(note_id)
    return render_template("partials/_tags.html", note=note_view(row, path), tag_error=error,
                           moved=moved, removed_dirs=removed_dirs)


# ---- list ------------------------------------------------------------------

@bp.get("/")
@login_required
def index():
    q = request.args.get("q", "").strip()
    context = {"q": q, "notes": search(q)}
    template = "partials/_listing.html" if is_partial_request() else "notes.html"
    return render_template(template, **context)


# ---- create ----------------------------------------------------------------

def _new_form(name="", error=None, tags=""):
    if name.lower().endswith(NOTE_EXT):  # shown beside the box already
        name = name[:-len(NOTE_EXT)]
    return render_template("partials/_note_new.html", name=name, tags=tags, error=error,
                           max_name=MAX_NAME)


@bp.get("/notes/new")
@login_required
def new():
    return _new_form()


@bp.post("/notes")
@login_required
def create():
    name = request.form.get("name", "").strip()
    raw_tags = request.form.get("tags", "").strip()
    if name and not _is_note_file(name):
        name += NOTE_EXT
    if (
        not name or len(name) > MAX_NAME or name.startswith(".")
        or any(c in name for c in "/\\") or any(c < " " or c == "\x7f" for c in name)
    ):
        return _new_form(name, "Use a plain file name: no slashes, not starting with a dot.",
                         raw_tags)
    tags = parse_tags(raw_tags)
    if tags is None:
        return _new_form(name, TAG_RULES, raw_tags)
    # Filed like any note: in its first tag's folder, or Uncategorized without tags
    folder = tags[0] if tags else UNCATEGORIZED
    rel = os.path.join(folder, name)
    try:
        path = os.path.join(folder_path(folder), name)
    except OSError as e:
        return _new_form(name, f"Couldn't create the note: {e}", raw_tags)
    try:
        with open(path, "x", encoding="utf-8"):
            pass
    except FileExistsError:
        return _new_form(name, f"“{folder}” already has a file with that name.", raw_tags)
    sync()
    db = get_db()
    note_id = db.execute("SELECT id FROM notes WHERE rel_path = ?", (rel,)).fetchone()["id"]
    db.executemany("INSERT OR IGNORE INTO note_tags (note_id, tag) VALUES (?, ?)",
                   [(note_id, t) for t in tags])
    db.commit()
    return render_edit(note_id)


# ---- view / edit -----------------------------------------------------------

@bp.get("/notes/<int:note_id>")
@login_required
def view(note_id):
    return render_view(note_id)


@bp.get("/notes/<int:note_id>/raw")
@login_required
def raw(note_id):
    """The file itself as plain text, for the browser to display as it is."""
    _row, path = get_note(note_id)
    # Flask adds "; charset=utf-8" to text types
    resp = send_file(path, mimetype="text/plain", conditional=True)
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Content-Security-Policy"] = RAW_CSP
    resp.cache_control.no_cache = True  # revalidate, so a saved edit shows at once
    return resp


@bp.get("/notes/<int:note_id>/edit")
@login_required
def edit(note_id):
    return render_edit(note_id)


@bp.put("/notes/<int:note_id>")
@login_required
def save(note_id):
    _row, path = get_note(note_id)
    content = request.form.get("content")
    if content is None:
        abort(400)
    # Browsers submit textarea line breaks as CRLF; store them as typed (LF)
    content = content.replace("\r\n", "\n")
    if request.form.get("version") != str(os.stat(path).st_mtime_ns):
        # Changed on disk since the editor opened. Keep the user's text; the form
        # now carries the new version, so saving again overwrites deliberately.
        return render_edit(note_id, content, "This file changed since you opened it. "
                           "Save again to overwrite it, or switch to View to see the other version.")
    fs.write_atomic(path, content.encode("utf-8"))
    return render_view(note_id)


@bp.delete("/notes/<int:note_id>")
@login_required
def delete(note_id):
    """Delete the note's file and row (its tags go with it), then tidy empty folders."""
    row, _path = get_note(note_id)
    rel = row["rel_path"]
    try:
        os.unlink(os.path.join(_root(), rel))  # a symlinked note loses the link, not its target
    except OSError as e:
        return render_template("partials/_note_deleted.html", error=f"{rel}: {e.strerror}")
    db = get_db()
    db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    db.commit()
    return render_template("partials/_note_deleted.html", rel_path=rel,
                           removed_dirs=fs.remove_empty_dirs(_root()))


# ---- tags ------------------------------------------------------------------

@bp.post("/notes/<int:note_id>/tags")
@login_required
def add_tags(note_id):
    row, _path = get_note(note_id)
    tags = parse_tags(request.form.get("tags", ""))
    if tags is None:
        return render_tags(note_id, TAG_RULES)
    moved = False
    if tags and not tags_of(note_id):
        # The note's first tag: file it in that tag's folder, before tagging, so a
        # failed move leaves the note untagged and where it was
        try:
            moved = move_note(row, tags[0]) != row["rel_path"]
        except OSError as e:
            return render_tags(note_id, f"Couldn't move the note into “{tags[0]}”: {e}")
    db = get_db()
    db.executemany("INSERT OR IGNORE INTO note_tags (note_id, tag) VALUES (?, ?)",
                   [(note_id, t) for t in tags])
    db.commit()
    return render_tags(note_id, moved=moved)


@bp.delete("/notes/<int:note_id>/tags/<tag>")
@login_required
def remove_tag(note_id, tag):
    row, _path = get_note(note_id)
    current = tags_of(note_id)
    if tag not in current:
        return render_tags(note_id)
    remaining = [t for t in current if t != tag]  # sorted, see tags_of
    moved = False
    if os.path.dirname(row["rel_path"]) == tag or not remaining:
        # Losing the tag it's filed under: refile under the alphabetically first
        # tag left, or Uncategorized if none. Done before untagging, so a failed
        # move leaves everything as it was.
        folder = remaining[0] if remaining else UNCATEGORIZED
        try:
            moved = move_note(row, folder) != row["rel_path"]
        except OSError as e:
            return render_tags(note_id, f"Couldn't move the note into “{folder}”: {e}")
    db = get_db()
    db.execute("DELETE FROM note_tags WHERE note_id = ? AND tag = ?", (note_id, tag))
    db.commit()
    # Housekeeping: a move can leave the old tag folder (or any other) empty
    return render_tags(note_id, moved=moved, removed_dirs=fs.remove_empty_dirs(_root()))


@bp.get("/tags")
@login_required
def tags():
    """Every tag in use, with its note count; the search here looks at tags only."""
    q = request.args.get("q", "").strip()
    files = sync()
    counts = defaultdict(int)
    rows = get_db().execute(
        "SELECT n.rel_path, t.tag FROM note_tags t JOIN notes n ON n.id = t.note_id"
    )
    for r in rows:
        if r["rel_path"] in files:  # notes whose file has gone don't count
            counts[r["tag"]] += 1
    terms = q.lower().split()
    found = [(tag, n) for tag, n in sorted(counts.items()) if all(t in tag for t in terms)]
    template = "partials/_tag_listing.html" if is_partial_request() else "tags.html"
    return render_template(template, q=q, tags=found)


@bp.app_template_global()
def known_tags():
    """Every tag in use, sorted, for Tab completion in the tag box."""
    return [r["tag"] for r in get_db().execute("SELECT DISTINCT tag FROM note_tags ORDER BY tag")]


@bp.app_template_global()
def raw_url(note):
    # The version busts the iframe's cached copy after an edit
    return url_for("notes.raw", note_id=note["id"], v=note["version"])
