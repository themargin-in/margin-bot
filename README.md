# margin. — auto news page

Posts Indian business / startup / markets news to Instagram every 30 min, fully hands-off.

**How it works:**
- **Find:** news feeds → fresh stories, duplicates dropped
- **Write:** Claude rewrites each story into a category, headline, one-line summary, the key number and a caption, using only facts from the source
- **Design:** the branded card is rendered as a 1080×1350 JPEG
- **Post:** Instagram's official API
- **Runs on:** GitHub Actions, free on a public repo. No server, no laptop needed.

Defaults: about 36 posts a day, nothing between 1am and 7am IST, and **dry run ON**, so nothing posts until you switch it off.

---

## Setup (do this on a laptop, about 30 min)

### 1. Instagram
Create the page and switch it to a **Professional account** (Settings → Account type → Business or Creator).

### 2. GitHub repo
1. Make a free GitHub account and create a **new public repository** (public = unlimited free Actions minutes; your keys stay hidden in Secrets).
2. Upload everything in this folder. **Check that the `.github/workflows/` folder made it**: drag-and-drop on Mac often skips hidden folders. If it's missing, go to Add file → Create new file, type `.github/workflows/post.yml` as the name, and paste the file in. Do the same for `refresh-token.yml`.

### 3. Claude API key
Go to console.anthropic.com, then **API Keys**, then **Create key**. Add about $10 of credit.

### 4. Instagram API token
1. developers.facebook.com, then **My Apps**, then **Create app**. Pick the Instagram use case ("Manage messaging & content on Instagram").
2. Go to **API setup with Instagram login**, add your Instagram account, and click **Generate token**.
3. Copy the **token** and the **Instagram user ID** shown there.
   Permissions needed: `instagram_business_basic` and `instagram_business_content_publish`.

### 5. Add secrets
Repo → Settings → Secrets and variables → Actions → **New repository secret**:

| Name | Value |
|---|---|
| `ANTHROPIC_API_KEY` | from step 3 |
| `IG_USER_ID` | from step 4 |
| `IG_ACCESS_TOKEN` | from step 4 |
| `GH_PAT` | from step 6 |

### 6. Auto-renew the Instagram token (it expires every 60 days)
GitHub → your profile → Settings → Developer settings → **Fine-grained tokens** → Generate.
Give it access to this repo only, with **Secrets: Read and write**. Save it as the `GH_PAT` secret.
The weekly `refresh-token` workflow then keeps the bot alive without you touching it.

### 7. Turn it on
1. Repo → **Actions** tab → enable workflows.
2. Open **post**, click **Run workflow**, and check that it goes green.
3. Dry run saves each card in the `previews/` folder. Look at a day of them.
4. Happy? In `config.yaml` set `dry_run: false` and commit. It's live.

---

## Changing things

Everything is in `config.yaml`:
- **Name / handle / colours:** the `brand:` section
- **Niche:** the `niche:` text plus the `feeds:` list (any RSS feed works; Google News search feeds work for any topic)
- **Volume:** `max_posts_per_day` (keep it under 50, Instagram's API cap) and `quiet_hours_ist`
- **Writing quality:** `ai.model`

**Preview the design locally:** `pip install -r requirements.txt`, then render a sample with `render.py`.

## When something breaks
- **Red run in Actions:** open it; the log says what failed (usually an expired token or no API credit).
- **Same story twice:** lower the `0.72` similarity number in `bot.py`, or let the AI catch it (it sees the last 30 posts).
- **Off-topic posts:** tighten the `niche:` text or remove the feed that's causing them.
- **GitHub's scheduler can run 5–20 min late at busy times.** That's normal.

## Costs
- **GitHub:** free (public repo)
- **Claude API:** roughly ₹500–1,000/month at about 36 posts a day. Check the usage page after day one.
- **Instagram API:** free

## Rules this bot follows (don't remove them)
- **No photos from news sites.** Those are Getty/AP/agency images, and copyright strikes get pages killed. The card is built around the number instead.
- **Facts only from the source.** The AI is told to leave the number empty rather than guess.
- **Every post credits its source** in the card and the caption.
