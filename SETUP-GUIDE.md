# Flying Turbo AI news bot: setup

A separate, completely free bot for **flyingturbo.com**. It has its own GitHub repository, its own Gemini key and its own Google login, so it never touches TurboDrive.

Every 3 hours it reads aviation news (Kochi and Kerala airports, Gulf flights, airlines, aircraft, IAF), writes original Malayalam articles with Gemini's free tier, and saves them as **drafts** in the Flying Turbo blog.

## The 5 secrets
Add each in this repository: **Settings → Secrets and variables → Actions → New repository secret**.

| Secret name | Where to get it |
|---|---|
| `GEMINI_API_KEY` | Step 1 |
| `GOOGLE_CLIENT_ID` | Step 2 |
| `GOOGLE_CLIENT_SECRET` | Step 2 |
| `GOOGLE_REFRESH_TOKEN` | Step 3 |
| `FLYINGTURBO_BLOG_ID` | Step 4 |

Until all 5 are added, runs skip quietly.

## Step 1: Gemini key (free, own quota)
1. Open **aistudio.google.com → Get API key → Create API key**.
2. Choose **Create API key in new project** and name the project **Flying Turbo**.
3. Copy the key into the secret `GEMINI_API_KEY`.
4. **Don't add billing.** Without billing it can never charge you.

## Step 2: Google login for Blogger
1. Open **console.cloud.google.com** and pick the **Flying Turbo** project at the top.
2. Search **Blogger API** → **Enable**.
3. Search **Google Auth Platform** → **Get started**: app name `Flying Turbo Bot`, your Gmail, **External**, then finish. Under **Audience**, add your Gmail as a **test user**, then click **Publish app** so the login doesn't expire after 7 days.
4. **Clients → + Create client** → **Web application**, name `flyingturbo-bot`. Under **Authorised redirect URIs** add `https://developers.google.com/oauthplayground` → **Create**.
5. Copy **Client ID** into `GOOGLE_CLIENT_ID` and **Client secret** into `GOOGLE_CLIENT_SECRET` straight away (the secret shows only once; also click **Download JSON** as a backup).

## Step 3: Refresh token
1. Open **developers.google.com/oauthplayground**.
2. ⚙️ (top right) → tick **Use your own OAuth credentials** → paste the Client ID and secret → Close.
3. In **Input your own scopes**, paste `https://www.googleapis.com/auth/blogger` → **Authorize APIs**.
4. Sign in with the Google account that owns the Flying Turbo blog. On "Google hasn't verified this app" click **Advanced → Go to Flying Turbo Bot**, then allow.
5. Click **Exchange authorization code for tokens** and copy the **Refresh token** (starts with `1//`) into `GOOGLE_REFRESH_TOKEN`.

## Step 4: Blog ID
In Blogger, open the Flying Turbo blog. The address bar shows `blogID=` and a long number. Copy the number into `FLYINGTURBO_BLOG_ID`.

## Step 5: First run
**Actions → Flying Turbo AI news bot → Run workflow.** After 3–8 minutes, open the run: the summary lists every draft. Then check **Blogger → Posts → Drafts**.

📵 Never screenshot or share a key, secret or token.

## Daily routine
1. Blogger app → Flying Turbo → **Drafts**.
2. If a draft has a yellow **EDITOR CHECK** box, check those points against the source link at the bottom, then delete the box.
3. Add a photo, check the label, **Publish**.

**Your own notes:** create a draft titled `AI: <topic>`, type the facts, save. The next run turns it into a full Malayalam article (still a draft).

## Settings (`config.json`)
- `max_drafts_per_run`: drafts per run (default 4)
- `auto_publish`: keep `false`
- `feeds`: the Google News searches the bot follows
- `labels`: must match the website menu labels
