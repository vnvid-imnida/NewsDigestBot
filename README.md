![NewsDigestBot chat: /start welcome and /help](docs/preview.gif)

# NewsDigestBot

A Telegram bot that collects news for topics chosen by the user and can send a digest at a set time. Articles can be saved to a personal library.

This is a course project by Diana Safina and Maya Elich. The bot messages are in Russian and English.

## Preview

The animation is a real Telegram chat with the running bot: the `/start` welcome message and `/help`.

## Roles

Roles below follow the commit history and the files in this repository.

| Person | What the history shows |
|--------|------------------------|
| Diana Safina | Repository start, project layout, `/start` and topic settings, and the SQLAlchemy models for users, topics, schedules, articles and saved articles |
| Maya Elich | Database schema notes, repositories, digest, library, schedule and statistics, the GNews client, the scheduler, Alembic migrations, Docker, and the tests. Her later commits also updated files from the first version of the bot |

## What it does

- choose news topics in settings
- request a digest for those topics
- save an article from the digest and browse or delete saved articles
- set the times when the digest is sent, and pause or resume that schedule
- see a short summary of topics, saved articles and the schedule

News comes from the GNews API. Users, topics, schedules, articles and saved articles are stored in PostgreSQL.

## Stack

| Part | Technology |
|------|------------|
| Bot | Python 3.11, aiogram 3 |
| Database | PostgreSQL, SQLAlchemy, Alembic |
| News | GNews API |
| Schedule | APScheduler |
| Settings | pydantic-settings |

## Run with Docker

Create a `.env` file in the repository root:

```env
BOT_TOKEN=your-telegram-bot-token
DATABASE_URL=postgresql+asyncpg://postgres:password@db:5432/newsbot
GNEWS_API_KEY=your-gnews-key
POSTGRES_PASSWORD=password
```

Then:

```bash
git clone https://github.com/vnvid-imnida/NewsDigestBot.git
cd NewsDigestBot
docker compose up -d --build
```

The container applies database migrations and starts the bot.

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
docker compose up -d db
alembic upgrade head
python main.py
```

For a local run, `DATABASE_URL` should point at localhost, for example `postgresql+asyncpg://postgres:password@localhost:5432/newsbot`.

## Tests

```bash
pytest
```

## Project layout

```text
main.py          bot startup
config/          settings
database/        models and repositories
handlers/        Telegram commands and buttons
services/        digest, news API, scheduler
keyboards/       Telegram keyboards
alembic/         database migrations
tests/           unit and integration tests
docs/            design notes from the course project
```

Design notes, including the database schema and the scaling write-up, are in [`docs/`](docs/). The full Russian course report that used to live in this README is in [`docs/course_report.ru.html`](docs/course_report.ru.html).