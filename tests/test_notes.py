import errno
import json
import os

import pytest

from app import notes

HX = {"HX-Request": "true"}


def names(html):
    """Note paths listed in a page, in order."""
    return [p.split('title="')[1].split('"')[0] for p in html.split('class="note-link"')[1:]]


def listed(client, q=""):
    return names(client.get("/", query_string={"q": q}, headers=HX).get_data(as_text=True))


def add_tags(client, note, tags):
    return client.post(f"/notes/{note}/tags", data={"tags": tags})


# ---- listing and search ----------------------------------------------------

G = "Uncategorized/groceries.txt"
W = "Uncategorized/work-ideas.txt"


def test_lists_only_visible_txt_notes(auth_client):
    page = auth_client.get("/").get_data(as_text=True)
    assert "<html" in page and 'id="note-dialog"' in page
    # Sorted by path; no .png, dotfiles, dot-folders, or symlinks leaving the root or into dotfiles
    assert names(page) == ["sub/deep.TXT", G, W]


def test_markdown_files_are_notes(auth_client, data_root, note_id):
    (data_root / "sub" / "readme.md").write_text("# Title\n")
    (data_root / "loose.MD").write_text("x")
    (data_root / "sub" / "notes.markdown").write_text("not one")
    assert listed(auth_client) == ["sub/deep.TXT", "sub/readme.md", G, "Uncategorized/loose.MD", W]
    html = auth_client.get("/", headers=HX).get_data(as_text=True)
    assert '<span class="stem">readme</span></a>' in html
    resp = auth_client.get(f"/notes/{note_id('sub/readme.md')}/raw")
    assert resp.mimetype == "text/plain" and resp.data == b"# Title\n"  # shown raw, not rendered


def test_list_shows_bare_names(auth_client, data_root):
    (data_root / "Uncategorized" / "v1.2 notes.txt").write_text("x")
    html = auth_client.get("/").get_data(as_text=True)
    assert '<span class="stem">groceries</span></a>' in html
    assert '<span class="stem">deep</span></a>' in html  # sub/deep.TXT
    assert '<span class="stem">v1.2 notes</span></a>' in html  # only the extension goes
    assert 'title="Uncategorized/groceries.txt"' in html  # full path on hover
    assert ">Uncategorized/" not in html and "groceries.txt<" not in html


def test_partial_and_history_restore(auth_client):
    partial = auth_client.get("/", headers=HX).get_data(as_text=True)
    assert "<html" not in partial and G in partial
    restore = auth_client.get("/", headers={**HX, "HX-History-Restore-Request": "true"})
    assert b"<html" in restore.data


def test_new_files_in_subfolders_show_up_in_place(auth_client, data_root):
    (data_root / "sub" / "later.txt").write_text("hi")
    assert "sub/later.txt" in listed(auth_client)
    assert (data_root / "sub" / "later.txt").exists()


def test_loose_untagged_files_are_filed_in_uncategorized(auth_client, data_root):
    (data_root / "loose.txt").write_text("hi")
    (data_root / "groceries.txt").write_text("another list")  # clashes with Uncategorized's
    found = listed(auth_client)
    assert "Uncategorized/loose.txt" in found and "Uncategorized/groceries (2).txt" in found
    assert not (data_root / "loose.txt").exists()
    assert (data_root / "Uncategorized" / "groceries (2).txt").read_text() == "another list"
    assert (data_root / G).read_text() == "milk\neggs\n"


def test_loose_tagged_file_stays(app, auth_client, data_root):
    from app.db import get_db
    (data_root / "kept.txt").write_text("hi")
    with app.app_context():
        db = get_db()
        cur = db.execute("INSERT INTO notes (rel_path, created_at) VALUES ('kept.txt', 'x')")
        db.execute("INSERT INTO note_tags VALUES (?, 'misc')", (cur.lastrowid,))
        db.commit()
    assert "kept.txt" in listed(auth_client)


def test_loose_files_stay_when_uncategorized_is_blocked(auth_client, data_root):
    os.rename(data_root / "Uncategorized", data_root / "old")
    (data_root / "Uncategorized").write_text("a file in the way")
    (data_root / "loose.txt").write_text("hi")
    os.symlink("sub/deep.TXT", data_root / "link.txt")  # links are never moved either
    found = listed(auth_client)
    assert "loose.txt" in found and "link.txt" in found


