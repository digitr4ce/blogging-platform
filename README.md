# blogging-platform

## Setup

```bash
cp blogging/.env.example blogging/.env
uv run python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put output into `blogging/.env` as `SECRET_KEY` and `FERNET_KEY`.

## Run

```bash
docker compose up -d db
uv run python blogging/manage.py migrate
uv run python blogging/manage.py runserver
```

## Seeding

`migrate` auto-seeds membership plans (FREE/LITE/PREMIUM).

```bash
uv run python blogging/manage.py seed_demo
```

Creates `alice-seed_script` / `bob-seed_script` / `carol-seed_script` (password `password123`, emails `<name>-seed_script@example.com`) with pen names, posts, and one follow request.

## Docker

### Running

```bash
docker compose up -d db
docker compose ps
docker compose logs db
```

### Shutting down

```bash
docker compose down
```
