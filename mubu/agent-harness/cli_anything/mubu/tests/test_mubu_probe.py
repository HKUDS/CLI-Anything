import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mubu_probe import (
    build_api_headers,
    build_create_child_request,
    build_create_doc_request,
    build_create_folder_request,
    build_delete_node_request,
    build_doc_bootstrap_request,
    derive_member_id,
    build_text_update_request,
    choose_current_daily_document,
    document_links,
    DocumentLookupError,
    DocumentNotFoundError,
    extract_doc_links,
    post_json,
    extract_plain_text,
    fetch_document_remote,
    folder_documents,
    latest_doc_member_context,
    list_document_nodes,
    load_latest_backups,
    looks_like_daily_title,
    main,
    node_path_to_api_path,
    normalize_document_meta_record,
    normalize_folder_record,
    normalize_user_record,
    parent_context_for_path,
    parse_client_sync_line,
    perform_create_document,
    perform_create_folder,
    perform_doc_bootstrap,
    resolve_document_reference,
    resolve_doc_ref_or_passthrough,
    search_documents,
    show_document_by_reference,
)


class ExtractPlainTextTests(unittest.TestCase):
    def test_extract_plain_text_handles_html_and_segment_lists(self):
        self.assertEqual(extract_plain_text("<span>简历做一下</span>"), "简历做一下")
        self.assertEqual(
            extract_plain_text(
                [
                    {"type": 1, "text": "简历"},
                    {"type": 1, "text": "更新"},
                ]
            ),
            "简历更新",
        )


class BackupLoadingTests(unittest.TestCase):
    def test_load_latest_backups_picks_newest_file_per_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            doc_dir = root / "docA"
            doc_dir.mkdir()

            older = doc_dir / "2026-03-01 10'00.json"
            newer = doc_dir / "2026-03-01 11'00.json"
            older.write_text(json.dumps({"nodes": [{"text": "<span>旧</span>", "children": []}]}))
            newer.write_text(json.dumps({"nodes": [{"text": "<span>新</span>", "children": []}]}))

            older.touch()
            newer.touch()

            docs = load_latest_backups(root)
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0]["doc_id"], "docA")
            self.assertTrue(docs[0]["backup_file"].endswith("11'00.json"))
            self.assertEqual(docs[0]["title"], "新")


class SearchTests(unittest.TestCase):
    def test_search_documents_finds_text_and_note(self):
        docs = [
            {
                "doc_id": "docA",
                "backup_file": "/tmp/docA.json",
                "title": "项目计划",
                "data": {
                    "nodes": [
                        {
                            "id": "n1",
                            "text": "<span>简历做一下更新</span>",
                            "note": "<span>今天处理</span>",
                            "children": [],
                        }
                    ]
                },
            }
        ]

        hits = search_documents(docs, "简历")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["doc_id"], "docA")
        self.assertEqual(hits[0]["node_id"], "n1")
        self.assertEqual(hits[0]["text"], "简历做一下更新")


class ClientSyncParsingTests(unittest.TestCase):
    def test_parse_client_sync_line_extracts_change_request(self):
        line = (
            '[2026-03-17T17:18:40.006] [INFO] clientSync - Info:  Net request 45715 '
            '{"pathname":"/v3/api/colla/events","data":{"memberId":"7992964417993318",'
            '"type":"CHANGE","version":209,"documentId":"doc-demo-01","events":[{"name":"create"}]},'
            '"method":"POST"}'
        )

        parsed = parse_client_sync_line(line)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["timestamp"], "2026-03-17T17:18:40.006")
        self.assertEqual(parsed["kind"], "change_request")
        self.assertEqual(parsed["document_id"], "doc-demo-01")
        self.assertEqual(parsed["event_type"], "CHANGE")
        self.assertEqual(parsed["version"], 209)


class FolderNormalizationTests(unittest.TestCase):
    def test_normalize_folder_record_extracts_parent_children_and_timestamps(self):
        raw = {
            "id": "folder-root-01",
            "|o": "Workspace",
            "|h": "0",
            "|p": '[{"id":"doc-link-001","type":"doc"},{"id":"folder-daily-01","type":"folder"}]',
            "|d": 1753841934779,
            "|n": 1773313495971,
            "|t": 1773313495971,
            "|v": 1773313495971,
            "_rev": "2792-d896b5c6a897c7c7b5e61487029f29ad",
        }

        normalized = normalize_folder_record(raw)
        self.assertEqual(normalized["folder_id"], "folder-root-01")
        self.assertEqual(normalized["name"], "Workspace")
        self.assertEqual(normalized["parent_id"], "0")
        self.assertEqual(normalized["created_at"], 1753841934779)
        self.assertEqual(normalized["updated_at"], 1773313495971)
        self.assertEqual(normalized["children"][0]["id"], "doc-link-001")
        self.assertEqual(normalized["children"][1]["type"], "folder")