def test_search_by_name(auth_client):
    assert listed(auth_client, "GROC") == [G]
    assert listed(auth_client, "sub/") == ["sub/deep.TXT"]  # the folder is part of the name
    assert listed(auth_client, "nothing-like-it") == []


def test_search_by_tag_and_name_returns_both(auth_client, note_id):
    add_tags(auth_client, note_id(W), "work, errands")
    assert listed(auth_client, "errand") == ["work/work-ideas.txt"]  # by tag only
    add_tags(auth_client, note_id("sub/deep.TXT"), "kitchen, groceries")
    # "groc" matches one note's tag and the other's file name
    assert listed(auth_client, "groc") == ["kitchen/deep.TXT", G]


def test_search_terms_all_must_match(auth_client, note_id):
    add_tags(auth_client, note_id(G), "weekly")
    assert listed(auth_client, "groc weekly") == ["weekly/groceries.txt"]
    assert listed(auth_client, "groc monthly") == []


def test_empty_messages(auth_client, data_root):
    assert "No notes match “zzz”" in auth_client.get("/?q=zzz").get_data(as_text=True)
    for path in data_root.rglob("*"):
        if path.is_file() or path.is_symlink():
            path.unlink()
    assert "No notes yet" in auth_client.get("/").get_data(as_text=True)


def test_search_page_title_and_value(auth_client):
    page = auth_client.get("/?q=%22quoted%22").get_data(as_text=True)
    assert 'value="&#34;quoted&#34;"' in page
    assert "<title>&#34;quoted&#34; · FroogleKeep</title>" in page


def test_tags_shown_in_listing(auth_client, note_id):
    add_tags(auth_client, note_id(G), "food")
    page = auth_client.get("/").get_data(as_text=True)
    assert '<a class="tag" href="/?q=food">food</a>' in page


def test_vanished_file_keeps_tags(auth_client, note_id, data_root):
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    os.rename(data_root / "food" / "groceries.txt", data_root / "away")
    assert listed(auth_client, "food") == []
    assert auth_client.get(f"/notes/{nid}").status_code == 404
    os.rename(data_root / "away", data_root / "food" / "groceries.txt")
    assert listed(auth_client, "food") == ["food/groceries.txt"]


# ---- view ------------------------------------------------------------------

def test_view_dialog(auth_client, note_id):
    nid = note_id(G)
    html = auth_client.get(f"/notes/{nid}").get_data(as_text=True)
    assert '<iframe class="note-frame" src="/notes/' in html
    assert f'/notes/{nid}/raw?v=' in html
    assert '<a class="button primary" href="/notes/' in html and ">View in browser</a>" in html
    assert 'aria-pressed="true"' in html
    assert "tag-editor" not in html and "No tags" not in html and "Tags:" not in html  # untagged


def test_tags_only_in_edit(auth_client, note_id):
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    add_tags(auth_client, nid, "weekly list")
    view = auth_client.get(f"/notes/{nid}").get_data(as_text=True)
    assert "tag-editor" not in view and 'class="tag' not in view  # no pills, no editing
    assert " · Tags: food, weekly list</p>" in view  # just their names, in the grey line
    edit_html = auth_client.get(f"/notes/{nid}/edit").get_data(as_text=True)
    assert "Tags: food" not in edit_html  # Edit shows the editor instead
    edit_html = auth_client.get(f"/notes/{nid}/edit").get_data(as_text=True)
    assert '<div class="tag-editor">' in edit_html and ">food<" in edit_html


def test_raw_is_plain_text(auth_client, note_id):
    resp = auth_client.get(f"/notes/{note_id(G)}/raw")
    assert resp.data == b"milk\neggs\n"
    assert resp.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert resp.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert resp.headers["Content-Security-Policy"].startswith("sandbox;")
    assert "frame-ancestors 'self'" in resp.headers["Content-Security-Policy"]
    assert "no-cache" in resp.headers["Cache-Control"]
    assert "attachment" not in resp.headers.get("Content-Disposition", "")


@pytest.mark.parametrize("url", ["/notes/999", "/notes/999/raw", "/notes/999/edit", "/notes/abc"])
def test_unknown_note(auth_client, url):
    assert auth_client.get(url).status_code == 404


