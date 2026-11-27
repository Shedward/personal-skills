import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills"))
from todo.live_board import Handler, LiveBoard


class LiveBoardTest(unittest.TestCase):
    def test_jira_header_opens_only_a_known_ticket_from_the_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "portfolio.json"
            issue = {"key": "APP-2", "title": "Экран", "status": "Open", "url": "https://jira.example/browse/APP-2"}
            pr_url = "https://forgejo.example/org/repo/pulls/7"
            issue["prs"] = [{"number": 7, "label": "PR #7", "url": pr_url}]
            snapshot.write_text(json.dumps({"portfolio": {"key": "PLAN-1", "title": "Портфель", "status": "Open"},
                                            "issues": [issue]}))
            board = LiveBoard(root, snapshot)
            page = board.page()
            self.assertEqual(page.count('class="jira-link"'), 1)
            self.assertIn('href="https://jira.example/browse/APP-2"', page)
            self.assertIn('data-view="issue-APP-2"', page)
            self.assertIn('data-pr-key="APP-2"', page)
            self.assertIn('data-pr-key="APP-2"', board.detail("issue-APP-2"))
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                server.board = board
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                origin = f"http://127.0.0.1:{server.server_port}"

                def click(key, source, route="/open-jira"):
                    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    try:
                        connection.request("POST", route + "?key=" + key, headers={"Origin": source})
                        return connection.getresponse().status
                    finally:
                        connection.close()

                try:
                    with patch("todo.live_board.webbrowser.open_new_tab", return_value=True) as browser:
                        self.assertEqual(click("APP-2", origin), 204)
                        self.assertEqual(click("APP-2", "https://other.example"), 403)
                        self.assertEqual(click("APP-3", origin), 404)
                        browser.assert_called_once_with(issue["url"])
                        browser.reset_mock()
                        self.assertEqual(click("APP-2&url=" + pr_url, origin, "/open-pr"), 204)
                        self.assertEqual(click("APP-2&url=https://other.example", origin, "/open-pr"), 404)
                        browser.assert_called_once_with(pr_url)
                finally:
                    server.shutdown()
                    thread.join()

    def test_archived_group_keeps_card_details_and_frontmatter_out_of_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            group = root / "Done" / "feature-MOB-1"
            group.mkdir(parents=True)
            (group / "item.md").write_text("---\nstatus: done\nresolution: итог --- принят\n---\n# Задача\nОписание")
            board = LiveBoard(root, group="Done/feature-MOB-1")
            self.assertIn('data-view="view-item"', board.page())
            detail = board.detail("view-item")
            self.assertIn("Описание", detail)
            self.assertNotIn("принят", detail)

    def test_portfolio_reads_markdown_instead_of_cached_cards_and_loads_detail_on_demand(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            groups = [root / k for k in ("MOB-1", "MOB-2")]
            for g in groups:
                g.mkdir()
            card = groups[0] / "item.md"
            card.write_text("---\nstatus: open\n---\n# Проверка\nПервое описание")
            snapshot = root / "p.json"
            records = [{"key": key, "title": key, "status": "Open", "description": "Текст из Jira",
                        "cards": [{"id": "old-cache"}]} for key in ("RDS-1", "MOB-1", "MOB-2")]
            snapshot.write_text(json.dumps({"portfolio": records[0], "issues": records[1:]}))
            board = LiveBoard(root, snapshot)
            page = board.page()
            self.assertNotIn("Первое описание", page)
            self.assertNotIn("Текст из Jira", page)
            self.assertNotIn("old-cache", page)
            self.assertIn("Текст из Jira", board.detail("issue-MOB-1"))
            group = LiveBoard(root, group=groups[0].name)
            self.assertNotIn("Первое описание", group.page())
            card.write_text("---\nstatus: open\n---\n# Проверка\nНовое описание")
            self.assertIn("Новое описание", group.detail("view-item"))
            card.rename(groups[1] / card.name)
            group.page()
            self.assertIsNone(group.detail("view-item"))
            board.page()
            self.assertIn("Новое описание", board.detail("view-item"))
            backlog = LiveBoard(root)
            self.assertIn("MOB-2", backlog.page())
            self.assertIsNone(backlog.detail("view-item"))