class DocumentMetaNormalizationTests(unittest.TestCase):
    def test_normalize_document_meta_record_extracts_folder_title_and_times(self):
        raw = {
            "id": "1kapleatfQ0",
            "|h": "folder-daily-01",
            "|n": "11.24",
            "|e": 1763865805160,
            "|z": 1764003928841,
            "|B": 1764003934105,
            "|m": 1764003934105,
            "|j": 48,
            "|d": "NewSyncApp",
            "_rev": "915-ca5340b309a22ea63f8990f806765fbc",
        }

        normalized = normalize_document_meta_record(raw)
        self.assertEqual(normalized["doc_id"], "1kapleatfQ0")
        self.assertEqual(normalized["folder_id"], "folder-daily-01")
        self.assertEqual(normalized["title"], "11.24")
        self.assertEqual(normalized["created_at"], 1763865805160)
        self.assertEqual(normalized["updated_at"], 1764003934105)
        self.assertEqual(normalized["word_count"], 48)
        self.assertEqual(normalized["source"], "NewSyncApp")


class LinkExtractionTests(unittest.TestCase):
    def test_extract_doc_links_finds_mubu_doc_mentions(self):
        markup = (
            '<span>参考</span>'
            '<a class="mention mm-iconfont" href="https://mubu.com/docdoc-link-001" '
            'data-token="doc-link-001">DDL表(To Do List)</a>'
        )

        links = extract_doc_links(markup)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["target_doc_id"], "doc-link-001")
        self.assertEqual(links[0]["label"], "DDL表(To Do List)")


class PathResolutionTests(unittest.TestCase):
    def setUp(self):
        self.folders = [
            {"folder_id": "rootA", "name": "Workspace", "parent_id": "0"},
            {"folder_id": "dailyA", "name": "Daily tasks", "parent_id": "rootA"},
            {"folder_id": "rootB", "name": "Archive", "parent_id": "0"},
            {"folder_id": "dailyB", "name": "Daily tasks", "parent_id": "rootB"},
        ]
        self.document_metas = [
            {"doc_id": "docA", "folder_id": "dailyA", "title": "26.03.16", "updated_at": 20},
            {"doc_id": "docA2", "folder_id": "dailyA", "title": "26.03.16", "updated_at": 25},
            {"doc_id": "docB", "folder_id": "dailyA", "title": "26.3.15", "updated_at": 10},
            {"doc_id": "docC", "folder_id": "dailyB", "title": "26.03.16", "updated_at": 30},
        ]
        self.backups = [
            {
                "doc_id": "docA2",
                "title": "today root",
                "backup_file": "/tmp/docA2.json",
                "modified_at": 123.0,
                "data": {"viewType": "OUTLINE", "nodes": [{"id": "n1", "text": "<span>today</span>", "children": []}]},
            }
        ]

    def test_folder_documents_supports_full_folder_path(self):
        docs, folder, ambiguous = folder_documents(self.document_metas, self.folders, "Workspace/Daily tasks")
        self.assertEqual(ambiguous, [])
        self.assertEqual(folder["folder_id"], "dailyA")
        self.assertEqual([doc["doc_id"] for doc in docs], ["docA2", "docB"])
        self.assertEqual(docs[0]["doc_path"], "Workspace/Daily tasks/26.03.16")

    def test_folder_documents_detects_ambiguous_folder_name(self):
        docs, folder, ambiguous = folder_documents(self.document_metas, self.folders, "Daily tasks")
        self.assertEqual(docs, [])
        self.assertIsNone(folder)
        self.assertEqual(len(ambiguous), 2)

    def test_resolve_document_reference_supports_full_doc_path(self):
        doc, ambiguous = resolve_document_reference(self.document_metas, self.folders, "Workspace/Daily tasks/26.03.16")
        self.assertEqual(ambiguous, [])
        self.assertEqual(doc["doc_id"], "docA2")
        self.assertEqual(doc["doc_path"], "Workspace/Daily tasks/26.03.16")

    def test_resolve_document_reference_detects_ambiguous_title(self):
        doc, ambiguous = resolve_document_reference(self.document_metas, self.folders, "26.03.16")
        self.assertIsNone(doc)
        self.assertEqual(len(ambiguous), 2)
        self.assertEqual({item["doc_id"] for item in ambiguous}, {"docA2", "docC"})

    def test_resolve_document_reference_collapses_same_path_duplicates_for_title(self):
        folders = [
            {"folder_id": "rootA", "name": "Workspace", "parent_id": "0"},
            {"folder_id": "dailyA", "name": "Daily tasks", "parent_id": "rootA"},
        ]
        metas = [
            {"doc_id": "old", "folder_id": "dailyA", "title": "26.03.18", "updated_at": 10},
            {"doc_id": "new", "folder_id": "dailyA", "title": "26.03.18", "updated_at": 20},
        ]

        doc, ambiguous = resolve_document_reference(metas, folders, "26.03.18")

        self.assertEqual(ambiguous, [])
        self.assertEqual(doc["doc_id"], "new")

    def test_resolve_document_reference_prefers_newer_timestamp_over_higher_revision_across_doc_ids(self):
        folders = [
            {"folder_id": "rootA", "name": "Workspace", "parent_id": "0"},
            {"folder_id": "dailyA", "name": "Daily tasks", "parent_id": "rootA"},
        ]
        metas = [
            {
                "doc_id": "old-high-rev",
                "folder_id": "dailyA",
                "title": "26.03.19",
                "updated_at": 10,
                "_rev": "999-older",
            },
            {
                "doc_id": "new-low-rev",
                "folder_id": "dailyA",
                "title": "26.03.19",
                "updated_at": 20,
                "_rev": "1-newer",
            },
        ]

        doc, ambiguous = resolve_document_reference(metas, folders, "Workspace/Daily tasks/26.03.19")

        self.assertEqual(ambiguous, [])
        self.assertEqual(doc["doc_id"], "new-low-rev")

    def test_show_document_by_reference_uses_resolved_path(self):
        payload, ambiguous = show_document_by_reference(
            self.backups,
            self.document_metas,
            self.folders,
            "Workspace/Daily tasks/26.03.16",
        )
        self.assertEqual(ambiguous, [])
        self.assertEqual(payload["doc_id"], "docA2")
        self.assertEqual(payload["title"], "26.03.16")
        self.assertEqual(payload["folder_path"], "Workspace/Daily tasks")
        self.assertEqual(payload["doc_path"], "Workspace/Daily tasks/26.03.16")
        self.assertEqual(payload["nodes"][0]["text"], "today")