def test_note_that_became_a_directory(auth_client, note_id, data_root):
    nid = note_id(G)
    os.unlink(data_root / G)
    os.mkdir(data_root / G)
    assert auth_client.get(f"/notes/{nid}").status_code == 404


def test_note_that_became_a_symlink_to_a_dotfile(auth_client, note_id, data_root):
    nid = note_id(G)
    os.unlink(data_root / G)
    os.symlink(data_root / ".secret.txt", data_root / G)
    assert auth_client.get(f"/notes/{nid}/raw").status_code == 404


# ---- edit ------------------------------------------------------------------

def edit_form(client, nid):
    html = client.get(f"/notes/{nid}/edit").get_data(as_text=True)
    version = html.split('name="version" value="')[1].split('"')[0]
    return html, version


def test_edit_dialog(auth_client, note_id, data_root):
    (data_root / "lead.txt").write_text("\nstarts with a blank line <b>")
    auth_client.get("/")  # registers the new file, filing it in Uncategorized
    nid = note_id("Uncategorized/lead.txt")
    html, _ = edit_form(auth_client, nid)
    # The newline after <textarea> is eaten by the parser, so the note's own one survives
    assert '<textarea name="content"' in html
    assert '>\n\nstarts with a blank line &lt;b&gt;</textarea>' in html
    assert "data-leave-editor" in html


def test_save(auth_client, note_id, data_root):
    nid = note_id(G)
    _, version = edit_form(auth_client, nid)
    resp = auth_client.put(f"/notes/{nid}", data={"content": "bread\r\nbutter\r\n", "version": version})
    assert resp.status_code == 200 and b"note-frame" in resp.data  # back to view mode
    assert (data_root / G).read_bytes() == b"bread\nbutter\n"


def test_save_unicode(auth_client, note_id, data_root):
    nid = note_id(G)
    _, version = edit_form(auth_client, nid)
    auth_client.put(f"/notes/{nid}", data={"content": "café ☕", "version": version})
    assert (data_root / G).read_text(encoding="utf-8") == "café ☕"
    assert auth_client.get(f"/notes/{nid}/raw").data == "café ☕".encode()


def test_save_conflict_keeps_text_then_overwrites(auth_client, note_id, data_root):
    nid = note_id(G)
    _, version = edit_form(auth_client, nid)
    path = data_root / G
    path.write_text("changed elsewhere")
    os.utime(path, ns=(1, 1))  # make sure the version differs
    resp = auth_client.put(f"/notes/{nid}", data={"content": "mine", "version": version})
    html = resp.get_data(as_text=True)
    assert "changed since you opened it" in html and ">\nmine</textarea>" in html
    assert path.read_text() == "changed elsewhere"
    new_version = html.split('name="version" value="')[1].split('"')[0]
    auth_client.put(f"/notes/{nid}", data={"content": "mine", "version": new_version})
    assert path.read_text() == "mine"


def test_save_without_content(auth_client, note_id):
    assert auth_client.put(f"/notes/{note_id(G)}", data={}).status_code == 400


def test_non_utf8_is_view_only(auth_client, data_root):
    (data_root / "latin1.txt").write_bytes("caf\xe9".encode("latin-1"))
    page = auth_client.get("/").get_data(as_text=True)
    nid = page.split('title="Uncategorized/latin1.txt"')[1].split('hx-get="/notes/')[1].split('"')[0]
    html = auth_client.get(f"/notes/{nid}/edit").get_data(as_text=True)
    assert "UTF-8 text, so it can" in html and "<textarea" not in html
    assert auth_client.get(f"/notes/{nid}/raw").data == b"caf\xe9"


# ---- delete ----------------------------------------------------------------

def test_delete_button_in_edit_only(auth_client, note_id, data_root):
    nid = note_id(G)
    assert "hx-delete" not in auth_client.get(f"/notes/{nid}").get_data(as_text=True)  # not in View
    (data_root / "latin1.txt").write_bytes(b"caf\xe9")  # Edit without an editor still has it
    listed(auth_client)
    raw_edit = auth_client.get(f"/notes/{note_id('Uncategorized/latin1.txt')}/edit").get_data(as_text=True)
    assert "isn" in raw_edit and 'class="danger push"' in raw_edit
    html = auth_client.get(f"/notes/{nid}/edit").get_data(as_text=True)
    assert f'class="danger' in html and f'hx-delete="/notes/{nid}"' in html
    assert "hx-confirm=\"Delete Uncategorized/groceries.txt? The file is removed from disk" in html
    # Not in the list itself: deleting only happens from a note's dialog
    assert "hx-delete" not in auth_client.get("/").get_data(as_text=True)


