# DevActive Backend

FastAPI + Async SQLAlchemy + PostgreSQL + Alembic.

## Fresh installation (new database)

These steps initialize a completely empty PostgreSQL database. They
never modify an existing populated database.

### 1. Prerequisites

- Python 3.11+ with the project virtualenv and dependencies installed.
- PostgreSQL 16 reachable from this machine.

### 2. Create an empty database

Create a database and a least-privilege role for it (names are examples):

```sql
CREATE USER devactive_user WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE devactive OWNER devactive_user;
```

### 3. Configure the environment

Copy the example environment file and set `DATABASE_URL` to the empty
database. Never commit real credentials to Git.

```bash
cp backend/.env.example backend/.env
# Edit backend/.env and set DATABASE_URL, JWT_SECRET and (for real
# email delivery) RESEND_API_KEY / RESEND_FROM_EMAIL.
```

### 4. Run the guarded bootstrap

From the repository root, with the virtualenv active:

```bash
export DATABASE_URL="postgresql+asyncpg://devactive_user@HOST:PORT/devactive"
python backend/scripts/init_devactive_db.py --check
python backend/scripts/init_devactive_db.py
```

The script creates **only** the three foundational tables
(`users`, `conversations`, `messages`) and refuses to run when the
database already contains any tables. It never drops, alters, or
recreates anything, and never creates knowledge, email-auth, or
rate-limit structures — Alembic owns everything after this step.

### 5. Apply Alembic migrations

```bash
cd backend
export DATABASE_URL="postgresql+asyncpg://devactive_user@HOST:PORT/devactive"
python -m alembic heads        # expect exactly one head
python -m alembic upgrade head
python -m alembic current      # expect the head revision
```

### 6. Start the backend

```bash
cd backend
uvicorn app.main:app --reload
```

Register a first user through the API; new users are created
unverified until they complete email verification.

## Migration policy

- Never edit applied migration files or rewrite history.
- `9c1e4a7f2b5d` (email verification tokens) is **forward-only for
  populated databases**: its downgrade drops verification flags,
  session versions, and all outstanding tokens, and re-upgrading
  marks every account verified — including previously unverified
  ones.
- Downgrading `a3f8c2e9d4b7` only discards rate-limit buckets and is
  safe to redo.
