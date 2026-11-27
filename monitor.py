
import json
import os
import urllib.request
import urllib.error
from pathlib import Path

DATA_URL = "https://portwatch-vi.xyz/data/tracker.json"
WEBHOOK_URL = os.environ["DISCORD_WEBHOOK"]
STATE_FILE = Path("state.json")

MAX_FIELDS = 25


def fetch_data():
    request = urllib.request.Request(
        DATA_URL,
        headers={"User-Agent": "PortWatch-VI-Discord-Monitor/1.0"}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def load_state():
    if not STATE_FILE.exists():
        return None

    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_state(data):
    STATE_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def clean(value, limit=1000):
    if value is None:
        return "—"

    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)

    return str(value)[:limit]


def add_field(fields, name, value):
    if len(fields) >= MAX_FIELDS:
        return

    fields.append({
        "name": clean(name, 256),
        "value": clean(value, 1024),
        "inline": False
    })


def project_snapshot(data):
    result = {}

    for project in data.get("efforts", []):
        project_id = project.get("id")

        if not project_id:
            continue

        result[project_id] = {
            "name": project.get("name", project_id),
            "repo": project.get("repo"),
            "tier": project.get("tier"),
            "gta": project.get("gta", {}),
            "stats": project.get("stats", {}),
            "summary": project.get("summary"),
            "highlights": project.get("highlights", []),
            "blockers": project.get("blockers", []),
            "nuked": project.get("nuked")
        }

    return result


def history_snapshot(data):
    history = data.get("history", [])

    if not history:
        return {}

    latest = history[-1]

    return {
        "date": latest.get("date"),
        "leader": latest.get("leader"),
        "leaderId": latest.get("leaderId"),
        "top3": latest.get("top3"),
        "furthest": latest.get("furthest"),
        "tracked": latest.get("tracked")
    }


def compare_projects(old_projects, new_projects, fields):
    old_ids = set(old_projects)
    new_ids = set(new_projects)

    for project_id in sorted(new_ids - old_ids):
        project = new_projects[project_id]

        add_field(
            fields,
            "🆕 Új projekt: " + project["name"],
            f"Projekt: {project.get('repo') or 'Nincs nyilvános repository'}\n"
            f"Státusz: {project.get('tier') or '—'}\n"
            f"{project.get('summary') or ''}"
        )

    for project_id in sorted(old_ids - new_ids):
        project = old_projects[project_id]

        add_field(
            fields,
            "❌ Eltűnt projekt: " + project["name"],
            "Ez a projekt már nem szerepel az aktuális követési listában."
        )

    for project_id in sorted(old_ids & new_ids):
        old = old_projects[project_id]
        new = new_projects[project_id]
        name = new.get("name", project_id)

        # GTA VI állapotváltozások
        old_gta = old.get("gta") or {}
        new_gta = new.get("gta") or {}

        for key in sorted(set(old_gta) | set(new_gta)):
            before = old_gta.get(key)
            after = new_gta.get(key)

            if before != after:
                add_field(
                    fields,
                    f"🎮 {name} – {key}",
                    f"Régi érték: **{clean(before)}**\n"
                    f"Új érték: **{clean(after)}**"
                )

        # GitHub-statisztikák
        old_stats = old.get("stats") or {}
        new_stats = new.get("stats") or {}

        for key in ("stars", "forks", "openIssues", "commits7d", "archived", "missing"):
            before = old_stats.get(key)
            after = new_stats.get(key)

            if before != after and (before is not None or after is not None):
                add_field(
                    fields,
                    f"📊 {name} – {key}",
                    f"Régi: **{clean(before)}**\n"
                    f"Új: **{clean(after)}**"
                )

        # Projekt státusza
        if old.get("tier") != new.get("tier"):
            add_field(
                fields,
                f"📌 {name} – státuszváltozás",
                f"{clean(old.get('tier'))} → **{clean(new.get('tier'))}**"
            )

        # Eltávolítás / DMCA / leállás
        if old.get("nuked") != new.get("nuked"):
            add_field(
                fields,
                f"⚠️ {name} – eltávolítási információ",
                clean(new.get("nuked"))
            )

        # Leírás változása
        if old.get("summary") != new.get("summary"):
            add_field(
                fields,
                f"📝 {name} – projektfrissítés",
                new.get("summary") or "A projekt leírása megváltozott."
            )