def test_editor_actions_sit_outside_the_form(auth_client, note_id):
    html = auth_client.get(f"/notes/{note_id(G)}/edit").get_data(as_text=True)
    form = html.split('<form id="note-editor-form"')[1].split("</form>")[0]
    assert "hx-delete" not in form  # so DELETE never carries the note's text
    assert '<button type="submit" form="note-editor-form" class="primary">Save</button>' in html


def test_delete_note(app, auth_client, note_id, data_root):
    nid = note_id(G)
    add_tags(auth_client, nid, "food")  # now food/groceries.txt, the only thing in food/
    html = auth_client.delete(f"/notes/{nid}").get_data(as_text=True)
    assert "Note deleted" in html and "food/groceries.txt" in html
    assert "Removed empty folder: food" in html
    assert not (data_root / "food").exists()
    assert "food/groceries.txt" not in listed(auth_client)
    assert auth_client.get(f"/notes/{nid}").status_code == 404
    from app.db import get_db
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM note_tags").fetchone()[0] == 0
    assert tag_rows(auth_client.get("/tags").get_data(as_text=True)) == []


def test_delete_keeps_folders_that_still_hold_files(auth_client, note_id, data_root):
    html = auth_client.delete(f"/notes/{note_id(G)}").get_data(as_text=True)
    assert "Removed empty" not in html
    assert (data_root / W).exists()


def test_delete_linked_note_keeps_its_target(auth_client, note_id, data_root):
    os.symlink("deep.TXT", data_root / "sub" / "link.txt")
    listed(auth_client)
    auth_client.delete(f"/notes/{note_id('sub/link.txt')}")
    assert not os.path.lexists(data_root / "sub" / "link.txt")
    assert (data_root / "sub" / "deep.TXT").read_text() == "deep"


def test_delete_failure_changes_nothing(auth_client, note_id, data_root, monkeypatch):
    nid = note_id(G)

    # Simulated rather than via chmod: CI runs tests as root, which ignores permissions
    def denied(path):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path)
    monkeypatch.setattr(notes.os, "unlink", denied)
    html = auth_client.delete(f"/notes/{nid}").get_data(as_text=True)
    monkeypatch.undo()
    assert "Couldn't delete" in html and "Permission denied" in html
    assert (data_root / G).exists() and auth_client.get(f"/notes/{nid}").status_code == 200


def test_delete_unknown_note(auth_client):
    assert auth_client.delete("/notes/999").status_code == 404


# ---- create ----------------------------------------------------------------

def test_new_form(auth_client):
    html = auth_client.get("/notes/new").get_data(as_text=True)
    assert 'name="name"' in html and 'hx-post="/notes"' in html
    assert '.txt</span>' in html and "Or type .md" in html and 'placeholder="shopping-list"' in html


@pytest.mark.parametrize("typed, shown", [("groceries", "groceries"), ("groceries.txt", "groceries"),
                                          (".Groceries.TXT", ".Groceries")])
def test_new_form_redisplays_name_without_txt(auth_client, typed, shown):
    html = auth_client.post("/notes", data={"name": typed}).get_data(as_text=True)
    assert "already has a file" in html or "plain file name" in html
    assert f'value="{shown}"' in html


@pytest.mark.parametrize("name, file", [("shopping", "shopping.txt"), ("  Plan.TXT ", "Plan.TXT"),
                                        ("todo.md", "todo.md"),
                                        ("README.MD", "README.MD"), ("v1.md.bak", "v1.md.bak.txt")])
def test_create_in_uncategorized(auth_client, data_root, name, file):
    html = auth_client.post("/notes", data={"name": name}).get_data(as_text=True)
    assert (data_root / "Uncategorized" / file).read_text() == ""
    assert "<textarea" in html  # straight into edit mode
    assert f"Uncategorized/{file}" in listed(auth_client)


