# Image multi-étapes (ADR 0007) :
#   prod : image de production, code copié, sans compilateur, utilisateur non-root ;
#   dev  : image de développement, le dépôt est monté en volume sur /app (voir compose.yaml).
# Seul le build accède au réseau. L'exécution n'en a jamais besoin.

FROM python:3.14-slim AS base
# Bibliothèques d'exécution : hunspell + dictionnaire fr_FR (legi.py), libarchive (libarchive-c),
# openssh-client (ssh-keygen : signature et vérification des bundles, ADR 0001),
# libnss-wrapper (ssh-keygen exige un utilisateur connu, voir legiclone/bundle.py).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libhunspell-1.7-0 hunspell-fr libarchive13 openssh-client libnss-wrapper \
 && rm -rf /var/lib/apt/lists/*
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

FROM base AS build
# en-têtes et compilateur : le paquet hunspell est compilé à l'installation
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc g++ libhunspell-dev \
 && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt

FROM build AS dev
COPY requirements-dev.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt
WORKDIR /app

FROM base AS prod
ARG LEGICLONE_VERSION=0.2.0
LABEL org.opencontainers.image.title="LegiClone" \
      org.opencontainers.image.version="${LEGICLONE_VERSION}" \
      org.opencontainers.image.licenses="EUPL-1.2" \
      org.opencontainers.image.source="https://github.com/Mrwhitefox/legiclone"
COPY --from=build /opt/venv /opt/venv
COPY legiclone /opt/legiclone/legiclone
RUN useradd --uid 1000 --home-dir /data --no-create-home legiclone \
 && mkdir -p /data && chown legiclone:legiclone /data
ENV PYTHONPATH=/opt/legiclone LEGICLONE_DATA_DIR=/data
USER legiclone
WORKDIR /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/corpus', timeout=4)"]
ENTRYPOINT ["python", "-m", "legiclone"]
CMD ["serve", "--host", "0.0.0.0"]
