# AI Shorts & Reels Office (Trend-First, Autonomous)

An autonomous digital office of **1 Manager + 7 Employee Agents** running on **GitHub Actions** during India hours (`08:00–19:00 Asia/Kolkata`), with a mobile-friendly **Owner Dashboard** hosted free on **GitHub Pages**.

Every slot is **trend-first and all-topic**: there is **no fixed niche, pillar, category allowlist, static topic pool, or evergreen fallback pretending to be trending**. Fresh live trend signals decide every topic, and each topic must carry a real source, evidence, URL, and fetched timestamp. If no safe live signal is available, the slot fails honestly and publishes nothing.

## What the Pipeline Does

- **Live trend research before every slot** (office) / **every run** (IG Reels):
  - Google Trends India
  - Google News India top stories (English + Hindi + world)
  - YouTube Trending India (all categories)
  - YouTube trending Shorts (broad India queries)
  - Optional public signals (Reddit India + Hacker News)
  - Only safety, legal, factual, and duplicate filters are applied; any safe category is allowed (sports, weather, politics, movies, money, science, tech, exams, culture, world news, etc.).
  - Trends are re-fetched immediately before each scheduled slot — never reused from a static topic pool.
- **Strict quality gates (office + IG)**:
  - Runtime target: **28–38 seconds** (target ~32s), **8 micro-beats**
  - **78–112 spoken words**
  - LLM critic **>= 8/10** with no score faking; unsafe/risky/copyright/boilerplate/profanity checks
  - Concrete, distinct scene visuals, **>= 6 stock/visual queries**, no placeholder-heavy sets
  - Fresh trend anchor (**<= 12h old**), hook/title/hashtag checks
  - Final output verified at **1080x1920**, 30 FPS (IG), with an audio stream
- **Agnes AI hero clips** (cinematic/illustrative only):
  - Model `agnes-video-2.5-flash`, **720P 9:16**, 4–8s clips (default 5s), cached by prompt/model/seed
  - **YouTube:** 1–2 hero clips per video (hook + twist scenes by default; config `agnes_clips_per_video: 2`)
  - **Instagram Reels:** 1 hero clip per Reel (`agnes_clips_per_reel: 1`)
  - Prompts stay **stylized/illustrative/symbolic** — never fake realistic imagery of real people, celebrities, logos, or real events
  - Automatic fallback to the existing AI-art/stock pipeline on timeout or any Agnes error
  - `AGNES_API_KEY` lives **only in GitHub Secrets / runtime environment** — never in the repo or chat
  - Portrait rotation fix enabled with `AGNES_FIX_V25_PORTRAIT_ROTATION=1` (default on)
- **Instagram Reels pipeline** (`daily_ig_reels.yml`):
  - Trend-first Gen Z English Reels, 1080x1920 Lanczos 30 FPS, 48k AAC, strict 28–38s window
  - One Agnes hero clip per Reel with automatic fallback
  - Policy guard blocks external clips/reuploads, enforces `source_type=original_ai`, rejects silent-test audio live, and quarantines failed live clips to `review_hold/`
  - Rubric-based `production_score` computed from actual gates (never a fake count-only 100)
- **Owner Dashboard:** `dashboard/` shows topics, live trend source/evidence links, Agnes clips, QA/critic scores, and run history.

## Honest Limits

- **Agnes video generation may consume credits/quota:** hero clips are a premium visual; the pipeline stays reliable because every Agnes call has a timeout and falls back to stock/AI art.
- **Trending copyrighted Instagram music by API:** Instagram Graph API does not allow attaching licensed Reels songs — the pipeline uses generated royalty-free tracks in `assets/music/`.
- **Cloudflare R2 without payment verification:** Cloudflare R2 gives 10 GB/month free, though Cloudflare may sometimes ask for a card/PayPal during account activation. A temporary GitHub Release asset is used as fallback.
- **Exact-minute GitHub cron:** scheduled workflows can start 5–25 minutes late, so the office wakes every 30 minutes and checks slot times; scheduled runs require recent live trend research before producing each slot.
- **Policy risk:** YouTube and Instagram penalize repetitive low-effort automation; keep scripts original/factual, and always review dry-run artifacts before enabling live publishing.

---

## Step-by-Step Setup Guide (Non-Technical)

