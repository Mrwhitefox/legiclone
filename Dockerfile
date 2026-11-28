# Image de développement : le code et les données sont montés en volume sur /app (voir compose.yaml).
# L'image de production (étape 4 de la ROADMAP) viendra s'ajouter à ce fichier.
FROM python:3.14-slim

# hunspell : compilé à l'installation (en-têtes + gcc), dictionnaire fr_FR utilisé par legi.py ; libarchive : lu par libarchive-c
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc g++ libhunspell-dev hunspell-fr libarchive13 \
 && rm -rf /var/lib/apt/lists/*

# venv hors du volume monté, pour ne pas dépendre de l'hôte
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1
RUN python -m venv /opt/venv
COPY requirements.txt requirements-dev.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt

WORKDIR /app