def test_create_makes_uncategorized(auth_client, data_root):
    os.rename(data_root / "Uncategorized", data_root / "old")
    auth_client.post("/notes", data={"name": "first"})
    assert (data_root / "Uncategorized" / "first.txt").exists()


@pytest.mark.parametrize("blocker, message", [("file", "is a file"), ("link", "is a link")])
def test_create_when_uncategorized_is_blocked(auth_client, data_root, tmp_path, blocker, message):
    os.rename(data_root / "Uncategorized", data_root / "old")
    if blocker == "file":
        (data_root / "Uncategorized").write_text("x")
    else:
        os.symlink(tmp_path / "outside", data_root / "Uncategorized")
    html = auth_client.post("/notes", data={"name": "first"}).get_data(as_text=True)
    assert "Couldn&#39;t create the note" in html and message in html
    assert not (tmp_path / "outside" / "first.txt").exists()


def test_create_with_tags_files_in_first_tag(app, auth_client, data_root):
    html = auth_client.post("/notes", data={"name": "plan", "tags": " Work , someday,work"}).get_data(as_text=True)
    assert (data_root / "work" / "plan.txt").read_text() == ""
    assert not (data_root / "Uncategorized" / "plan.txt").exists()
    assert "<textarea" in html and ">work<" in html and ">someday<" in html  # edit mode, tagged
    assert listed(auth_client, "someday") == ["work/plan.txt"]


def test_create_into_existing_tag_folder_clash(auth_client, data_root):
    (data_root / "food").mkdir()
    (data_root / "food" / "list.txt").write_text("theirs")
    html = auth_client.post("/notes", data={"name": "list", "tags": "food"}).get_data(as_text=True)
    assert "“food” already has a file with that name" in html
    assert 'value="food"' in html and 'value="list"' in html  # what was typed is kept
    assert (data_root / "food" / "list.txt").read_text() == "theirs"


@pytest.mark.parametrize("tags", ["a/b", ".hidden", "x" * 33])
def test_create_with_bad_tags(auth_client, data_root, tags):
    html = auth_client.post("/notes", data={"name": "plan", "tags": tags}).get_data(as_text=True)
    assert "start with a dot" in html
    assert not list(data_root.rglob("plan.txt"))


def test_create_bad_name_keeps_tags(auth_client):
    html = auth_client.post("/notes", data={"name": "a/b", "tags": "food"}).get_data(as_text=True)
    assert "plain file name" in html and 'value="food"' in html


def test_create_tag_folder_blocked(auth_client, data_root):
    (data_root / "food").write_text("a file in the way")
    html = auth_client.post("/notes", data={"name": "plan", "tags": "food"}).get_data(as_text=True)
    assert "Couldn&#39;t create the note" in html and "is a file" in html


@pytest.mark.parametrize("name", ["", "   ", ".hidden", "a/b", "a\\b", "tab\there", "x" * 129])
def test_create_rejects_bad_names(auth_client, data_root, name):
    before = sorted(os.listdir(data_root / "Uncategorized"))
    html = auth_client.post("/notes", data={"name": name}).get_data(as_text=True)
    assert "plain file name" in html
    assert sorted(os.listdir(data_root / "Uncategorized")) == before


def test_create_existing(auth_client, data_root):
    html = auth_client.post("/notes", data={"name": "groceries"}).get_data(as_text=True)
    assert "“Uncategorized” already has a file with that name" in html
    assert (data_root / G).read_text() == "milk\neggs\n"


# ---- tags ------------------------------------------------------------------

def rel_of(app, nid):
    from app.db import get_db
    with app.app_context():
        return get_db().execute("SELECT rel_path FROM notes WHERE id = ?", (nid,)).fetchone()[0]


def test_add_and_remove_tags(auth_client, note_id):
    nid = note_id(G)
    html = add_tags(auth_client, nid, " Food ,weekly  list,, food").get_data(as_text=True)
    assert html.startswith('<div class="tag-editor">')
    assert html.index(">food<") < html.index(">weekly list<")  # normalised, de-duplicated, sorted
    assert html.count('class="tag"') == 2
    html = auth_client.delete(f"/notes/{nid}/tags/weekly%20list").get_data(as_text=True)
    assert "weekly list" not in html and ">food<" in html
    assert listed(auth_client, "weekly") == []


