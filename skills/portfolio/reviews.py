"""Импорт построчных обсуждений Forgejo в карточки todo."""

from collections import defaultdict
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlencode


def pages(endpoint, **params):
    page = 1
    while True:
        query = urlencode(dict(params, page=page, limit=50))
        result = subprocess.run(["tea", "api", endpoint + "?" + query], check=True,
                                capture_output=True, text=True, timeout=25)
        items = json.loads(result.stdout)
        if not isinstance(items, list):
            raise ValueError("Forgejo вернул неожиданный формат списка")
        if not items:
            return
        yield from items
        if endpoint.endswith("/comments") or len(items) < 50:
            return
        page += 1


def pull_threads(endpoint):
    for review in pages(endpoint + "/reviews"):
        if not review.get("comments_count"):
            continue
        groups = defaultdict(list)
        for comment in pages(f"{endpoint}/reviews/{review['id']}/comments"):
            groups[comment["path"], comment["position"]].append(comment)
        for comments in groups.values():
            yield sorted(comments, key=lambda item: item["id"])


def sync_issue(issue, tasks, cards):
    key = issue["key"]
    pulls = pages("repos/{owner}/{repo}/pulls", head=key, state="all")
    metadata = []
    for pr in pulls:
        number = int(pr["number"])
        ref = pr["head"]["ref"]
        if ref != key and not (ref == f"refs/pull/{number}/head" and
                              re.match(re.escape(key) + r"(?![\w-])", pr["title"])):
            continue
        state = "merged" if pr.get("merged") else pr["state"]
        metadata.append({"number": number, "url": pr["html_url"], "state": state,
                         "label": f"PR #{number} · {state} → {pr['base']['ref']}"})
        linked = any(pr["html_url"] + "#issuecomment-" in body for body in cards.values())
        if state == "open" or linked:
            for thread in pull_threads(f"repos/{{owner}}/{{repo}}/pulls/{number}"):
                sync_card(tasks, key, number, thread, cards, state == "open")
    issue["prs"] = metadata


def sync_card(tasks, key, number, comments, cards, create):
    root = comments[0]
    url = root["html_url"]
    marker = f"<!-- forgejo-thread {url} -->"
    end = "<!-- /forgejo-thread -->"
    matches = [p for p, content in cards.items() if marker in content]
    if not matches:
        matches = [p for p, content in cards.items() if f"]({url})" in content and
                   "<!-- forgejo-thread " not in content]
    if len(matches) > 1:
        raise ValueError(f"Несколько карточек ссылаются на {url}")
    resolved = bool(root.get("resolver"))
    if matches:
        path = matches[0]
        original = path.read_text()
    else:
        if not create or resolved:
            return
        groups = [p for p in tasks.iterdir() if p.is_dir() and (p.name == key or p.name.endswith("-" + key))]
        if len(groups) > 1:
            raise ValueError(f"Несколько групп для {key}")
        group = groups[0] if groups else tasks / key
        group.mkdir(exist_ok=True)
        day = date.today().isoformat()
        path = group / f"{day}-pr-{number}-thread-{root['id']}.md"
        header = re.search(r"(?m)^#{1,6} +(.+)$", root["body"])
        title = header[1] if header else next((s.strip() for s in root["body"].splitlines() if s.strip()), "Обсудить замечание")
        original = (f"---\ntype: check\nstatus: open\n---\n\n# {title[:140]}\nТикет: {key}\n\n"
                    f"## Logs\n\n- {day}: Заведено из ревью PR #{number}.\n")
    if not path.resolve().is_relative_to(tasks.resolve()):
        raise ValueError(f"Карточка вне папки задач: {path}")
    lines = [marker, "## Обсуждение в Forgejo", "",
             f"[PR #{number}, тред {root['id']}]({url}) · {'закрыт' if resolved else 'открыт'}",
             f"Файл: `{root['path']}`, строка {root['position']}."]
    hunk = (root.get("diff_hunk") or "").splitlines()
    if hunk:
        lines.extend(["", "```diff", *hunk[-8:], "```"])
    for comment in comments:
        author = comment["user"]["login"]
        lines.extend(["", f"[{author} · {comment['created_at']}]({comment['html_url']})", ""])
        lines.extend("> " + line for line in comment["body"].splitlines())
    block = "\n".join([*lines, end])
    if marker in original:
        start = original.index(marker)
        finish = original.index("\n" + end, start) + len(end) + 1
        updated = original[:start] + block + original[finish:]
    else:
        before, logs, after = original.partition("\n## Logs")
        updated = before.rstrip() + "\n\n" + block + "\n" + logs + after
    if resolved:
        header, delimiter, body = updated.partition("\n---\n")
        active = re.search(r"""(?m)^status:[ \t]*["']?(?:open|in-progress)["']?[ \t]*$""", header)
        if delimiter and active:
            resolution = f"Тред {root['id']} закрыт в Forgejo (PR #{number})."
            header = re.sub(r"(?m)^(?:worker|next|resolution):[^\n]*\n?", "", header)
            header = re.sub(r"(?m)^status:.*$", f"status: done\nresolution: {resolution}", header)
            updated = header.rstrip("\n") + delimiter + body
    if updated == original:
        return
    if matches:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp.write(updated)
        try:
            if path.read_text() != original:
                raise ValueError(f"Карточка изменилась во время импорта: {path}")
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    else:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(updated)
    cards[path] = updated
