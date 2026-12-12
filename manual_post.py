"""Publish hand-written stories from manual/*.json (title, slug, labels, html). Moves each to manual/done/ after publishing."""
import glob, json, os, shutil, requests

def token():
    r = requests.post("https://oauth2.googleapis.com/token", data={"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"],
        "grant_type": "refresh_token"}, timeout=30)
    r.raise_for_status(); return r.json()["access_token"]

base = "https://www.googleapis.com/blogger/v3/blogs/" + os.environ["FLYINGTURBO_BLOG_ID"]
h = {"Authorization": "Bearer " + token()}
os.makedirs("manual/done", exist_ok=True)
for f in sorted(glob.glob("manual/*.json")):
    p = json.load(open(f, encoding="utf-8"))
    body = {"title": p["slug"].replace("-", " "), "content": p["html"], "labels": p.get("labels", [])}
    r = requests.post(base + "/posts", headers=h, params={"isDraft": "false"}, json=body, timeout=60)
    print("CREATE", r.status_code, r.text[:200] if r.status_code >= 300 else "")
    r.raise_for_status(); post = r.json()
    r = requests.patch(base + "/posts/" + post["id"], headers=h, json={"title": p["title"]}, timeout=60)
    r.raise_for_status()
    print("PUBLISHED", post["url"])
    shutil.move(f, "manual/done/" + os.path.basename(f))
