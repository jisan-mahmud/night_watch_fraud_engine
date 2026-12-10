# Django + uv API Starter

A Django REST Framework starter with JWT authentication, OpenAPI documentation, SQLite for local development, and optional PostgreSQL through Docker Compose.

## Requirements

- Python 3.12+
- uv
- Docker Compose (optional)

## Local Development

Create a local environment file. `python-decouple` reads `.env` when running Django directly:

```bash
cp .env.example .env
```

The project selects SQLite automatically when `POSTGRES_DB` is unset or empty. Since `.env.example` includes PostgreSQL settings for Docker, remove or leave `POSTGRES_DB` blank in `.env` to use SQLite locally.

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

The app is available at `http://127.0.0.1:8000/`.

## Docker Compose

Compose expects `.env.local` and uses the `db` service as the PostgreSQL host:

```bash
cp .env.example .env.local
```

Compose provides `POSTGRES_DB` and the other database variables, so the app selects PostgreSQL automatically. Start the local stack:

```bash
docker compose -f docker-compose.local.yaml up --build
```

The API is exposed at `http://localhost:8007/`. The web container checks `/health/`; that endpoint returns `503` if the configured database is unavailable.



## API Reference

- Swagger UI: `/api/docs/`
- OpenAPI schema: `/api/schema/`
- ReDoc: `/api/redoc/`
- Health: `/health/`

## Stack

- Django and Django REST Framework
- Simple JWT
- drf-spectacular
- PostgreSQL with psycopg, or SQLite for local development
- uv, Gunicorn, and WhiteNoise