class DocumentMetadataOverlayTests(unittest.TestCase):
    def test_document_links_prefers_metadata_title_for_source_document(self):
        links = document_links(
            [
                {
                    "doc_id": "docA",
                    "title": "root node title",
                    "data": {
                        "nodes": [
                            {
                                "id": "n1",
                                "text": (
                                    '<a class="mention mm-iconfont" '
                                    'href="https://mubu.com/docdoc-target-1" '
                                    'data-token="doc-target-1">Target Doc</a>'
                                ),
                                "children": [],
                            }
                        ]
                    },
                }
            ],
            "docA",
            title_lookup={"docA": "26.03.18", "doc-target-1": "Target Doc"},
        )

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["source_doc_title"], "26.03.18")

    def test_show_command_prefers_metadata_title_and_path_when_available(self):
        backups = [
            {
                "doc_id": "docA",
                "title": "root node title",
                "backup_file": "/tmp/docA.json",
                "modified_at": 123.0,
                "data": {
                    "viewType": "OUTLINE",
                    "nodes": [{"id": "n1", "text": "<span>today</span>", "children": []}],
                },
            }
        ]
        metas = [{"doc_id": "docA", "folder_id": "dailyA", "title": "26.03.18", "updated_at": 20}]
        folders = [
            {"folder_id": "rootA", "name": "Workspace", "parent_id": "0"},
            {"folder_id": "dailyA", "name": "Daily tasks", "parent_id": "rootA"},
        ]

        stdout = io.StringIO()
        with (
            mock.patch("mubu_probe.load_latest_backups", return_value=backups),
            mock.patch("mubu_probe.load_document_metas", return_value=metas),
            mock.patch("mubu_probe.load_folders", return_value=folders),
            contextlib.redirect_stdout(stdout),
        ):
            result = main(["show", "docA", "--json"])

        self.assertEqual(result, 0)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["title"], "26.03.18")
        self.assertEqual(payload["folder_path"], "Workspace/Daily tasks")
        self.assertEqual(payload["doc_path"], "Workspace/Daily tasks/26.03.18")


class DocumentNodeListingTests(unittest.TestCase):
    def test_list_document_nodes_flattens_tree_for_agent_targeting(self):
        data = {
            "nodes": [
                {
                    "id": "root-1",
                    "text": "<span>日志流</span>",
                    "note": "<span>顶层</span>",
                    "modified": 10,
                    "children": [
                        {
                            "id": "child-1",
                            "text": "<span>简历做一下</span>",
                            "note": "",
                            "modified": 20,
                            "children": [],
                        }
                    ],
                }
            ]
        }

        nodes = list_document_nodes(data)
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["node_id"], "root-1")
        self.assertEqual(nodes[0]["path"], ["nodes", 0])
        self.assertEqual(nodes[0]["depth"], 0)
        self.assertEqual(nodes[0]["text"], "日志流")
        self.assertEqual(nodes[1]["node_id"], "child-1")
        self.assertEqual(nodes[1]["path"], ["nodes", 0, 0])
        self.assertEqual(nodes[1]["depth"], 1)
        self.assertEqual(nodes[1]["text"], "简历做一下")

    def test_list_document_nodes_supports_query_and_max_depth(self):
        data = {
            "nodes": [
                {
                    "id": "root-1",
                    "text": "<span>日志流</span>",
                    "note": "",
                    "modified": 10,
                    "children": [
                        {
                            "id": "child-1",
                            "text": "<span>简历做一下</span>",
                            "note": "",
                            "modified": 20,
                            "children": [],
                        }
                    ],
                }
            ]
        }

        only_root = list_document_nodes(data, max_depth=0)
        self.assertEqual([item["node_id"] for item in only_root], ["root-1"])

        queried = list_document_nodes(data, query="简历")
        self.assertEqual([item["node_id"] for item in queried], ["child-1"])