def test_first_tag_files_note_in_its_folder(app, auth_client, note_id, data_root):
    nid = note_id(G)
    html = add_tags(auth_client, nid, "Food, weekly").get_data(as_text=True)
    assert "Moved to food/groceries.txt" in html
    assert (data_root / "food" / "groceries.txt").read_text() == "milk\neggs\n"
    assert not (data_root / G).exists()
    assert rel_of(app, nid) == "food/groceries.txt"
    # Later tags don't move it
    html = add_tags(auth_client, nid, "monthly").get_data(as_text=True)
    assert "Moved" not in html and rel_of(app, nid) == "food/groceries.txt"
    assert not (data_root / "monthly").exists()
    # The note still opens, raw and in the editor, at its new place
    assert auth_client.get(f"/notes/{nid}/raw").data == b"milk\neggs\n"


def test_removing_folder_tag_refiles_under_next_tag(app, auth_client, note_id, data_root):
    nid = note_id(G)
    add_tags(auth_client, nid, "food, weekly, monthly")
    assert rel_of(app, nid) == "food/groceries.txt"
    # Not the folder tag, and others remain: stays put
    html = auth_client.delete(f"/notes/{nid}/tags/weekly").get_data(as_text=True)
    assert "Moved" not in html and rel_of(app, nid) == "food/groceries.txt"
    # The folder tag: refiled under the alphabetically first tag left
    add_tags(auth_client, nid, "zebra")
    html = auth_client.delete(f"/notes/{nid}/tags/food").get_data(as_text=True)
    assert "Moved to monthly/groceries.txt" in html
    assert (data_root / "monthly" / "groceries.txt").read_text() == "milk\neggs\n"
    assert not (data_root / "food").exists()  # emptied, so cleaned up
    # The last of those: refiled under the one left, then Uncategorized
    auth_client.delete(f"/notes/{nid}/tags/monthly")
    assert rel_of(app, nid) == "zebra/groceries.txt"
    html = auth_client.delete(f"/notes/{nid}/tags/zebra").get_data(as_text=True)
    assert "Moved to Uncategorized/groceries.txt" in html and (data_root / G).exists()


def test_tag_removal_removes_empty_folders(app, auth_client, note_id, data_root):
    nid = note_id(G)
    (data_root / "old" / "nested").mkdir(parents=True)   # unrelated empty folders go too
    (data_root / "pics").mkdir()
    (data_root / "pics" / "photo.png").write_bytes(b"x")  # no notes, but not empty: kept
    add_tags(auth_client, nid, "food, weekly")
    assert (data_root / "Uncategorized").is_dir()  # adding tags never cleans up
    html = auth_client.delete(f"/notes/{nid}/tags/food").get_data(as_text=True)
    assert "Moved to weekly/groceries.txt" in html
    assert "Removed empty folders: food, old, old/nested" in html
    assert not (data_root / "food").exists() and not (data_root / "old").exists()
    assert (data_root / "pics" / "photo.png").exists()
    # Uncategorized still holds work-ideas.txt, so it stays
    assert (data_root / W).exists()
    html = auth_client.delete(f"/notes/{nid}/tags/weekly").get_data(as_text=True)
    assert "Removed empty folder: weekly" in html


def test_empty_uncategorized_is_removed_and_comes_back(app, auth_client, note_id, data_root):
    for name in ("groceries.txt", "work-ideas.txt"):
        add_tags(auth_client, note_id(f"Uncategorized/{name}"), "food, misc")
    html = auth_client.delete(f"/notes/{note_id('food/groceries.txt')}/tags/misc").get_data(as_text=True)
    assert "Removed empty folder: Uncategorized" in html
    auth_client.post("/notes", data={"name": "new"})
    assert (data_root / "Uncategorized" / "new.txt").exists()


def test_removing_last_tag_when_already_uncategorized(app, auth_client, note_id):
    from app.db import get_db
    nid = note_id(G)
    with app.app_context():  # tagged without being filed, e.g. tagged before this feature
        db = get_db()
        db.execute("INSERT INTO note_tags VALUES (?, 'misc')", (nid,))
        db.commit()
    html = auth_client.delete(f"/notes/{nid}/tags/misc").get_data(as_text=True)
    assert "Moved" not in html and rel_of(app, nid) == G


