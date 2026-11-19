FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /backend
COPY NearEast_Backend/pyproject.toml NearEast_Backend/README.md ./
COPY NearEast_Backend/src ./src
RUN python -m pip install .
WORKDIR /data
COPY NearEast_Data/pyproject.toml ./
COPY NearEast_Data/src ./src
RUN python -m pip install .
COPY NearEast_Data/scripts ./scripts
COPY NearEast_Data/neareast.seed.gz ./neareast.seed.gz
COPY NearEast_Data/sources/curation ./sources/curation
CMD ["python", "scripts/export_seed.py"]
