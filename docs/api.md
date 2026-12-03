# Friend Slop API: frontend contract

Everything a frontend needs to talk to this backend: auth, roles, every endpoint with its request, response and
errors, and the shared shapes. Domain rules and the reasons behind them live in `docs/adr.md`; this file describes the
wire contract. Interactive docs (Swagger) for admins: log in at `/admin/`, then open `/api/docs/` (schema at
`/api/schema/`).

## Contents

- [Basics](#basics)
- [Auth and roles](#auth-and-roles)
- [Errors](#errors)
- [Shared shapes](#shared-shapes)
- [Auth endpoints](#auth-endpoints)
- [Users (admin)](#users-admin)
- [Recipes](#recipes)
- [Ingredients](#ingredients)
- [Recipe imports](#recipe-imports)
- [Games](#games)
- [Exercises](#exercises)
- [Training plans](#training-plans)
- [Links refresh (all objects)](#links-refresh-all-objects)
- [Enums](#enums)
- [Frontend notes](#frontend-notes)
- [Endpoint index](#endpoint-index)

## Basics

- Base URL: `http://localhost:8000/api/v1` locally. Every path below is relative to it
- Every path ends with `/`. A missing slash on `POST` / `PATCH` / `PUT` / `DELETE` fails (Django can't redirect them)
- JSON in and out (`Content-Type: application/json`), except file uploads, which use `multipart/form-data`
- No pagination anywhere: every list returns a plain JSON array (or an object holding one) with all items
- Datetimes: ISO 8601 with offset, server time zone `Europe/Kyiv`, e.g. `"2026-12-03T14:05:12.123456+02:00"`.
  Dates: `"YYYY-MM-DD"`
- Durations (YouTube links): `"HH:MM:SS"`, with a day prefix past 24 h (`"1 02:00:00"`)
- Ids are positive integers
- No guest access: every endpoint except register, login, refresh and logout needs a logged-in user
- `HEAD` and `OPTIONS` work on every endpoint; a method an endpoint doesn't support gives 405

## Auth and roles

### JWT

- Send the access token on every request: `Authorization: Bearer <access>`
- Access token lives 15 minutes, refresh token 7 days
- Refresh rotates: each `POST /auth/refresh/` returns a new refresh token and the old one stops working at once. Store
  the new one every time. Two refreshes sent in parallel with the same token: the second fails with 401, so refresh
  through one shared promise (single flight)
- Logout blacklists the refresh token; the access token keeps working until it expires (drop it on the client)
- Banning a user blocks their existing tokens immediately (next request gives 401)
- Suggested flow: on a 401 from any endpoint, refresh once and retry; if the refresh also gives 401, send the user to
  the login page

### Roles

| Role  | Who | Can |
|-------|-----|-----|
| Admin | both team members (`is_admin: true` in `/auth/me/`) | everything except writing recipe comments |
| User  | approved sign-ups (`is_admin: false`) | read everything (recipes, ingredients, games, genres, exercises, plans); write and delete own recipe comments |

- Admin-only even for reading: randomizers, RAWG search, recipe imports, user management, link refresh
- User account statuses: `pending` (signed up, can't log in), `active`, `banned` (can't log in, tokens blocked)
- Rating and review data, statuses and favourites are personal to each admin and keyed by admin username

### Rate limits (per client IP)

- `POST /auth/login/`: 5 per minute
- `POST /auth/register/`: 5 per hour
- Over the limit: 429 `{"detail": "Request was throttled. Expected available in 42 seconds."}` with a `Retry-After`
  header (seconds)

## Errors

All error bodies are JSON.

| Status | When | Body |
|--------|------|------|
| 400 | validation | field errors, see below |
| 401 | no token, expired / invalid token, bad login | `{"detail": "..."}` (token errors also carry `"code"` and `"messages"`) |
| 403 | logged in, but the role isn't allowed | `{"detail": "You do not have permission to perform this action."}` |
| 404 | object or sub-object not found | `{"detail": "..."}` |
| 405 | method not supported | `{"detail": "Method \"PUT\" not allowed."}` |
| 409 | conflict (duplicate, archived, already in that state) | `{"detail": "..."}`, sometimes with an extra id |
| 429 | rate limit | `{"detail": "..."}` |
| 503 | YouTube / RAWG / Octo down or misconfigured | `{"detail": "..."}` saying what went wrong |

### 400 shapes

- Field errors: `{"<field>": ["message", ...]}`. Show them next to the form field
- Errors not tied to a field: `{"non_field_errors": ["..."]}` or `{"detail": "..."}`
- Errors in a list item are keyed by the item's position (string): `{"links": {"1": ["YouTube video not found."]}}`,
  `{"images": {"0": ["Image must be 5 MB or smaller."]}}`
- An invalid `?ordering=` gives a plain string, not a list: `{"ordering": "No admin named 'bob'."}`. Handle both a
  string and a list of strings
- Invalid list filters (unknown choice, unknown id): `{"<param>": ["Select a valid choice. ..."]}`
- Invalid randomizer / search query parameters: `{"<param>": ["<message>"]}` (pydantic messages, e.g.
  `"Input should be less than or equal to 20"`, `"Field required"`)

## Shared shapes

### Ratings (on recipes, games, exercises, in lists and details)

```json
{
  "ratings": {"alice": 8, "bob": null},
  "combined_rating": 8.0
}
```

- `ratings`: every admin by username (ordered by admin id), their rating 0-10 or `null` if not rated
- `combined_rating`: average of the given ratings, rounded to 1 decimal; `null` when nobody rated
- The keys of `ratings` are the admin usernames: use them for `?ordering=rating:<username>` and to label per-admin
  columns
- Visible to every logged-in user

### Review

```json
{"id": 3, "author": "alice", "rating": 8, "text": "Surprisingly good."}
```

- `rating`: integer 0-10, required on create
- `text`: optional, up to 2,000 characters, `""` when empty
- `reviews` in a detail response are ordered like `ratings` (by admin)

### Review endpoints (recipes, games, exercises)

`{base}` is `/recipes/{id}`, `/games/{id}` or `/exercises/{id}`. Admins only; each request acts on the logged-in
admin's own review.

| Method | Path | Body | Success | Errors |
|--------|------|------|---------|--------|
| POST | `{base}/review/` | `{"rating": 8, "text": "..."}` | 201 Review | 400; 409 `{"detail": "You have already reviewed this. Use PATCH to change your review."}` |
| PATCH | `{base}/review/` | any of `rating`, `text` | 200 Review | 400; 404 if the admin has no review |
| DELETE | `{base}/review/` | none | 204 | 404 if the admin has no review |

On an archived exercise all three give 409 (see [Exercises](#exercises)).

### Link

```json
{
  "id": 7,
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "title": "Video title",
  "duration": "00:04:13",
  "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
}
```

- Any site is allowed. Only YouTube video links get `title`, `duration` and `thumbnail_url`
- Other sites, or YouTube links saved while YouTube was down: `title: ""`, `duration: null`, `thumbnail_url: ""`.
  A YouTube link with an empty `title` is "missing info": offer the refresh button
- `url`: up to 500 characters, must be a valid URL

### Link endpoints (recipes, exercises)

`{base}` is `/recipes/{id}` or `/exercises/{id}`. Admins only.

| Method | Path | Body | Success |
|--------|------|------|---------|
| POST | `{base}/links/` | `{"links": ["https://...", "https://..."]}` (at least one) | 201 `[Link, ...]` (the new links) |
| POST | `{base}/links/refresh/` | none | 200 `{"links": [all Links of the object], "not_found": [link ids]}` |
| DELETE | `{base}/links/{link_id}/` | none | 204; 404 if the link isn't on this object |

- A url already on the object, or repeated in the request, is saved once without an error (and may be missing from the
  201 list)
- A broken YouTube link rejects the whole request, nothing saved: `{"links": {"1": ["Not a valid YouTube video link."]}}`
  or `{"links": {"1": ["YouTube video not found."]}}`
- YouTube down: links are saved without info (201). Invalid YouTube API key: 503, nothing saved
- Refresh fills in missing info; `not_found` lists links whose video was removed from YouTube (they stay without info).
  YouTube still down: 503 `{"detail": "YouTube can't be reached right now. Try again later."}`, nothing changes
- Exercise links are shared between exercises (one row per url): the same url on two exercises has the same link `id`.
  Deleting detaches it from this exercise only
- On an archived exercise, add and delete give 409; refresh still works

## Auth endpoints

### `POST /auth/register/`

No token. Rate limited (5/hour).

Request:

```json
{"username": "jane", "email": "jane@example.com", "password": "s3cret-Pass", "password2": "s3cret-Pass"}
```

- `username`: required, unique, up to 150 characters, letters, digits and `@ . + - _`
- `email`: required, valid, unique
- `password`: Django's password rules (at least 8 characters, not too common, not all digits, not too similar to the
  username / email)
- `password2`: must equal `password`

201:

```json
{"detail": "Account created. You can log in after an admin approves it."}
```

No tokens are returned: the account is `pending` until an admin approves it.

400 examples: `{"username": ["A user with that username already exists."]}`,
`{"email": ["user with this email already exists."]}`, `{"password2": ["Passwords don't match."]}`,
`{"password": ["This password is too short. It must contain at least 8 characters.", "This password is too common."]}`.

### `POST /auth/login/`

No token. Rate limited (5/min).

Request: `{"username": "jane", "password": "s3cret-Pass"}`

200: `{"refresh": "<jwt>", "access": "<jwt>"}`

401 (`{"detail": "..."}`):

| `detail` | Meaning |
|----------|---------|
| `"No active account found with the given credentials"` | wrong username or password (generic on purpose) |
| `"Your account is waiting for admin approval."` | correct password, account `pending` |
| `"Your account has been banned."` | correct password, account `banned` |

The body carries no machine code for these: tell them apart by the `detail` text.

### `POST /auth/refresh/`

No access token needed. Request: `{"refresh": "<jwt>"}`. 200: `{"access": "<jwt>", "refresh": "<new jwt>"}`.
401 if the refresh token is expired, blacklisted (already used or logged out) or the user is no longer active.

### `POST /auth/logout/`

No access token needed. Request: `{"refresh": "<jwt>"}`. 200: `{}`. 401 if the token is already invalid (treat as
logged out anyway).

### `GET /auth/me/`

Any logged-in user. 200:

```json
{"id": 4, "username": "jane", "email": "jane@example.com", "is_admin": false}
```

Use `is_admin` to show or hide admin features.

## Users (admin)

Admins only. Admin accounts are never listed and can't be acted on (their ids give 404).

### User

```json
{"id": 4, "username": "jane", "email": "jane@example.com", "status": "pending", "date_joined": "2026-12-03T14:05:12.123456+02:00"}
```

`status`: `pending`, `active`, `banned`.

| Method | Path | Success | Allowed only when |
|--------|------|---------|-------------------|
| GET | `/users/` | 200 `[User, ...]`, oldest sign-up first | |
| GET | `/users/?status=pending` | same, filtered (`pending`, `active`, `banned`) | |
| POST | `/users/{id}/approve/` | 200 User (now `active`) | `pending` |
| POST | `/users/{id}/reject/` | 204, account deleted | `pending` |
| POST | `/users/{id}/ban/` | 200 User (now `banned`) | `active` |
| POST | `/users/{id}/unban/` | 200 User (now `active`) | `banned` |

Wrong status: 400 `{"detail": "Only pending users can be approved."}` (and similar for the others). No request bodies.

## Recipes

Read: any logged-in user. Write: admins. Comments: see below.

### Recipe (list item)

```json
{
  "id": 12,
  "title": "Omelette",
  "cooking_method": "FRIED",
  "cover_image": "http://localhost:8000/media/recipes/covers/cover.png",
  "ratings": {"alice": 8, "bob": null},
  "combined_rating": 8.0
}
```

`cover_image`: absolute URL or `null`.

### Recipe (detail)

List fields plus:

```json
{
  "instructions": "Beat 3 eggs...",
  "ingredients": [{"id": 5, "name": "egg"}],
  "images": [{"id": 2, "image": "http://localhost:8000/media/recipes/images/a.jpg"}],
  "links": [Link, ...],
  "reviews": [Review, ...],
  "comment_count": 3
}
```

### Endpoints

| Method | Path | Who | Success |
|--------|------|-----|---------|
| GET | `/recipes/` | any | 200 `[Recipe list item, ...]` |
| GET | `/recipes/{id}/` | any | 200 Recipe detail |
| POST | `/recipes/` | admin | 201 Recipe detail |
| PATCH | `/recipes/{id}/` | admin | 200 Recipe detail |
| DELETE | `/recipes/{id}/` | admin | 204 (also deletes its images, links, reviews, comments) |
| POST | `/recipes/{id}/images/` | admin | 201 `[{"id", "image"}, ...]` (the new images) |
| DELETE | `/recipes/{id}/images/{image_id}/` | admin | 204 |
| GET | `/recipes/{id}/comments/` | any | 200 `[Comment, ...]` |
| POST | `/recipes/{id}/comments/` | regular users only (admins get 403) | 201 Comment |
| DELETE | `/recipes/{id}/comments/{comment_id}/` | comment author or admin | 204 |
| POST / PATCH / DELETE | `/recipes/{id}/review/` | admin | see [Review endpoints](#review-endpoints-recipes-games-exercises) |
| POST | `/recipes/{id}/links/`, `/recipes/{id}/links/refresh/` | admin | see [Link endpoints](#link-endpoints-recipes-exercises) |
| DELETE | `/recipes/{id}/links/{link_id}/` | admin | see [Link endpoints](#link-endpoints-recipes-exercises) |

No `PUT`.

### List query parameters

| Param | Values | Effect |
|-------|--------|--------|
| `search` | text | title or instructions contain it (case-insensitive); title matches first, then newest |
| `cooking_method` | a [cooking method](#enums) | filter |
| `ingredient` | ingredient id | recipes containing it |
| `ordering` | `combined_rating`, `rating:<admin username>`, `-` prefix for highest first | unrated last; overrides the search order |

Default order: newest first. Unknown `ingredient` id or cooking method: 400 on that param.

### Create / edit body

| Field | Type | Create | Edit |
|-------|------|--------|------|
| `title` | string, up to 200 | required | optional |
| `instructions` | string, full text with amounts | required | optional |
| `cooking_method` | [cooking method](#enums) | required | optional |
| `ingredients` | list of ingredient ids, at least one | required | optional (replaces the whole list) |
| `cover_image` | image file | optional | optional: a file replaces the cover, `""` (multipart) or `null` (JSON) removes it |
| `links` | list of URLs | optional | not accepted: use the link endpoints |

- Without a cover, send JSON. With a cover, send `multipart/form-data` and repeat list fields per value
  (`ingredients=5`, `ingredients=9`, `links=https://...`)
- A broken link means the recipe isn't created (same errors as the link endpoints)
- Unknown ingredient: `{"ingredients": ["Invalid pk \"999\" - object does not exist."]}`; empty list:
  `{"ingredients": ["This list may not be empty."]}`

### Images

- Cover and gallery: image files, at most 5 MB each
- HEIC / HEIF (by file name) is refused: `"HEIC photos aren't supported. Please upload a JPEG or PNG."`. Convert on the
  client or ask the user for JPEG / PNG
- Too large: `"Image must be 5 MB or smaller."`
- Gallery upload: `multipart/form-data` with one or more files under the field `images` (repeat the field). One bad
  file saves none: `{"images": {"1": ["Image must be 5 MB or smaller."]}}`
- No limit on gallery size; images are removed one by one

### Comment

```json
{"id": 31, "author": "jane", "text": "Looks awful, will cook.", "created_at": "2026-12-03T14:05:12.123456+02:00"}
```

- `POST` body: `{"text": "..."}`, up to 2,000 characters, not blank
- Listed newest first, all of them (no pages). No editing
- Show the delete button to the comment's author (compare `author` with `/auth/me/` `username`) and to admins
- A banned user's comments stay

## Ingredients

### Ingredient

```json
{"id": 5, "name": "egg"}
```

| Method | Path | Who | Success | Errors |
|--------|------|-----|---------|--------|
| GET | `/ingredients/?search=eg` | any | 200 `[Ingredient, ...]` | |
| POST | `/ingredients/` | admin | 201 Ingredient | 400 `{"name": ["This ingredient already exists."]}` |
| DELETE | `/ingredients/{id}/` | admin | 204 | 409 `{"detail": "This ingredient is used in 3 recipe(s)."}` |
| GET | `/ingredients/random/` | admin | 200, see below | 400 |

- Search is a type-ahead for the recipe form and the recipe list filter: names containing the text (case-insensitive),
  names starting with it first, then shorter, then alphabetical; at most 20. Fewer than 2 characters or no `search`
  returns `[]`, so start querying from the 2nd character (debounce)
- `POST` body `{"name": "Smoked Paprika "}` is saved cleaned up: lowercase, trimmed, single spaces (`"smoked paprika"`).
  Up to 100 characters
- No renaming through the API

### Food randomizer: `GET /ingredients/random/`

| Param | Values | Default |
|-------|--------|---------|
| `mode` | `naive` (random ingredients) or `smart` (ingredients that go well together) | required |
| `size` | 2-20, includes the `include` ones | 5 |
| `include` | comma-separated ingredient ids to start from, e.g. `12,40,7` | none |

200:

```json
{"ingredients": [{"id": 12, "name": "tomato"}, {"id": 40, "name": "basil"}]}
```

- Order: `include` ingredients as given, then the picked ones in pick order. An id given twice counts once
- `smart` may return fewer than `size` when nothing else fits
- 400: `{"mode": [...]}` (missing or unknown), `{"size": [...]}` (out of range),
  `{"include": ["Unknown ingredient ids: [999]."]}`, `{"include": ["More ingredients to include than `size`."]}`

## Recipe imports

Admins only. An admin pastes an Instagram reel URL; the parser (Octo) turns it into a recipe in ~30 s to a few
minutes, then the recipe is created automatically.

### Import

```json
{
  "id": 8,
  "url": "https://www.instagram.com/reel/ABC123/",
  "status": "PENDING",
  "error": "",
  "unmatched_ingredients": [],
  "recipe": null,
  "author": "alice",
  "created_at": "2026-12-03T14:05:12.123456+02:00"
}
```

- `status`: `PENDING`, `SUCCESS`, `FAILED`
- `error`: Octo's reason when `FAILED`, otherwise `""`
- `unmatched_ingredients`: parsed ingredient names that match no existing ingredient; they are only in the recipe's
  instructions. Show them so the admin can add the ingredients and fix the recipe
- `recipe`: the created recipe's id on `SUCCESS`, otherwise `null` (also `null` again if that recipe was deleted)

| Method | Path | Success |
|--------|------|---------|
| GET | `/recipe-imports/` | 200 `[Import, ...]`, newest first |
| GET | `/recipe-imports/{id}/` | 200 Import |
| POST | `/recipe-imports/` | 201 Import (`PENDING`) |
| POST | `/recipe-imports/{id}/refresh/` | 200 Import (asks Octo for a `PENDING` import's state; others returned unchanged) |

`POST /recipe-imports/` body: `{"url": "https://www.instagram.com/reel/ABC123/?igsh=xyz"}` (the query string is
dropped when stored).

| Status | Body | Meaning |
|--------|------|---------|
| 400 | `{"url": ["..."]}` | not a valid URL, or Octo refused it (not an Instagram reel) |
| 409 | `{"detail": "This reel is already imported.", "recipe_id": 12}` | open that recipe instead |
| 409 | `{"detail": "This reel is already being imported.", "import_id": 8}` | open that import instead |
| 503 | `{"detail": "..."}` | Octo unreachable, slow or rejecting the key; nothing saved |

- A `FAILED` import, or one whose recipe was deleted, can be sent again
- No push to the browser: poll `GET /recipe-imports/{id}/` while `PENDING` (e.g. every 5-10 s). If it stays `PENDING`
  for long, offer a "check now" button calling `POST /recipe-imports/{id}/refresh/` (it may turn the import `FAILED`
  when Octo lost the job; may give 503)
- The created recipe gets a title from Octo (or `Imported recipe <shortcode>`), matched ingredients, a cooking method,
  full instructions and the reel URL as a link; admins edit it afterwards with the usual `PATCH`
- `POST /recipe-imports/webhook/` is called by Octo only (signed); the frontend never calls it

## Games

Read: any logged-in user. Write, search and randomizer: admins. Game data comes from RAWG.

**RAWG attribution is required:** every frontend page showing RAWG data (game pages) must have a visible, active link
to RAWG (e.g. "Data from [RAWG](https://rawg.io)"). Placement and wording are free.

### Game (list item)

```json
{
  "id": 3,
  "name": "Portal 2",
  "cover_url": "https://media.rawg.io/media/games/2ba/2bac0e87cf45e5b508f227d281c9252a.jpg",
  "release_date": "2011-04-18",
  "rawg_rating": 4.6,
  "categories": ["SOLO", "COOP"],
  "genres": [{"id": 2, "name": "Shooter"}, {"id": 7, "name": "Puzzle"}],
  "statuses": {"alice": "PLAYING", "bob": null},
  "ratings": {"alice": 9, "bob": null},
  "combined_rating": 9.0
}
```

- `cover_url`: URL or `""` when RAWG has none (an external URL, not served by us)
- `release_date`, `rawg_rating` (0-5 float): may be `null`
- `genres`: may be empty
- `categories`: at least one [game category](#enums)
- `statuses`: every admin by username, their [play status](#enums) or `null`

### Game (detail)

List fields plus `description` (plain text, may be `""`) and `reviews` (`[Review, ...]`).

### Endpoints

| Method | Path | Who | Success |
|--------|------|-----|---------|
| GET | `/games/` | any | 200 `[Game list item, ...]` |
| GET | `/games/{id}/` | any | 200 Game detail |
| GET | `/games/genres/` | any | 200 `[{"id", "name"}, ...]`: genres at least one game has, by name |
| GET | `/games/search/?q=portal` | admin | 200 `[Search result, ...]` |
| POST | `/games/` | admin | 201 Game detail |
| PATCH | `/games/{id}/` | admin | 200 Game detail |
| DELETE | `/games/{id}/` | admin | 204 (also removes its statuses and reviews) |
| PUT | `/games/{id}/status/` | admin | 200 `{"status": "PLAYING"}` |
| DELETE | `/games/{id}/status/` | admin | 204 (even if there was none) |
| GET | `/games/random/` | admin | 200 Game detail |
| POST | `/games/{id}/refresh/` | admin | 200 `{"game": Game detail, "not_found": false}` |
| POST | `/games/refresh/` | admin | 200 `{"updated": 12, "not_found": [{"id": 5, "name": "Portal"}]}` |
| POST / PATCH / DELETE | `/games/{id}/review/` | admin | see [Review endpoints](#review-endpoints-recipes-games-exercises) |

### List query parameters

One value each.

| Param | Values | Effect |
|-------|--------|--------|
| `search` | text | name contains it (case-insensitive) |
| `genre` | genre id | filter |
| `category` | [game category](#enums) | games having it |
| `status` | [play status](#enums) | any admin has this status |
| `admin` | admin username | with `status`: that admin has that status; alone: that admin has any status. Unknown admin: 400 |
| `ordering` | `rawg_rating`, `combined_rating`, `rating:<admin username>`, `-` prefix for highest first | unrated last |

Default order: newest added first.

### Adding a game

1. `GET /games/search/?q=<name>` (at least 2 characters, else 400 `{"q": [...]}`) returns RAWG's top 10:

   ```json
   [{"rawg_id": 4200, "game_id": null, "name": "Portal 2", "cover_url": "https://...", "release_date": "2011-04-18", "rawg_rating": 4.6, "genres": ["Shooter", "Puzzle"]}]
   ```

   `rawg_id` is hidden in the UI and sent back to add the game. `game_id` is our game's id when already added (link to
   it instead of offering "add"), otherwise `null`. `cover_url` may be `""`; `release_date`, `rawg_rating` may be
   `null`; genres here are names only.
2. `POST /games/` with `{"rawg_id": 4200, "categories": ["SOLO", "COOP"]}`:
   - 201 Game detail
   - 409 `{"detail": "This game is already added.", "game_id": 3}` (also on a double-click)
   - 400 `{"rawg_id": ["RAWG has no game with this id."]}`, `{"categories": [...]}` (empty or unknown value)

### Editing

- `PATCH /games/{id}/` body `{"categories": ["SOLO"]}` (at least one; duplicates dropped). Only categories are
  editable; RAWG data changes only through refresh
- `PUT /games/{id}/status/` body `{"status": "COMPLETED"}` sets or changes the logged-in admin's own status
- Reviews work on a game with any status or none

### Refresh from RAWG

- One game (detail page button) or all games (list page button). Copies name, description, cover, release date, rating
  and genres from RAWG; never touches categories, statuses or reviews
- A game RAWG no longer has stays unchanged: `not_found: true` (one game) or listed in `not_found` (all games)
- Refreshing all sends one RAWG request per game, so it can take a while: show a spinner

### Game randomizer: `GET /games/random/`

| Param | Values | Required |
|-------|--------|----------|
| `status` | [play status](#enums) | yes |
| `status_scope` | `mine` (you have this status) or `both` (every admin has it) | yes |
| `genre` | genre id (`""` = any) | no |
| `category` | [game category](#enums) (`""` = any) | no |

200 Game detail. 404 `{"detail": "No game matches these filters."}`. 400 on a bad value or
`{"genre": ["Unknown genre."]}`.

### RAWG errors

Search, add and refresh give 503 with a `detail` such as `"RAWG took too long to answer. Try again."`,
`"RAWG is unavailable right now. Try again later."`, `"The RAWG request limit is used up."`,
`"RAWG rejected the API key. Check RAWG_API_KEY."`. Nothing is saved. Show the `detail`.

## Exercises

Read: any logged-in user. Write and randomizer: admins. Exercises are never deleted, only archived.

### Exercise (list item)

```json
{
  "id": 9,
  "name": "Push-up",
  "muscle_categories": ["CHEST", "ARMS"],
  "load_category": "BODYWEIGHT",
  "intensity": 2,
  "archived_at": null,
  "ratings": {"alice": 7, "bob": 6},
  "combined_rating": 6.5
}
```

`archived_at`: datetime when archived, `null` when active.

### Exercise (detail)

List fields plus `description` (string), `links` (`[Link, ...]`) and `reviews` (`[Review, ...]`).

### Endpoints

| Method | Path | Who | Success |
|--------|------|-----|---------|
| GET | `/exercises/` | any | 200 `[Exercise list item, ...]` |
| GET | `/exercises/{id}/` | any | 200 Exercise detail (archived ones too) |
| POST | `/exercises/` | admin | 201 Exercise detail |
| PATCH | `/exercises/{id}/` | admin | 200 Exercise detail |
| POST | `/exercises/{id}/archive/` | admin | 200 Exercise detail; 409 `{"detail": "This exercise is already archived."}` |
| POST | `/exercises/{id}/restore/` | admin | 200 Exercise detail; 409 `{"detail": "This exercise is not archived."}` |
| GET | `/exercises/random/` | admin | 200, see below |
| POST / PATCH / DELETE | `/exercises/{id}/review/` | admin | see [Review endpoints](#review-endpoints-recipes-games-exercises) |
| POST | `/exercises/{id}/links/`, `/exercises/{id}/links/refresh/` | admin | see [Link endpoints](#link-endpoints-recipes-exercises) |
| DELETE | `/exercises/{id}/links/{link_id}/` | admin | see [Link endpoints](#link-endpoints-recipes-exercises) |

No `PUT`, no `DELETE /exercises/{id}/`.

### List query parameters

| Param | Values | Effect |
|-------|--------|--------|
| `search` | text | name contains it (case-insensitive) |
| `muscle` | one [muscle category](#enums) | exercises having it |
| `load` | one [load category](#enums) | filter |
| `intensity` | 1-5 | exact match |
| `archived` | `true` | lists archived exercises instead of active ones (admins only; regular users get 403) |
| `ordering` | `combined_rating`, `rating:<admin username>`, `-` prefix for highest first | unrated last |

Default: active exercises only, newest first.

### Create / edit body (JSON)

| Field | Type | Create | Edit |
|-------|------|--------|------|
| `name` | string, up to 200, unique ignoring case (archived included) | required | optional |
| `description` | string | required | optional |
| `muscle_categories` | list of [muscle categories](#enums), at least one (duplicates dropped) | required | optional |
| `load_category` | [load category](#enums) | required | optional |
| `intensity` | integer 1-5 | required | optional |
| `links` | list of URLs | optional | not accepted: use the link endpoints |

Duplicate name: 400 `{"name": ["An exercise with this name already exists."]}`.

### Archived exercises

- Read-only: `PATCH`, review and link add / delete give 409
  `{"detail": "This exercise is archived. Restore it first."}`. Link refresh still works
- Hidden from the default list and the randomizer, still shown inside plans and openable by id
- Show a "restore" button to admins

### Training randomizer: `GET /exercises/random/`

Pre-fills the plan editor; nothing is saved. All params optional.

| Param | Values | Default |
|-------|--------|---------|
| `count` | 1-20 | 5 |
| `muscle` | comma-separated [muscle categories](#enums), any matches, e.g. `CHEST,BACK` | any |
| `load` | comma-separated [load categories](#enums), any matches, e.g. `LIGHT,MEDIUM` | any |
| `intensity_min` | 1-5 | none |
| `intensity_max` | 1-5, not below `intensity_min` | none |

200: `{"exercises": [Exercise list item, ...]}`, active exercises only, each at most once, random order. Fewer than
`count` when too few match, `[]` when none do. 400 on invalid values, e.g.
`{"non_field_errors": ["Value error, intensity_min can't be greater than intensity_max."]}`.

## Training plans

Read: any logged-in user. Create and favourites: admins. Plans are immutable and never deleted: "editing" saves a new
plan pointing to the old one through `source_plan`.

### Plan

```json
{
  "id": 21,
  "name": "Monday push",
  "user": "alice",
  "source_plan": 17,
  "mode": "RANDOM_EDIT",
  "created_at": "2026-12-03T14:05:12.123456+02:00",
  "is_favourite": true,
  "exercises": [
    {"id": 9, "name": "Push-up", "muscle_categories": ["CHEST", "ARMS"], "load_category": "BODYWEIGHT", "intensity": 2, "is_archived": false}
  ]
}
```

- `user`: who built it (username) or `null`
- `source_plan`: id of the plan it was copied from, `null` for a brand-new plan
- `mode`: [plan mode](#enums)
- `is_favourite`: whether the logged-in admin favourited it (always `false` for regular users)
- `exercises`: in plan order; `id` is the exercise id; an exercise may appear several times. `is_archived: true` marks
  exercises that must be restored before the plan can be edited

### Endpoints

| Method | Path | Who | Success |
|--------|------|-----|---------|
| GET | `/plans/` | any | 200 `[Plan, ...]` |
| GET | `/plans/{id}/` | any | 200 Plan (any version) |
| POST | `/plans/` | admin | 201 Plan |
| PUT | `/plans/{id}/favourite/` | admin | 204 (repeatable) |
| DELETE | `/plans/{id}/favourite/` | admin | 204 (repeatable) |

No `PATCH`, `PUT` or `DELETE` on a plan.

### List query parameters

| Param | Effect |
|-------|--------|
| (none) | latest versions only (plans nothing was copied from), newest first |
| `history=true` | every version |
| `favourite=true` | the logged-in admin's favourites, including ones edited since (empty for regular users) |

### Create body

```json
{"name": "Monday push", "mode": "RANDOM_EDIT", "exercises": [9, 4, 9], "source_plan": 17}
```

| Field | Rules |
|-------|-------|
| `name` | required, up to 200 characters |
| `mode` | required [plan mode](#enums), set by the frontend |
| `exercises` | required ordered exercise ids, at least one, repeats allowed |
| `source_plan` | optional plan id when editing an existing plan, else omit or `null` |

- `mode` when copying (with `source_plan`): a copy of a `RANDOM` or `RANDOM_EDIT` plan must be `RANDOM_EDIT`, a copy
  of a `MANUAL` plan must be `MANUAL`; otherwise 400 `{"mode": ["A copy of this plan must use RANDOM_EDIT."]}`. The API
  doesn't check `mode` for a brand-new plan: send `RANDOM` for a randomizer result and `MANUAL` for one built by hand
- 409 `{"detail": "This exercise is archived. Restore it first."}` when an exercise is archived, or when the source
  plan contains an archived exercise (even if the copy drops it)
- 400 `{"exercises": ["Unknown exercise ids: [999]."]}`, `{"source_plan": ["Invalid pk \"999\" - object does not exist."]}`
- Favourites are personal to each admin and never copied to a new version: after saving an edit, the admin may want to
  favourite the new plan

## Links refresh (all objects)

`POST /links/refresh/` (admins, no body) fills in missing YouTube info of every recipe and exercise link. 200:

```json
{"filled": 3, "not_found": [{"url": "https://youtu.be/xyz", "type": "recipe", "object_id": 12}]}
```

- `type`: `recipe` or `exercise`; `object_id` is that object's id, so the UI can link to its page
- A removed video on a shared exercise link appears once per exercise using it
- YouTube down: 503, nothing changes

## Enums

| Name | Values |
|------|--------|
| Cooking method | `BAKED`, `FRIED`, `BOILED`, `STEWED`, `GRILLED`, `STEAMED`, `RAW`, `OTHER` |
| Game category | `SOLO`, `COOP`, `MULTIPLAYER` |
| Play status | `PLANNED`, `PLAYING`, `COMPLETED`, `DROPPED` |
| Muscle category | `CHEST`, `BACK`, `SHOULDERS`, `ARMS`, `CORE`, `LEGS` |
| Load category | `BODYWEIGHT`, `LIGHT`, `MEDIUM`, `HEAVY` |
| Plan mode | `RANDOM`, `RANDOM_EDIT`, `MANUAL` |
| Import status | `PENDING`, `SUCCESS`, `FAILED` |
| User status | `pending`, `active`, `banned` |
| Food randomizer mode | `naive`, `smart` |
| Game randomizer scope | `mine`, `both` |

Enum values are sent and returned as is; labels for the UI are up to the frontend. Muscle and load categories are a
basic set that may grow.

## Frontend notes

- Admin usernames: there's no endpoint listing admins. Take them from the keys of `ratings` / `statuses` on any item
  (every admin is always present there, with `null` when they have nothing)
- Uploaded images (`cover_image`, gallery `image`) are absolute URLs on this backend under `/media/`. The backend
  serves them only while `DEBUG` is on
- Cross-origin: the backend has no CORS setup yet. A frontend served from another origin (another port counts) is
  blocked by the browser until CORS is added on the backend, or the frontend is served from the same origin / through a
  proxy
- Show `detail` texts from 409 and 503 responses to the user as is; they are written for people
- Long-running actions with a spinner: adding links (YouTube call), game search / add / refresh (RAWG), refresh all
  games, starting a recipe import (Octo)

## Endpoint index

| Method | Path | Who |
|--------|------|-----|
| POST | `/auth/register/` | anyone |
| POST | `/auth/login/` | anyone |
| POST | `/auth/refresh/` | anyone with a refresh token |
| POST | `/auth/logout/` | anyone with a refresh token |
| GET | `/auth/me/` | logged in |
| GET | `/users/` | admin |
| POST | `/users/{id}/approve/`, `reject/`, `ban/`, `unban/` | admin |
| GET | `/recipes/`, `/recipes/{id}/` | logged in |
| POST | `/recipes/` | admin |
| PATCH, DELETE | `/recipes/{id}/` | admin |
| POST | `/recipes/{id}/images/` | admin |
| DELETE | `/recipes/{id}/images/{image_id}/` | admin |
| GET | `/recipes/{id}/comments/` | logged in |
| POST | `/recipes/{id}/comments/` | regular user |
| DELETE | `/recipes/{id}/comments/{comment_id}/` | author or admin |
| POST, PATCH, DELETE | `/recipes/{id}/review/` | admin |
| POST | `/recipes/{id}/links/`, `/recipes/{id}/links/refresh/` | admin |
| DELETE | `/recipes/{id}/links/{link_id}/` | admin |
| GET | `/ingredients/?search=` | logged in |
| POST | `/ingredients/` | admin |
| DELETE | `/ingredients/{id}/` | admin |
| GET | `/ingredients/random/` | admin |
| GET | `/recipe-imports/`, `/recipe-imports/{id}/` | admin |
| POST | `/recipe-imports/` | admin |
| POST | `/recipe-imports/{id}/refresh/` | admin |
| POST | `/recipe-imports/webhook/` | Octo only (signed) |
| GET | `/games/`, `/games/{id}/`, `/games/genres/` | logged in |
| GET | `/games/search/`, `/games/random/` | admin |
| POST | `/games/` | admin |
| PATCH, DELETE | `/games/{id}/` | admin |
| PUT, DELETE | `/games/{id}/status/` | admin |
| POST | `/games/{id}/refresh/`, `/games/refresh/` | admin |
| POST, PATCH, DELETE | `/games/{id}/review/` | admin |
| GET | `/exercises/`, `/exercises/{id}/` | logged in |
| GET | `/exercises/random/` | admin |
| POST | `/exercises/` | admin |
| PATCH | `/exercises/{id}/` | admin |
| POST | `/exercises/{id}/archive/`, `/exercises/{id}/restore/` | admin |
| POST, PATCH, DELETE | `/exercises/{id}/review/` | admin |
| POST | `/exercises/{id}/links/`, `/exercises/{id}/links/refresh/` | admin |
| DELETE | `/exercises/{id}/links/{link_id}/` | admin |
| GET | `/plans/`, `/plans/{id}/` | logged in |
| POST | `/plans/` | admin |
| PUT, DELETE | `/plans/{id}/favourite/` | admin |
| POST | `/links/refresh/` | admin |
