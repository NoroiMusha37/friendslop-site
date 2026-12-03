# 🗑️ Friend Slop Site 🐷

## 🧑‍🍳 Chief Slop Officers (Team)

* Volodymyr Melnyk
* Oleksandr Skoromnov

## 📜 Project Topic

**Friend Slop Site (Private Social Trough)** — a highly exclusive, VIP-only web application designed for us to dump our
collective brainrot and shared hobbies into one digital pigsty. It's a repository for our recipes, video game backlog,
and workout routines.

## 🐽 Description & Features

This project is our shared digital landfill. It's a secure platform where we can dump our favorite recipes, complain
about the video games we play, and plan our desperate attempts to stay in shape. The trough is completely private and
requires mandatory authentication (no randoms allowed in our slop, strictly no guest access).

**The Core Slop:**

* 🍳 **Culinary Slop (Recipes):** Dump your favorite unhinged recipes here. We rate and review the terrible cooking we
  dump here, and everyone else can leave comments.
* 🎮 **Digital Slop (Video Games):** Maintain a backlog of games we've played or pretend we're going to play. Each of us
  tracks our own status, rates games and writes scathing reviews.
* 🏋️ **Sweaty Slop (Workouts):** Describe exercises, paste links to fitness videos that we will probably ignore, and
  assemble them into workout plans. Every saved plan is kept, and each of us can favourite the ones worth repeating.
* 🎲 **Slop Roulette (Randomizers):** Too lazy to decide? Let the trough decide for you.
    * **Food:** NAIVE mode throws random ingredients together; SMART mode builds coherent combinations based on how
      often ingredients appear together in ~2.2M real recipes from RecipeNLG.
    * **Games:** Random game filtered by genre, category and status.
    * **Training:** Random plan built from muscle category, load category and intensity.

**✨ Premium Algorithmic Slop:**
Because we are too lazy to do manual data entry, the trough integrates with Third-Party APIs to do the heavy lifting:

* **RAWG API:** We can't even be bothered to write game descriptions. Just type the game name, and our backend
  slurps up the official cover art, release date, and synopsis directly from the API.
* **YouTube API:** Looking at raw URLs is too hard for our TikTok-fried attention spans. When a YouTube link is tossed
  into an exercise, the backend automatically extracts the video title, duration, and thumbnail to make the UI pop.
* **Octo (our own reel parser):** Paste an Instagram reel and Octo turns the video into a recipe: ingredients with
  amounts, steps, cooking method. The recipe shows up when Octo is done.

## ⚙️ The Slop Infrastructure

* **Architecture:** Client-server using REST API (principles followed, mostly).
* **Database:** A robust PostgreSQL database holds all our recipes, game logs, workout plans, user data, and toxic
  reviews.
* **Security:** Secured tighter than Fort Knox with JWT Authentication. No guest access is provided.
* **Roles & Permissions:**
    * 👑 **Admin (Slop Master):** Both of us. Full god-mode access to the system. Can create recipes, add games, build
      workout plans, banish users, and purge the database.
    * 🐖 **User (Slop Consumer):** Read-only access to the trough, with the singular privilege of leaving scathing
      comments on our recipes.

## 🚿 Run Locally

Everything runs in Docker, so you only need Docker installed.

1. Copy the example settings: `cp .env.example .env`
2. Generate a secret key and put it into `SECRET_KEY` in `.env`, set your own `POSTGRES_PASSWORD`, and put a
   YouTube Data API v3 key into `YOUTUBE_API_KEY` and a [RAWG API](https://rawg.io/apidocs) key into `RAWG_API_KEY`.
   Recipe imports need Octo running on the host (`make up` in the Octo repo, port 8123): put the same values as Octo's
   `RECIPE_API_KEY` / `RECIPE_WEBHOOK_SECRET` into `OCTO_API_KEY` / `OCTO_WEBHOOK_SECRET`; the example `OCTO_BASE_URL`
   and `OCTO_CALLBACK_URL` already fit that setup. A secret can be generated with:
   ```
   docker compose run --rm --no-deps web python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
3. Start the database and the server (the API is at http://localhost:8000), then apply migrations and create an admin:
   ```
   make up
   make migrate
   make admin
   ```
   Run `make` to list every shortcut (`logs`, `ps`, `migration name=<slug>`, `smoke`, `db-shell`, `db-reset`, ...).
   Without `make` (e.g. on Windows), run the same steps with Docker Compose:
   ```
   docker compose up --build --detach --wait
   docker compose run --rm web python manage.py migrate
   docker compose run --rm web python manage.py createsuperuser
   ```
4. Optionally fill the database (needs the admin `oleksandr` from the previous step and the local, git-ignored files
   `data/RecipeNLG_dataset.csv` and `data/exercises.json`; the import takes a few minutes): `make seed`, or
   ```
   docker compose run --rm web python manage.py import_recipenlg /app/data/RecipeNLG_dataset.csv
   docker compose run --rm web python manage.py seed_exercises
   ```
   `seed_exercises` takes `--file <path>` and `--owner <username>`; it skips exercises and plans that already exist
5. Run tests and linters inside the container:
   ```
   docker compose exec web bash
   pytest
   ruff check .
   ruff format .
   ```
6. API docs (admins only): log in at http://localhost:8000/admin/, then open http://localhost:8000/api/docs/
7. Stop everything (database data is kept): `make down` (or `docker compose down`)