def build_changes(old, new):
    fields = []
    new_news = []
    old_news_ids = {
        item.get("id")
        for item in old.get("news", [])
        if item.get("id")
    }

    # Új hírek
    for article in new.get("news", []):
        article_id = article.get("id")

        if article_id and article_id not in old_news_ids:
            new_news.append(article)

    for article in new_news[:5]:
        add_field(
            fields,
            "📰 ÚJ HÍR: " + article.get("title", "Névtelen hír"),
            f"**Kategória:** {article.get('category', '—')}\n"
            f"**Dátum:** {article.get('date', '—')}\n\n"
            f"{article.get('dek', '')}\n\n"
            f"[Teljes cikk](https://portwatch-vi.xyz/news/{article.get('id')}.html)"
        )

    # EXE állapotváltozás
    old_exe = old.get("exe", {})
    new_exe = new.get("exe", {})

    for key in ("status", "expected", "releasedAt", "by"):
        before = old_exe.get(key)
        after = new_exe.get(key)

        if before != after:
            add_field(
                fields,
                "💿 EXE – " + key,
                f"Régi: **{clean(before)}**\n"
                f"Új: **{clean(after)}**"
            )

    # Projektváltozások
    compare_projects(
        project_snapshot(old),
        project_snapshot(new),
        fields
    )

    # Ranglista és összesített adatok
    old_history = history_snapshot(old)
    new_history = history_snapshot(new)

    labels = {
        "leader": "🏆 Első helyezett",
        "leaderId": "👤 Vezető projekt azonosítója",
        "top3": "🥇 Top 3 átlaga",
        "furthest": "🚀 Legmagasabb elért szakasz",
        "tracked": "📦 Követett projektek száma"
    }

    for key, label in labels.items():
        before = old_history.get(key)
        after = new_history.get(key)

        if before != after and (before is not None or after is not None):
            add_field(
                fields,
                label,
                f"Régi: **{clean(before)}**\n"
                f"Új: **{clean(after)}**"
            )

    return fields, new_news


def send_discord(fields, updated, first_run=False):
    if first_run:
        title = "🟢 PortWatch VI – figyelő elindult"
        description = (
            "Sikeresen csatlakoztam a PortWatch VI adatforrásához. "
            "Mostantól figyelem a változásokat."
        )
        color = 3066993

    else:
        title = "🔔 PortWatch VI – változás történt!"
        description = (
            f"Új adatfrissítés érkezett.\n"
            f"**Adatok frissítése:** {updated or '—'}"
        )
        color = 15105570

    embed = {
        "title": title,
        "description": description,
        "url": "https://portwatch-vi.xyz/",
        "color": color,
        "fields": fields[:MAX_FIELDS],
        "footer": {
            "text": "PortWatch VI Monitor • Automatikus figyelés"
        }
    }

    payload = {
        "username": "PortWatch VI Monitor",
        "embeds": [embed]
    }

    request = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        if response.status not in (200, 204):
            raise RuntimeError(
                f"Discord hiba: HTTP {response.status}"
            )


def main():
    print("PortWatch VI adatok letöltése...")

    current = fetch_data()
    previous = load_state()

    updated = current.get("updated")

    if previous is None:
        print("Első futtatás: alapállapot mentése.")
        send_discord([], updated, first_run=True)
        save_state(current)
        print("Kész! A figyelő elindult.")
        return

    fields, new_news = build_changes(previous, current)

    if fields:
        print(f"Változások száma: {len(fields)}")
        send_discord(fields, updated)
        print("Discord értesítés elküldve.")
    else:
        print("Nem történt észlelhető változás.")

    save_state(current)
    print("Állapot mentve.")


if __name__ == "__main__":
    main()