def test_removing_last_tag_moves_to_uncategorized(app, auth_client, note_id, data_root):
    from app.db import get_db
    nid = note_id("sub/deep.TXT")
    with app.app_context():  # tagged without being filed, e.g. tagged before this feature
        db = get_db()
        db.execute("INSERT INTO note_tags VALUES (?, 'misc')", (nid,))
        db.commit()
    auth_client.delete(f"/notes/{nid}/tags/misc")
    assert rel_of(app, nid) == "Uncategorized/deep.TXT"
    assert (data_root / "Uncategorized" / "deep.TXT").exists()


def test_removing_a_tag_the_note_lacks_moves_nothing(app, auth_client, note_id):
    nid = note_id("sub/deep.TXT")
    assert auth_client.delete(f"/notes/{nid}/tags/sub").status_code == 200
    assert rel_of(app, nid) == "sub/deep.TXT"


def test_first_tag_when_already_in_that_folder(app, auth_client, data_root, note_id):
    (data_root / "food").mkdir()
    (data_root / "food" / "list.txt").write_text("x")
    listed(auth_client)  # registers it; in a subfolder, so it stays put
    nid = note_id("food/list.txt")
    html = add_tags(auth_client, nid, "food").get_data(as_text=True)
    assert "Moved" not in html and rel_of(app, nid) == "food/list.txt"


def test_tag_folder_name_clash_gets_suffix(app, auth_client, note_id, data_root):
    (data_root / "food").mkdir()
    (data_root / "food" / "groceries.txt").write_text("theirs")
    (data_root / "food" / "groceries (2).txt").write_text("also theirs")
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    assert rel_of(app, nid) == "food/groceries (3).txt"
    assert (data_root / "food" / "groceries.txt").read_text() == "theirs"
    assert (data_root / "food" / "groceries (3).txt").read_text() == "milk\neggs\n"


def test_tag_folder_clash_with_a_vanished_notes_row(app, auth_client, note_id, data_root):
    (data_root / "food").mkdir()
    (data_root / "food" / "groceries.txt").write_text("gone soon")
    listed(auth_client)  # registers food/groceries.txt
    os.unlink(data_root / "food" / "groceries.txt")
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    assert rel_of(app, nid) == "food/groceries (2).txt"


@pytest.mark.parametrize("blocker, message", [("file", "is a file"), ("link", "is a link")])
def test_tag_folder_blocked(app, auth_client, note_id, data_root, tmp_path, blocker, message):
    if blocker == "file":
        (data_root / "food").write_text("x")
    else:
        os.symlink(tmp_path / "outside", data_root / "food")
    nid = note_id(G)
    html = add_tags(auth_client, nid, "food").get_data(as_text=True)
    assert "Couldn&#39;t move the note into “food”" in html and message in html
    assert ">food<" not in html  # not tagged either
    assert rel_of(app, nid) == G and (data_root / G).exists()
    assert not (tmp_path / "outside" / "groceries.txt").exists()


def test_linked_note_is_not_moved(app, auth_client, note_id, data_root):
    os.symlink("deep.TXT", data_root / "sub" / "link.txt")
    listed(auth_client)
    nid = note_id("sub/link.txt")
    html = add_tags(auth_client, nid, "food").get_data(as_text=True)
    assert "is a link, so it can" in html and rel_of(app, nid) == "sub/link.txt"


def test_untag_move_blocked_keeps_tag(app, auth_client, note_id, data_root):
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    os.rename(data_root / "Uncategorized", data_root / "old")
    (data_root / "Uncategorized").write_text("x")
    html = auth_client.delete(f"/notes/{nid}/tags/food").get_data(as_text=True)
    assert "Couldn&#39;t move the note into “Uncategorized”" in html and ">food<" in html
    assert rel_of(app, nid) == "food/groceries.txt"


@pytest.mark.parametrize("bad", ["a/b", "a\\b", ".hidden", "..", "bell\x07", "x" * 33])
def test_bad_tags_rejected(app, auth_client, note_id, bad):
    nid = note_id(G)
    html = add_tags(auth_client, nid, f"ok, {bad}").get_data(as_text=True)
    assert "start with a dot" in html
    assert listed(auth_client, "ok") == []  # nothing from a rejected batch is added
    assert rel_of(app, nid) == G


def tab_tags(html):
    """The tags the tag box offers for Tab completion."""
    return json.loads(html.split("data-tags='")[1].split("'")[0])


