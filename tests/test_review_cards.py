from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills"))
from portfolio import reviews


class ReviewCardsTests(unittest.TestCase):
    def test_adopts_card_updates_transcript_and_preserves_local_work(self):
        with tempfile.TemporaryDirectory() as folder:
            tasks = Path(folder)
            group = tasks / "navbar-APP-1"
            group.mkdir()
            url = "https://forgejo.example/pr/1#issuecomment-12"
            path = group / "existing.md"
            content = f"---\nstatus: open\n---\n# Проверить\n[Ревью]({url})\n\n## Logs\n\n- Создано\n"
            path.write_text(content)
            cards = {path: content}
            root = dict(id=12, html_url=url, path="A.swift", position=5, user={"login": "reviewer"},
                        created_at="2026-01-01", body="Вопрос")
            reviews.sync_card(tasks, "APP-1", 1, [root], cards, True)
            path.write_text(path.read_text().replace("## Logs", "Мой черновик\n\n## Logs"))
            reply = dict(root, id=13, body="Ответ", html_url=url.replace("12", "13"))
            root["resolver"] = {"login": "author"}
            reviews.sync_card(tasks, "APP-1", 1, [root, reply], cards, False)
            result = path.read_text()
            self.assertIn("Мой черновик", result)
            self.assertIn("· закрыт", result)
            self.assertIn("status: done\nresolution: Тред 12 закрыт в Forgejo", result)
            self.assertIn("> Ответ", result)
            self.assertEqual(result.count("## Обсуждение"), 1)
            reviews.sync_card(tasks, "APP-1", 1, [root, reply], cards, True)
            self.assertEqual(path.read_text(), result)
            path.write_text(result.replace("status: done", "status: in-progress\nnext: user: проверить\nworker: agent-1"))
            reviews.sync_card(tasks, "APP-1", 1, [root, reply], cards, False)
            self.assertEqual(path.read_text(), result)
            self.assertEqual(list(group.iterdir()), [path])

    def test_deleted_branch_keeps_pr_in_metadata(self):
        pr = dict(number=8, merged=True, head={"ref": "refs/pull/8/head"}, title="APP-1: Fix",
                  state="closed", html_url="https://forgejo.example/pr/8", base={"ref": "main"})
        issue = {"key": "APP-1"}
        with patch.object(reviews, "pages", return_value=[pr]):
            reviews.sync_issue(issue, Path("."), {})
        self.assertEqual(issue["prs"][0]["state"], "merged")
