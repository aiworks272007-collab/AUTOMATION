# AI Shorts & Reels Office (100% Free, Autonomous)

An autonomous digital office of **1 Manager + 7 Employee Agents** running on **GitHub Actions (free tier)** during India office hours (`08:00–19:00 Asia/Kolkata`), with a mobile-friendly **Owner Dashboard** hosted free on **GitHub Pages**.

## What IS Possible for ₹0 vs What Is NOT (Honest Limits)

- **Possible for ₹0:** Free trend research (`pytrends`, Google Trends/News RSS, Reddit public JSON), free LLM scripts (Groq / Gemini / GitHub Models), free neural voiceover (`edge-tts`), free stock visuals (Pexels / Pixabay), free `ffmpeg` `1080x1920` Ken Burns editing + burned-in captions + royalty-free music, YouTube Data API v3 uploads (`4/day` safely inside the free `10,000 units/day` quota), GitHub Actions unlimited minutes (public repo), and GitHub Pages dashboard.
- **NOT possible for ₹0:**
  1. **True AI generative video (Sora/Veo/Runway):** No unlimited free API exists — substituted with stock/AI hook images + smooth `ffmpeg` Ken Burns zoom/pan motion.
  2. **Trending copyrighted Instagram music by API:** Instagram Graph API does not allow attaching licensed Reels songs — substituted with royalty-free tracks in `assets/music/`.
  3. **Cloudflare R2 without payment verification:** Cloudflare R2 gives 10 GB/month free, though Cloudflare sometimes asks for a card/PayPal during account activation.
  4. **Exact-minute GitHub cron:** Scheduled workflows can start 5–25 minutes late, so the workflow wakes up every 30 minutes and checks `data/schedule.json`.
  5. **Policy risk:** YouTube and Instagram penalize repetitive low-effort automation; keep scripts original, factual, and varied, and review the first week with `dry_run: true`.

---

## Step-by-Step Setup Guide (Non-Technical)

### 1. Create the GitHub Repository & Protect It
1. Sign in to [github.com](https://github.com) and click **+ → New repository**.
2. Name it `AUTOMATION`, choose **Public** (for unlimited free GitHub Actions), and click **Create repository**.
3. Upload all files from the root of this repository (`src/`, `config/`, `dashboard/`, `data/`, `assets/`, `.github/`, `requirements.txt`, `README.md`) directly into the root of `main`.
4. Go to **Settings → Code security and analysis** and enable **Secret scanning** and **Push protection** (both free on public repos).
5. Go to **Settings → Branches → Add branch ruleset** on `main` so only you can edit `.github/workflows/`.

### 2. Add Repository Variables (Safe Public Settings)
Go to **Settings → Secrets and variables → Actions → Variables tab → New repository variable**:
- `OFFICE_NICHE`: Your niche (e.g. `Amazing Science and AI Facts`)
- `OFFICE_LANGUAGE`: Your language (e.g. `English` or `Hindi`)
- `DRY_RUN`: `true` (keep `true` for week 1; change to `false` when ready to publish live)

### 3. Add GitHub Secrets (Encrypted, Never Exposed)
Go to **Settings → Secrets and variables → Actions → Secrets tab → New repository secret**:

| Secret Name | Where to Get It (Free) |
|---|---|
| `GROQ_API_KEY` | [console.groq.com/keys](https://console.groq.com/keys) (Free, no card, ~14,400/day) |
| `GEMINI_API_KEY` | [aistudio.google.com/app/api-keys](https://aistudio.google.com/app/api-keys) (Optional backup) |
| `PEXELS_API_KEY` | [pexels.com/api](https://www.pexels.com/api/) (Free account) |
| `PIXABAY_API_KEY` | [pixabay.com/api/docs](https://pixabay.com/api/docs/) (Free backup) |
| `YT_CLIENT_ID` | Google Cloud Console OAuth Desktop Client |
| `YT_CLIENT_SECRET` | Google Cloud Console OAuth Desktop Client |
| `YT_REFRESH_TOKEN` | Generated once with `python -m src.get_yt_token client_secret.json` |
| `IG_ACCESS_TOKEN` | Meta Developers Graph API Long-Lived Token |
| `IG_USER_ID` | Your Instagram Business Account ID |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL` | Cloudflare R2 Dashboard (for Instagram public MP4 URL) |
| `PRIVATE_BRAIN_REPO`, `PRIVATE_BRAIN_TOKEN` | *(Optional)* Private GitHub repo (`user/private-brain`) + fine-grained PAT to hide `team_playbook.md` & `performance.json` |

### 4. Get Your YouTube Refresh Token (One Time)
1. Open [console.cloud.google.com](https://console.cloud.google.com/) and create a project.
2. Enable **YouTube Data API v3** and **YouTube Analytics API**.
3. Go to **OAuth consent screen → External**, add your Gmail under **Test users**, and add scopes `youtube.upload` and `youtube.readonly`.
4. Go to **Credentials → Create Credentials → OAuth client ID → Desktop app** and download the JSON.
5. Run locally once: `python -m src.get_yt_token client_secret.json`, sign in, and copy `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, and `YT_REFRESH_TOKEN` into GitHub Secrets.

### 5. Set Up Instagram Business + Meta App (Free)
1. Switch your Instagram account to **Professional → Business** (or Creator) and link it to a Facebook Page you own.
2. Go to [developers.facebook.com](https://developers.facebook.com/) → **My Apps → Create App → Business**.
3. Add **Instagram Graph API**, generate a User Access Token with `instagram_basic` and `instagram_content_publish`, exchange it for a 60-day long-lived token, and save `IG_ACCESS_TOKEN` and `IG_USER_ID` in GitHub Secrets.

### 6. Set Up Free Cloudflare R2 Bucket (For Instagram Video URLs)
1. Log in to [dash.cloudflare.com](https://dash.cloudflare.com/) → **R2 Object Storage → Create bucket**.
2. In the bucket **Settings → Public access**, enable `r2.dev` subdomain and copy the URL to `R2_PUBLIC_BASE_URL`.
3. In **Manage R2 API Tokens**, create an **Object Read & Write** token for that bucket and save `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET_NAME` in GitHub Secrets.

### 7. Enable GitHub Pages & Run Your First Dry Run
1. On GitHub, open **Settings → Pages → Source: Deploy from a branch**, select **`main`** and **`/ (root)`** → **Save**.
2. Open your phone dashboard at `https://<your-username>.github.io/AUTOMATION/dashboard/`.
3. Go to **Actions → AI Shorts & Reels Office → Run workflow**, set `force_all=true`, and click **Run workflow**.
4. Review the generated videos under the workflow's **Artifacts** and inspect your dashboard. After 1 week, set Repository Variable `DRY_RUN` to `false`.

---

## Emergency: If Any Secret Ever Leaks
1. **YouTube:** Google Cloud Console → Credentials → Delete the OAuth Client ID, then remove app access at [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
2. **Instagram:** Meta App Dashboard → Roles/Settings → Revoke tokens and reset App Secret.
3. **Cloudflare R2:** R2 → Manage R2 API Tokens → Revoke token immediately.
4. **GitHub:** Settings → Developer settings → Personal access tokens → Revoke token immediately.