def test_tag_tab_completion_list(auth_client, note_id):
    g, w = note_id(G), note_id(W)
    add_tags(auth_client, g, "food, weekly, it's")
    add_tags(auth_client, w, "work")
    html = auth_client.get(f"/notes/{w}/edit").get_data(as_text=True)
    assert "<datalist" not in html and " list=" not in html  # no suggestion dropdown
    assert tab_tags(html) == ["food", "it's", "weekly"]  # every tag in use, minus the note's own
    # Refreshed with each tag change
    assert tab_tags(add_tags(auth_client, w, "food").get_data(as_text=True)) == ["it's", "weekly"]
    # The New note form offers every tag
    new = auth_client.get("/notes/new").get_data(as_text=True)
    assert tab_tags(new) == ["food", "it's", "weekly", "work"]


def test_no_suggestions_on_note_name(auth_client):
    html = auth_client.get("/notes/new").get_data(as_text=True)
    assert 'autocomplete="off"' in html and "<datalist" not in html


def test_tags_on_unknown_note(auth_client):
    assert add_tags(auth_client, 999, "x").status_code == 404
    assert auth_client.delete("/notes/999/tags/x").status_code == 404


def test_deleting_note_row_drops_its_tags(app, auth_client, note_id):
    from app.db import get_db
    nid = note_id(G)
    add_tags(auth_client, nid, "food")
    with app.app_context():
        db = get_db()
        db.execute("DELETE FROM notes WHERE id = ?", (nid,))
        db.commit()
        assert db.execute("SELECT COUNT(*) FROM note_tags").fetchone()[0] == 0


# ---- tags page -------------------------------------------------------------

def tag_rows(html):
    """[(tag, count)] in the order the tags page lists them."""
    rows = []
    for part in html.split('<td><span class="tag">')[1:]:
        tag = part.split("<")[0]
        count = part.split('<td class="num">')[1].split("<")[0]
        rows.append((tag, int(count)))
    return rows


def test_nav_links(auth_client):
    page = auth_client.get("/tags").get_data(as_text=True)
    # Notes (the main page) to the left of Tags, then Log out
    assert page.index('<a href="/">Notes</a>') < page.index('<a href="/tags">Tags</a>') < page.index("Log out")


def test_tags_page_lists_tags_with_counts(auth_client, note_id):
    add_tags(auth_client, note_id(G), "food, weekly")
    add_tags(auth_client, note_id(W), "weekly")
    page = auth_client.get("/tags").get_data(as_text=True)
    assert "<html" in page and 'hx-target="#tag-listing"' in page
    assert tag_rows(page) == [("food", 1), ("weekly", 2)]
    assert '<a class="button" href="/?q=weekly">View Notes</a>' in page
    # Tags only: no note files listed here
    assert "Uncategorized/groceries.txt" not in page and "note-link" not in page


def test_tags_search_filters_tags_only(auth_client, note_id):
    add_tags(auth_client, note_id(G), "food, weekly list")
    partial = auth_client.get("/tags?q=WEEK", headers=HX).get_data(as_text=True)
    assert "<html" not in partial and tag_rows(partial) == [("weekly list", 1)]
    assert "<title>WEEK · Tags · FroogleKeep</title>" in partial
    # "groc" matches a file name, but this search never looks at files
    assert tag_rows(auth_client.get("/tags?q=groc").get_data(as_text=True)) == []
    assert tag_rows(auth_client.get("/tags?q=week list").get_data(as_text=True)) == [("weekly list", 1)]


def test_tags_page_empty_messages(auth_client):
    assert "No tags yet" in auth_client.get("/tags").get_data(as_text=True)
    assert "No tags match “zzz”" in auth_client.get("/tags?q=zzz").get_data(as_text=True)


def test_tags_of_vanished_notes_not_counted(auth_client, note_id, data_root):
    add_tags(auth_client, note_id(G), "food")
    add_tags(auth_client, note_id(W), "food")
    os.unlink(data_root / "food" / "work-ideas.txt")
    assert tag_rows(auth_client.get("/tags").get_data(as_text=True)) == [("food", 1)]
    os.unlink(data_root / "food" / "groceries.txt")
    assert tag_rows(auth_client.get("/tags").get_data(as_text=True)) == []