class DailySelectionTests(unittest.TestCase):
    def test_looks_like_daily_title_accepts_date_titles_and_rejects_templates(self):
        self.assertTrue(looks_like_daily_title("26.03.16"))
        self.assertTrue(looks_like_daily_title("26.3.8-3.9"))
        self.assertTrue(looks_like_daily_title("2026-03-18"))
        self.assertTrue(looks_like_daily_title("2026年3月18日"))
        self.assertFalse(looks_like_daily_title("DDL表"))
        self.assertFalse(looks_like_daily_title("26.2.22模板更新"))

    def test_choose_current_daily_document_prefers_latest_date_titled_doc(self):
        docs = [
            {"doc_id": "template", "title": "26.2.22模板更新", "updated_at": 90},
            {"doc_id": "ddl", "title": "DDL表", "updated_at": 100},
            {"doc_id": "today", "title": "26.03.16", "updated_at": 120},
            {"doc_id": "yesterday", "title": "26.3.15", "updated_at": 110},
        ]

        selected, candidates = choose_current_daily_document(docs)
        self.assertEqual(selected["doc_id"], "today")
        self.assertEqual([item["doc_id"] for item in candidates], ["today", "yesterday"])

    def test_choose_current_daily_document_accepts_full_year_and_cn_date_titles(self):
        docs = [
            {"doc_id": "older", "title": "2026年3月17日", "updated_at": 90},
            {"doc_id": "latest", "title": "2026-03-18", "updated_at": 120},
            {"doc_id": "other", "title": "项目看板", "updated_at": 130},
        ]

        selected, candidates = choose_current_daily_document(docs)
        self.assertEqual(selected["doc_id"], "latest")
        self.assertEqual([item["doc_id"] for item in candidates], ["latest", "older"])

    def test_choose_current_daily_document_can_fallback_to_any_title(self):
        docs = [
            {"doc_id": "ddl", "title": "DDL表", "updated_at": 100},
            {"doc_id": "template", "title": "模板更新", "updated_at": 90},
        ]

        selected, candidates = choose_current_daily_document(docs, allow_non_daily_titles=True)
        self.assertEqual(selected["doc_id"], "ddl")
        self.assertEqual([item["doc_id"] for item in candidates], ["ddl", "template"])