### 1. Create / Update the GitHub Repository & Protect It
1. Sign in to [github.com](https://github.com) and open the repository (for example `AUTOMATION`). Public is recommended for free GitHub Actions minutes.
2. Keep `src/`, `scripts/`, `config/`, `dashboard/`, `data/`, `ig_data/`, `assets/`, `.github/`, `requirements.txt`, and `README.md` in the repo root.
3. Go to **Settings → Code security and analysis** and enable **Secret scanning** and **Push protection**.
4. Go to **Settings → Branches → Add branch ruleset** on `main` so only you can edit `.github/workflows/`.
5. **Never commit `.env` or `local.properties` or any API key.** The repo includes a pre-commit secret scan (`python -m src.secret_scan`).

### 2. Repository Variables (Actions → Variables)
Go to **Settings → Secrets and variables → Actions → Variables tab**:
- `OFFICE_LANGUAGE` — optional (`Hindi` / `Hinglish` / `English`)
- `DRY_RUN` — **do not create / keep `true` while testing.** Scheduled workflows stay **paused unless repository variable `DRY_RUN` is exactly `false`**. Set it to `false` only after you explicitly approve live scheduled publishing.
- There is **no `OFFICE_NICHE` variable** — every topic is chosen from live trend signals.

### 3. GitHub Secrets (Encrypted, Never Exposed)
Go to **Settings → Secrets and variables → Actions → Secrets tab → New repository secret**:

| Secret Name | Where to Get It |
|---|---|
| `AGNES_API_KEY` | Agnes AI dashboard/API key for `agnes-video-2.5-flash`. Store only in GitHub Secrets; rotate immediately if ever pasted in chat. |
| `GROQ_API_KEY` | [console.groq.com/keys](https://console.groq.com/keys) (free tier, no card) |
| `GEMINI_API_KEY` | [aistudio.google.com/app/api-keys](https://aistudio.google.com/app/api-keys) (optional backup) |
| `OPENROUTER_API_KEY` | [openrouter.ai/keys](https://openrouter.ai/keys) (optional free-router backup) |
| `PEXELS_API_KEY` | [pexels.com/api](https://www.pexels.com/api/) (free account) |
| `PIXABAY_API_KEY` | [pixabay.com/api/docs](https://pixabay.com/api/docs/) (free backup) |
| `HF_TOKEN` | [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) (optional free image fallback) |
| `YT_CLIENT_ID` | Google Cloud Console OAuth Desktop Client |
| `YT_CLIENT_SECRET` | Google Cloud Console OAuth Desktop Client |
| `YT_REFRESH_TOKEN` | Generated once with `python -m src.get_yt_token client_secret.json` |
| `IG_ACCESS_TOKEN` | Meta Developers Graph API long-lived token |
| `IG_USER_ID` | Your Instagram Business Account ID |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL` | Cloudflare R2 dashboard (public MP4 URL for Instagram) |
| `PRIVATE_BRAIN_REPO`, `PRIVATE_BRAIN_TOKEN` | *(Optional)* private GitHub repo + fine-grained PAT to hide `team_playbook.md` & performance state |

### 4. Get Your YouTube Refresh Token (One Time)
1. Open [console.cloud.google.com](https://console.cloud.google.com/) and create a project.
2. Enable **YouTube Data API v3** and **YouTube Analytics API**.
3. Go to **OAuth consent screen → External**, add your Gmail under **Test users**, and add scopes `youtube.upload` and `youtube.readonly`.
4. Go to **Credentials → Create Credentials → OAuth client ID → Desktop app** and download the JSON (never commit it).
5. Run locally once: `python -m src.get_yt_token client_secret.json`, sign in, and copy `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, and `YT_REFRESH_TOKEN` into GitHub Secrets.

### 5. Set Up Instagram Business + Meta App
1. Switch your Instagram account to **Professional → Business** (or Creator) and link it to a Facebook Page you own.
2. Go to [developers.facebook.com](https://developers.facebook.com/) → **My Apps → Create App → Business**.
3. Add **Instagram Graph API**, generate a User Access Token with `instagram_basic`, `instagram_content_publish`, and `instagram_manage_insights` (required for the Check Views Sync workflow), exchange it for a 60-day long-lived token, and save `IG_ACCESS_TOKEN` and `IG_USER_ID` in GitHub Secrets.

### 6. Set Up Cloudflare R2 (Optional, for Instagram Video URLs)
1. Log in to [dash.cloudflare.com](https://dash.cloudflare.com/) → **R2 Object Storage → Create bucket**.
2. In **Settings → Public access**, enable `r2.dev` subdomain and copy the URL to `R2_PUBLIC_BASE_URL`.
3. In **Manage R2 API Tokens**, create an **Object Read & Write** token for that bucket and save `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET_NAME` in GitHub Secrets.

### 7. Dry-Run Pilot First (Required Before Any Live Run)
1. Enable GitHub Pages: **Settings → Pages → Source: Deploy from a branch**, select **`main`** and **`/ (root)`** → **Save**.
2. Open your dashboard at `https://<your-username>.github.io/AUTOMATION/dashboard/`.
3. Go to **Actions → AI Shorts & Reels Office → Run workflow**:
   - `force_all`: **`true`**
   - `dry_run`: **`true`** (default)
   - Expected pilot: **1 YouTube Short video x 2 Agnes hero clips** (`dry_run_max_slots: 1` in `config/config.yaml`), no live publish, and **no tracked state mutation**.
4. Download the workflow **artifact** (`office-run-<run_number>`) to review the video, thumbnail, and dry-run run log (`data/dry_run/runs/*.json`). Dry-run office state is isolated under `data/dry_run/` (untracked) and never committed.
5. Optional IG dry-run: **Actions → Daily Instagram Reels Pipeline → Run workflow** with `dry_run: true`. Note: each test candidate may spend one Agnes clip (`--max-candidates 2`), and rendered Reels/logs are uploaded as artifacts; `ig_brain.json` / `posted_history.json` are not saved in dry-run.
6. Only after you explicitly approve the results: set repository variable `DRY_RUN=false` (to enable scheduled live runs) or manually dispatch with `dry_run=false`. Scheduled runs remain skipped until then.

### 8. Local Checks
```bash
python -m compileall -q src scripts tests
python -m unittest discover -s tests -v
python -m src.secret_scan
```

---

## Emergency: If Any Secret Ever Leaks
1. **Agnes AI:** revoke/rotate the leaked `AGNES_API_KEY` in the Agnes dashboard and update GitHub Secrets.
2. **YouTube:** Google Cloud Console → Credentials → Delete the OAuth Client ID, then remove app access at [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
3. **Instagram:** Meta App Dashboard → Roles/Settings → Revoke tokens and reset App Secret.
4. **Cloudflare R2:** R2 → Manage R2 API Tokens → Revoke token immediately.
5. **GitHub:** Settings → Developer settings → Personal access tokens → Revoke token immediately.
