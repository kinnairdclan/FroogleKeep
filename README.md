# FroogleKeep

A small Flask + HTMX notes app. Notes are plain `.txt` or `.md` files in a folder; you
log in, search them by file name or tag, and view or edit them in the browser.

## Run with Docker

```sh
cp .env.example .env
docker compose run --rm frooglekeep python -m app.hash_password   # paste output into .env
docker compose up -d --build
```

Open http://localhost:8000. Compose mounts `./data` read-write at `/data`: that's
the notes folder. Change the bind mount in `docker-compose.yml` to point at your
own. The container user (`UID`/`GID`) must be able to write there.

## Configuration (environment)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | — (required) | Flask session signing key, at least 32 random characters |
| `FROOGLEKEEP_USERNAME` | — (required) | Login username |
| `FROOGLEKEEP_PASSWORD_HASH` | — (required) | Werkzeug hash from `python -m app.hash_password` |
| `FROOGLEKEEP_SUBTITLE` | — | Text shown in parentheses after the name in the header |
| `FROOGLEKEEP_ROOT` | `/data` | Notes folder; nothing outside it is reachable |
| `FROOGLEKEEP_TRUST_PROXY` | `0` | Number of reverse proxies to trust for `X-Forwarded-*` |
| `FROOGLEKEEP_SECURE_COOKIES` | `0` | Set `1` when served over HTTPS |
| `DATABASE` | `instance/notes.db` | SQLite file holding notes and their tags |

## Notes

- Every `.txt` or `.md` file under the notes folder is a note, subfolders included. Files
  you add outside the app show up the next time the list loads. Dotfiles,
  dot-folders and symlinks leading outside the folder are ignored.
- Each note is a database row pointing at its file, and tags hang off that row.
  If a file disappears its tags are kept, and come back if the file does.
- **Folders follow tags.** Notes without tags live in `Uncategorized/`. A note's
  first tag creates a folder of that name (if missing) and moves the note into
  it; adding more tags moves nothing. Removing the tag whose folder the note is
  in moves it into the folder of its alphabetically first remaining tag, or
  back to `Uncategorized/` if it has none left. Moves never overwrite:
  a clashing name becomes `name (2).txt`. After a tag is removed, every
  empty folder is deleted (completely empty only: a folder holding any file,
  even a non-note, is kept; dot-folders and symlinks are never touched). Untagged notes dropped loose in the top of the notes folder are
  filed into `Uncategorized/` when the list next loads; files in subfolders stay
  where you put them. Symlinked notes are never moved. Because tags are folder
  names, they can't contain `/` or `\` or start with a dot.
- **Search** filters as you type. A note matches when the text appears in its
  file name (including its folder) **or** in any of its tags, so one search can
  return a mix of both. Several words must each match. Click a tag to search for it.
- In the tag box, Tab completes the tag you're typing to the first existing tag
  that starts with it (also after a comma). If what you typed is already a whole
  tag, or nothing matches, Tab moves on as usual. No suggestion dropdowns.
- **Notes** (top bar) goes back to the main list.
- **Tags** (top bar) lists every tag with how many notes use it. Its search
  filters the tags only. **View Notes** opens the notes list searched for that
  tag, which can also bring up notes whose file name contains it.
- **View** shows the file exactly as the browser displays `text/plain`; Markdown
  isn't rendered, you see the raw text.
  **Edit** is a plain textarea: Tab inserts a tab, Ctrl/Cmd+S saves, and closing
  with unsaved changes asks first. Saves are atomic (temp file, then rename). If
  the file changed on disk since you opened it, the save stops and asks you to
  save again to overwrite.
- **Delete** is the red button at the bottom-left of a note's Edit dialog
  (not in the list). After a confirmation it deletes the file from disk and the
  note's tags, then deletes any empty folders, as removing a tag does.
- **New note** creates an empty `.txt` file. Type just the name; `.txt` is added
  for you. End the name in `.md` to make a Markdown note instead. Tags can be given here too: the first picks the folder, and with none
  the note goes in `Uncategorized/`. After that, tags are added and removed in
  the **Edit** dialog only; **View** just lists their names beside the size and date.

## Third-party assets

- Icons: [Adwaita icon theme](https://gitlab.gnome.org/GNOME/adwaita-icon-theme)
  (LGPLv3 / CC-BY-SA 3.0) in `app/static/icons/`, licence files included.
- Fonts: [Adwaita Sans / Adwaita Mono](https://gitlab.gnome.org/GNOME/adwaita-fonts)
  (SIL OFL 1.1), GNOME's interface fonts, in `app/static/fonts/`, converted to WOFF2.
- [HTMX](https://htmx.org) 4.0.0 (BSD Zero Clause).

## Development

```sh
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/coverage run -m pytest && .venv/bin/coverage report   # line + branch, currently 100%
```