class WritePathTests(unittest.TestCase):
    def test_node_path_to_api_path_expands_child_hops(self):
        self.assertEqual(node_path_to_api_path(("nodes", 3)), ["nodes", 3])
        self.assertEqual(
            node_path_to_api_path(("nodes", 3, 0, 2)),
            ["nodes", 3, "children", 0, "children", 2],
        )

    def test_normalize_user_record_extracts_auth_and_profile_fields(self):
        raw = {
            "id": 16166162,
            "|u": "jwt-token-value",
            "|i": "Example User",
            "|n": "15500000000",
            "|o": "https://document-image.mubu.com/photo/example.jpg",
            "|w": "20270221",
            "|h": 1773649029957,
            "_rev": "1-abc",
        }

        normalized = normalize_user_record(raw)
        self.assertEqual(normalized["user_id"], "16166162")
        self.assertEqual(normalized["token"], "jwt-token-value")
        self.assertEqual(normalized["display_name"], "Example User")
        self.assertEqual(normalized["phone"], "15500000000")
        self.assertEqual(normalized["updated_at"], 1773649029957)

    def test_latest_doc_member_context_picks_most_recent_member_id(self):
        events = [
            {"timestamp": "2026-03-17T17:18:40.006", "document_id": "doc-demo-01", "member_id": "old-member"},
            {"timestamp": "2026-03-17T18:32:48.609", "document_id": "other-doc", "member_id": "ignore-me"},
            {"timestamp": "2026-03-17T18:40:01.000", "document_id": "doc-demo-01", "member_id": "new-member"},
        ]

        context = latest_doc_member_context(events, "doc-demo-01")
        self.assertEqual(context["member_id"], "new-member")
        self.assertEqual(context["last_seen_at"], "2026-03-17T18:40:01.000")

    def test_build_api_headers_matches_desktop_shape(self):
        user = {"user_id": "16166162", "token": "jwt-token-value"}

        headers = build_api_headers(user, platform_version="10.0.26100")
        self.assertEqual(headers["mubu-desktop"], "true")
        self.assertEqual(headers["platform"], "windows")
        self.assertEqual(headers["platform-version"], "10.0.26100")
        self.assertEqual(headers["User-Agent"], "windows Mubu Electron")
        self.assertEqual(headers["userId"], "16166162")
        self.assertEqual(headers["token"], "jwt-token-value")
        self.assertEqual(headers["Content-Type"], "application/json;")

    def test_build_text_update_request_builds_server_side_change_payload(self):
        node = {
            "id": "node-1",
            "text": [{"type": 1, "text": "简历做一下"}],
            "modified": 1773739119771,
        }

        request = build_text_update_request(
            doc_id="doc-demo-01",
            member_id="7992964417993318",
            version=256,
            node=node,
            path=("nodes", 3, "children", 0),
            new_text="简历做一下更新",
            modified_ms=1773744000000,
        )

        self.assertEqual(request["pathname"], "/v3/api/colla/events")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["data"]["documentId"], "doc-demo-01")
        self.assertEqual(request["data"]["memberId"], "7992964417993318")
        self.assertEqual(request["data"]["version"], 256)
        event = request["data"]["events"][0]
        self.assertEqual(event["name"], "update")
        updated = event["updated"][0]
        self.assertEqual(updated["updated"]["id"], "node-1")
        self.assertEqual(updated["updated"]["text"], "<span>简历做一下更新</span>")
        self.assertEqual(updated["updated"]["modified"], 1773744000000)
        self.assertEqual(updated["original"]["text"], "<span>简历做一下</span>")
        self.assertEqual(updated["path"], ["nodes", 3, "children", 0])

    def test_build_create_child_request_builds_create_payload(self):
        parent_node = {
            "id": "node-demo1",
            "children": [
                {"id": "child-0"},
                {"id": "child-1"},
            ],
        }

        request = build_create_child_request(
            doc_id="doc-demo-01",
            member_id="7992964417993318",
            version=257,
            parent_node=parent_node,
            parent_path=("nodes", 3, 0),
            text="继续推进 create-child",
            note="先 dry-run",
            child_id="new-child-1",
            modified_ms=1773748000000,
        )

        self.assertEqual(request["pathname"], "/v3/api/colla/events")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["data"]["documentId"], "doc-demo-01")
        self.assertEqual(request["data"]["memberId"], "7992964417993318")
        self.assertEqual(request["data"]["version"], 257)
        event = request["data"]["events"][0]
        self.assertEqual(event["name"], "create")
        created = event["created"][0]
        self.assertEqual(created["index"], 2)
        self.assertEqual(created["parentId"], "node-demo1")
        self.assertEqual(
            created["path"],
            ["nodes", 3, "children", 0, "children", 2],
        )
        self.assertEqual(created["node"]["id"], "new-child-1")
        self.assertEqual(created["node"]["taskStatus"], 0)
        self.assertEqual(created["node"]["text"], "<span>继续推进 create-child</span>")
        self.assertEqual(created["node"]["note"], "<span>先 dry-run</span>")
        self.assertEqual(created["node"]["modified"], 1773748000000)
        self.assertEqual(created["node"]["children"], [])
        self.assertTrue(created["node"]["forceUpdate"])

    def test_parent_context_for_nested_node_path_returns_parent_and_index(self):
        data = {
            "nodes": [
                {
                    "id": "root-1",
                    "children": [
                        {
                            "id": "child-1",
                            "children": [
                                {
                                    "id": "leaf-1",
                                    "children": [],
                                }
                            ],
                        }
                    ],
                }
            ]
        }

        parent_node, parent_path, index = parent_context_for_path(data, ("nodes", 0, 0, 0))
        self.assertEqual(parent_node["id"], "child-1")
        self.assertEqual(parent_path, ("nodes", 0, 0))
        self.assertEqual(index, 0)

    def test_parent_context_for_root_node_path_returns_none_parent(self):
        data = {
            "nodes": [
                {
                    "id": "root-1",
                    "children": [],
                }
            ]
        }

        parent_node, parent_path, index = parent_context_for_path(data, ("nodes", 0))
        self.assertIsNone(parent_node)
        self.assertIsNone(parent_path)
        self.assertEqual(index, 0)

    def test_build_delete_node_request_builds_delete_payload(self):
        node = {
            "id": "child-2",
            "modified": 1773757000000,
            "text": "<span>临时删除节点</span>",
            "note": "<span>delete dry-run</span>",
            "children": [],
        }
        parent_node = {
            "id": "node-demo1",
        }

        request = build_delete_node_request(
            doc_id="doc-demo-01",
            member_id="7992964417993318",
            version=258,
            node=node,
            path=("nodes", 3, 0, 2),
            parent_node=parent_node,
        )

        self.assertEqual(request["pathname"], "/v3/api/colla/events")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["data"]["documentId"], "doc-demo-01")
        self.assertEqual(request["data"]["memberId"], "7992964417993318")
        self.assertEqual(request["data"]["version"], 258)
        event = request["data"]["events"][0]
        self.assertEqual(event["name"], "delete")
        deleted = event["deleted"][0]
        self.assertEqual(deleted["parentId"], "node-demo1")
        self.assertEqual(deleted["index"], 2)
        self.assertEqual(
            deleted["path"],
            ["nodes", 3, "children", 0, "children", 2],
        )
        self.assertEqual(deleted["node"]["id"], "child-2")
        self.assertEqual(deleted["node"]["text"], "<span>临时删除节点</span>")
        self.assertEqual(deleted["node"]["note"], "<span>delete dry-run</span>")


