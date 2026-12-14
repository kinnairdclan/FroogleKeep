FROM python:3-slim

# Match these to the owner of the notes folder you mount at /data (see `id -u` / `id -g`).
# The app writes notes there, so this user needs write access to it.
ARG UID=1000
ARG GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Install dependencies into a venv rather than the system site-packages. It stays
# owned by root, so the app user can use it but not change it. Putting it first
# on PATH makes `python`, `pip` and `gunicorn` resolve to the venv.
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH
RUN python -m venv "$VIRTUAL_ENV" \
 && python -m pip install --no-cache-dir --upgrade pip
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Unprivileged user with no login shell or home. The app code stays owned by
# root, so the running process cannot modify it; only /app/instance is writable.
RUN groupadd --gid "$GID" app \
 && useradd --uid "$UID" --gid "$GID" --no-create-home --shell /usr/sbin/nologin app \
 && mkdir -p /app/instance && chown app:app /app/instance
COPY app ./app

# Numeric so runtimes can verify non-root (e.g. Kubernetes runAsNonRoot)
USER ${UID}:${GID}

EXPOSE 8000
# Threaded workers, as in FroogleDrive: one slow client (e.g. saving a large note
# over a bad link) shouldn't occupy a whole worker. Full path so the
# venv's gunicorn is used even if the runtime overrides PATH (e.g. a recreated
# container that kept an older image's PATH). No control socket: it's only for the
# gunicornc admin tool, and its default $HOME/.gunicorn can't exist on a
# read-only filesystem.
CMD ["/opt/venv/bin/gunicorn", "-w", "2", "--worker-class", "gthread", "--threads", "8", "-b", "0.0.0.0:8000", "--worker-tmp-dir", "/tmp", "--no-control-socket", "--access-logfile", "-", "app:create_app()"]