class CreateDocSupportTests(unittest.TestCase):
    def test_derive_member_id_is_stable_and_in_desktop_range(self):
        a = derive_member_id("31sC3BzMP80")
        b = derive_member_id("31sC3BzMP80")
        self.assertEqual(a, b)
        self.assertTrue(a.isdigit())
        self.assertGreaterEqual(int(a), 1001)
        self.assertLess(int(a), 2**53 - 1000)
        self.assertNotEqual(derive_member_id("2epeLqWGgU0"), a)

    def test_build_create_doc_request_matches_desktop_shape(self):
        request = build_create_doc_request("0")
        self.assertEqual(request["pathname"], "/v3/api/list/create_doc")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["data"], {"folderId": "0", "type": 0})

    def test_build_doc_bootstrap_request_bundles_name_changed_and_root_create(self):
        request = build_doc_bootstrap_request(
            doc_id="DqX8pQn2abc",
            member_id="1846917380859194",
            title="测试 标题 test",
        )
        self.assertEqual(request["pathname"], "/v3/api/colla/events")
        self.assertEqual(request["method"], "POST")
        data = request["data"]
        self.assertEqual(data["version"], 0)
        self.assertEqual(data["documentId"], "DqX8pQn2abc")
        self.assertEqual(data["memberId"], "1846917380859194")
        events = data["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual(
            events[0],
            {"name": "nameChanged", "title": "测试 标题 test", "original": ""},
        )
        created = events[1]["created"][0]
        self.assertIsNone(created["parentId"])
        self.assertEqual(created["path"], ["nodes", 0])
        self.assertEqual(created["index"], 0)
        self.assertEqual(created["node"]["text"], "")
        self.assertEqual(created["node"]["children"], [])
        self.assertEqual(len(created["node"]["id"]), 10)

    def test_build_doc_bootstrap_request_without_title_has_single_create(self):
        request = build_doc_bootstrap_request(doc_id="DqX8pQn2abc", member_id="1846917380859194")
        events = request["data"]["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["name"], "create")

    def test_build_doc_bootstrap_request_accepts_fixed_root_node_id(self):
        request = build_doc_bootstrap_request(
            doc_id="DqX8pQn2abc",
            member_id="1846917380859194",
            root_node_id="RootNode001",
        )
        created = request["data"]["events"][0]["created"][0]
        self.assertEqual(created["node"]["id"], "RootNode001")

    def test_perform_create_document_dry_run_does_not_post(self):
        with mock.patch("mubu_probe.post_json") as post:
            result = perform_create_document({}, execute=False)
        post.assert_not_called()
        self.assertFalse(result["execute"])
        self.assertEqual(result["request"]["pathname"], "/v3/api/list/create_doc")

    def test_perform_create_document_execute_returns_doc_id(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch(
            "mubu_probe.post_json",
            return_value={"code": 0, "data": {"id": "AbCdEfGh123"}},
        ) as post:
            result = perform_create_document(user, execute=True)
        self.assertEqual(result["doc_id"], "AbCdEfGh123")
        self.assertTrue(result["execute"])
        self.assertIn("/v3/api/list/create_doc", post.call_args[0][0])

    def test_perform_create_document_raises_on_bad_code(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.post_json", return_value={"code": 401}):
            with self.assertRaises(RuntimeError):
                perform_create_document(user, execute=True)

    def test_perform_doc_bootstrap_dry_run_does_not_post(self):
        with mock.patch("mubu_probe.post_json") as post:
            result = perform_doc_bootstrap({}, "DqX8pQn2abc", "123", title="T", execute=False)
        post.assert_not_called()
        self.assertFalse(result["execute"])

    def test_perform_doc_bootstrap_execute_posts_colla_events(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.post_json", return_value={"code": 0}) as post:
            result = perform_doc_bootstrap(user, "DqX8pQn2abc", "123", title="T", execute=True)
        self.assertEqual(result["response"], {"code": 0})
        self.assertTrue(result["execute"])
        self.assertIn("/v3/api/colla/events", post.call_args[0][0])

    def test_resolve_doc_ref_passthrough_synthesizes_meta_after_remote_fetch(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch(
            "mubu_probe.fetch_document_remote",
            return_value={"definition": "{}"},
        ) as fetch:
            meta, ambiguous, used = resolve_doc_ref_or_passthrough([], [], "31sC3BzMP80", user)
        self.assertTrue(used)
        self.assertIsNone(ambiguous)
        self.assertEqual(meta["doc_id"], "31sC3BzMP80")
        self.assertIsNone(meta["title"])
        self.assertIsNone(meta["doc_path"])
        fetch.assert_called_once()

    def test_resolve_doc_ref_passthrough_rejects_missing_doc(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch(
            "mubu_probe.fetch_document_remote",
            side_effect=DocumentNotFoundError("document not found for NoSuchDoc999"),
        ):
            meta, ambiguous, used = resolve_doc_ref_or_passthrough([], [], "NoSuchDoc999", user)
        self.assertIsNone(meta)
        self.assertIsNone(ambiguous)
        self.assertFalse(used)

    def test_resolve_doc_ref_passthrough_propagates_lookup_errors(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch(
            "mubu_probe.fetch_document_remote",
            side_effect=DocumentLookupError(
                "document get failed for NoSuchDoc999: request failed: ConnectionRefusedError"
            ),
        ):
            with self.assertRaises(DocumentLookupError):
                resolve_doc_ref_or_passthrough([], [], "NoSuchDoc999", user)

    def test_resolve_doc_ref_passthrough_skips_non_id_refs(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.fetch_document_remote") as fetch:
            meta, ambiguous, used = resolve_doc_ref_or_passthrough([], [], "我的 会议笔记", user)
        fetch.assert_not_called()
        self.assertIsNone(meta)
        self.assertFalse(used)

    def test_resolve_doc_ref_passthrough_not_used_when_local_resolution_hits(self):
        metas = [{"doc_id": "31sC3BzMP80", "doc_path": "f/d", "folder_path": "f", "title": "t"}]
        with mock.patch("mubu_probe.fetch_document_remote") as fetch:
            meta, ambiguous, used = resolve_doc_ref_or_passthrough(metas, [], "31sC3BzMP80", {})
        fetch.assert_not_called()
        self.assertFalse(used)
        self.assertEqual(meta["doc_id"], "31sC3BzMP80")

    def test_update_text_handler_derives_member_id_when_no_sync_log(self):
        user = {"token": "t", "user_id": "u1"}
        definition = json.dumps({"nodes": [{"id": "n1", "text": "<span>old</span>", "children": []}]})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("mubu_probe.get_active_user", return_value=user), \
                    mock.patch("mubu_probe.load_document_metas", return_value=[]), \
                    mock.patch("mubu_probe.load_folders", return_value=[]), \
                    mock.patch("mubu_probe.load_change_events", return_value=[]), \
                    mock.patch("mubu_probe.fetch_document_remote", return_value={"definition": definition, "baseVersion": 3}), \
                    mock.patch("mubu_probe.post_json", return_value={"code": 0}) as post:
                rc = main([
                    "update-text", "DocIdPass001", "--node-id", "n1", "--text", "新文本",
                    "--execute", "--storage-root", tmp, "--log-root", tmp,
                ])
        self.assertEqual(rc, 0)
        payload = post.call_args[0][1]
        self.assertEqual(payload["memberId"], derive_member_id("DocIdPass001"))

    def test_perform_doc_bootstrap_raises_on_bad_code(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.post_json", return_value={"code": 401, "message": "unauthorized"}):
            with self.assertRaises(RuntimeError):
                perform_doc_bootstrap(user, "DqX8pQn2abc", "123", title="T", execute=True)

    def test_create_doc_handler_reports_bootstrap_api_failure(self):
        user = {"token": "t", "user_id": "u1"}
        err = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch(
                    "mubu_probe.perform_create_document",
                    return_value={"execute": True, "request": {}, "response": {"code": 0}, "doc_id": "NewDocId001"},
                ), \
                mock.patch("mubu_probe.post_json", return_value={"code": 401, "message": "unauthorized"}), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as exit_ctx:
                main(["create-doc", "--title", "T", "--execute", "--json"])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("doc_id=NewDocId001", err.getvalue())

    def test_resolve_doc_ref_passthrough_preserves_local_ambiguity(self):
        folders = [
            {"folder_id": "rootA", "name": "Workspace", "parent_id": "0"},
            {"folder_id": "rootB", "name": "Archive", "parent_id": "0"},
            {"folder_id": "dailyA", "name": "Daily", "parent_id": "rootA"},
            {"folder_id": "dailyB", "name": "Daily", "parent_id": "rootB"},
        ]
        metas = [
            {"doc_id": "DocId000001", "folder_id": "dailyA", "title": "同名", "updated_at": 20},
            {"doc_id": "DocId000002", "folder_id": "dailyB", "title": "同名", "updated_at": 30},
        ]
        with mock.patch("mubu_probe.fetch_document_remote") as fetch:
            meta, ambiguous, used = resolve_doc_ref_or_passthrough(metas, folders, "同名", {})
        fetch.assert_not_called()
        self.assertIsNone(meta)
        self.assertEqual(len(ambiguous), 2)
        self.assertFalse(used)

    def test_create_doc_handler_reports_api_failure(self):
        user = {"token": "t", "user_id": "u1"}
        err = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch(
                    "mubu_probe.perform_create_document",
                    side_effect=RuntimeError("create_doc failed: {'code': 401, 'message': 'unauthorized'}"),
                ), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as exit_ctx:
                main(["create-doc", "--title", "T", "--execute", "--json"])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("create doc failed", err.getvalue())


class CreateFolderSupportTests(unittest.TestCase):
    def test_build_create_folder_request_matches_desktop_shape(self):
        request = build_create_folder_request("0", "测试目录")
        self.assertEqual(request["pathname"], "/v3/api/list/create_folder")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["data"], {"folderId": "0", "name": "测试目录"})

    def test_perform_create_folder_dry_run_does_not_post(self):
        with mock.patch("mubu_probe.post_json") as post:
            result = perform_create_folder({}, name="X", execute=False)
        post.assert_not_called()
        self.assertFalse(result["execute"])
        self.assertEqual(result["request"]["pathname"], "/v3/api/list/create_folder")

    def test_perform_create_folder_trims_and_rejects_blank_name(self):
        with mock.patch("mubu_probe.post_json") as post:
            result = perform_create_folder({}, name="  目录  ", execute=False)
        self.assertEqual(result["request"]["data"]["name"], "目录")
        with self.assertRaises(ValueError):
            perform_create_folder({}, name="   ", execute=False)

    def test_perform_create_folder_execute_returns_folder_id(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch(
            "mubu_probe.post_json",
            return_value={"code": 0, "data": {"folder": {"id": "Fld123abc"}}},
        ) as post:
            result = perform_create_folder(user, name="X", execute=True)
        self.assertEqual(result["folder_id"], "Fld123abc")
        self.assertTrue(result["execute"])
        self.assertIn("/v3/api/list/create_folder", post.call_args[0][0])

    def test_perform_create_folder_raises_on_bad_code(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.post_json", return_value={"code": 401}):
            with self.assertRaises(RuntimeError):
                perform_create_folder(user, name="X", execute=True)

    def test_perform_create_folder_raises_on_missing_folder_in_response(self):
        user = {"token": "t", "user_id": "u1"}
        with mock.patch("mubu_probe.post_json", return_value={"code": 0, "data": {}}):
            with self.assertRaises(RuntimeError):
                perform_create_folder(user, name="X", execute=True)

    def test_create_folder_handler_creates_in_root(self):
        user = {"token": "t", "user_id": "u1"}
        err = io.StringIO()
        out = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch("mubu_probe.post_json", return_value={"code": 0, "data": {"folder": {"id": "FldRoot001"}}}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = main(["create-folder", "--name", "验证目录", "--execute", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["execute"])
        self.assertEqual(payload["folder"]["folder_id"], "FldRoot001")
        self.assertEqual(payload["folder"]["parent_id"], "0")

    def test_create_folder_handler_dry_run_matches_live_payload(self):
        user = {"token": "t", "user_id": "u1"}
        out = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch("mubu_probe.post_json", return_value={"code": 0, "data": {"folder": {"id": "Fld0000001"}}}), \
                contextlib.redirect_stdout(out):
            rc = main(["create-folder", "--name", "X", "--json"])
        self.assertEqual(rc, 0)
        dry_request = json.loads(out.getvalue())["request"]
        out = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch(
                    "mubu_probe.post_json",
                    return_value={"code": 0, "data": {"folder": {"id": "Fld0000001"}}},
                ) as post, \
                contextlib.redirect_stdout(out):
            rc = main(["create-folder", "--name", "X", "--execute", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(dry_request["data"], post.call_args[0][1])

    def test_create_folder_handler_reports_api_failure(self):
        user = {"token": "t", "user_id": "u1"}
        err = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch("mubu_probe.post_json", return_value={"code": 401, "message": "unauthorized"}), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as exit_ctx:
                main(["create-folder", "--name", "X", "--execute", "--json"])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("create folder failed", err.getvalue())

    def test_create_folder_handler_rejects_ambiguous_parent(self):
        user = {"token": "t", "user_id": "u1"}
        folders = [
            {"folder_id": "fA", "name": "同名", "parent_id": "0"},
            {"folder_id": "fB", "name": "同名", "parent_id": "0"},
        ]
        err = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch("mubu_probe.load_folders", return_value=folders), \
                mock.patch("mubu_probe.post_json") as post, \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as exit_ctx:
                main(["create-folder", "--name", "X", "--parent", "同名", "--execute", "--json"])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("ambiguous folder reference", err.getvalue())
        post.assert_not_called()

    def test_create_folder_handler_resolves_parent_by_id(self):
        user = {"token": "t", "user_id": "u1"}
        folders = [{"folder_id": "fTarget01", "name": "目标", "parent_id": "0"}]
        out = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch("mubu_probe.load_folders", return_value=folders), \
                mock.patch("mubu_probe.post_json", return_value={"code": 0, "data": {"folder": {"id": "FldNew0001"}}}) as post, \
                contextlib.redirect_stdout(out):
            rc = main(["create-folder", "--name", "子目录", "--parent", "fTarget01", "--execute", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(post.call_args[0][1]["folderId"], "fTarget01")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["folder"]["parent_id"], "fTarget01")


class PostJsonTransportTests(unittest.TestCase):
    """Transport/read failures must surface as RuntimeError, not raw tracebacks."""

    def _read_raises(self, exc):
        context = mock.MagicMock()
        context.__enter__.return_value.read.side_effect = exc
        context.__exit__.return_value = False
        return context

    def test_post_json_normalizes_read_timeout(self):
        with mock.patch("mubu_probe.urlopen", return_value=self._read_raises(TimeoutError("timed out"))):
            with self.assertRaises(RuntimeError) as ctx:
                post_json("https://api2.mubu.com/v3/api/x", {}, {})
        self.assertIn("request failed", str(ctx.exception))
        self.assertIn("TimeoutError", str(ctx.exception))

    def test_post_json_normalizes_connection_reset(self):
        with mock.patch("mubu_probe.urlopen", return_value=self._read_raises(ConnectionResetError("reset"))):
            with self.assertRaises(RuntimeError) as ctx:
                post_json("https://api2.mubu.com/v3/api/x", {}, {})
        self.assertIn("ConnectionResetError", str(ctx.exception))


class FetchDocumentRemoteErrorMappingTests(unittest.TestCase):
    def test_fetch_document_remote_maps_code_16_to_not_found(self):
        with mock.patch(
            "mubu_probe.post_json",
            return_value={"code": 16, "msg": "311530:NoSuchDoc999"},
        ):
            with self.assertRaises(DocumentNotFoundError):
                fetch_document_remote("NoSuchDoc999", {"token": "t", "user_id": "u1"})

    def test_fetch_document_remote_maps_other_codes_to_lookup_error(self):
        with mock.patch(
            "mubu_probe.post_json",
            return_value={"code": 401, "msg": "unauthorized"},
        ):
            with self.assertRaises(DocumentLookupError) as ctx:
                fetch_document_remote("NoSuchDoc999", {"token": "t", "user_id": "u1"})
        self.assertIs(type(ctx.exception), DocumentLookupError)


class CreateDocBootstrapTimeoutTests(unittest.TestCase):
    def test_create_doc_handler_reports_doc_id_when_bootstrap_times_out(self):
        user = {"token": "t", "user_id": "u1"}
        err = io.StringIO()
        with mock.patch("mubu_probe.get_active_user", return_value=user), \
                mock.patch(
                    "mubu_probe.perform_create_document",
                    return_value={"execute": True, "request": {}, "response": {"code": 0}, "doc_id": "NewDocId001"},
                ), \
                mock.patch("mubu_probe.post_json", side_effect=TimeoutError("timed out")), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as exit_ctx:
                main(["create-doc", "--title", "T", "--execute", "--json"])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("doc_id=NewDocId001", err.getvalue())


if __name__ == "__main__":
    unittest.main()
