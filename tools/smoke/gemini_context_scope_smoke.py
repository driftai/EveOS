import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules.eve_state_store_layers_summary import build_gemini_context_from_state


def build_state():
    return {
        "metadata": {"version": 1},
        "bookmarks": {
            "config": {
                "activeWorkspace": "main",
                "workspaces": [
                    {
                        "id": "main",
                        "name": "Main",
                        "subTabs": [
                            {"id": "child", "name": "Child", "subTabs": []},
                            {"id": "shortcut", "name": "Child Shortcut", "linkedTo": "child", "subTabs": []},
                        ],
                    },
                    {"id": "other", "name": "Other", "subTabs": []},
                ],
                "categoryOrderByWorkspace": {
                    "main": ["Alpha"],
                    "child": ["Beta"],
                    "shortcut": ["Shortcut Local"],
                    "other": ["Gamma"],
                },
                "customOrderEnabled": ["main::Alpha"],
                "customOrderSort": {"main::Alpha": "asc"},
                "customOrder": {"main::Alpha": {"m2": 1, "m1": 2}},
                "hideStatsScoped": [],
            },
            "links": [
                {
                    "id": "m1",
                    "title": "YouTube",
                    "url": "https://youtube.com/watch?v=abc",
                    "workspace": "main",
                    "category": "Alpha",
                    "folderId": "fa-child",
                    "notes": "Main notes",
                    "chapter": "12",
                    "status": "Reading",
                    "done": False,
                    "tags": ["Video", "Reference"],
                    "genres": ["Education"],
                    "coverImage": "https://img.test/youtube.jpg",
                    "additionalCovers": ["https://img.test/youtube-alt.jpg"],
                    "updatedAt": "2026-06-17T01:02:03Z",
                    "relatedUrls": ["https://example.test/mirror"],
                },
                {
                    "id": "m2",
                    "title": "Root Main",
                    "url": "https://example.test/root",
                    "workspace": "main",
                    "category": "Alpha",
                    "done": True,
                },
                {"id": "c1", "title": "Child Bookmark", "workspace": "child", "category": "Beta"},
                {"id": "s1", "title": "Shortcut Bookmark", "workspace": "shortcut", "category": "Shortcut Local"},
                {"id": "o1", "title": "Other Bookmark", "workspace": "other", "category": "Gamma"},
            ],
            "folders": {
                "main::Alpha": {
                    "nodes": [
                        {"id": "fa", "name": "Alpha Folder", "order": 1},
                        {"id": "fa-child", "name": "Video Sources", "parentId": "fa", "order": 1},
                    ]
                },
                "child::Beta": [{"id": "fb", "name": "Beta Folder"}],
                "shortcut::Shortcut Local": [{"id": "fs", "name": "Shortcut Folder"}],
                "other::Gamma": [{"id": "fg", "name": "Gamma Folder"}],
            },
            "pins": [
                {"id": "pin-main", "targetType": "bookmark", "targetId": "m1", "scopeType": "card", "order": 1},
                {"id": "pin-card-alpha", "targetType": "card", "targetId": "main::Alpha", "scopeType": "tab"},
                {"id": "pin-folder-alpha", "targetType": "folder", "targetId": "main::Alpha::fa-child"},
                {"id": "pin-child", "targetType": "bookmark", "targetId": "c1"},
                {"id": "pin-other", "targetType": "bookmark", "targetId": "o1"},
            ],
        },
        "library": {
            "categories": {
                "main::Alpha": {
                    "dataType": "graphicNovels",
                    "entries": [{
                        "id": "lm",
                        "title": "Library Main",
                        "status": "Reading",
                        "aliases": ["YT"],
                        "tags": ["LibraryTag"],
                        "chapter": "99",
                    }]
                },
                "child::Beta": {"entries": [{"id": "lc", "title": "Library Child"}]},
                "shortcut::Shortcut Local": {"entries": [{"id": "ls", "title": "Library Shortcut"}]},
                "other::Gamma": {"entries": [{"id": "lo", "title": "Library Other"}]},
            },
            "connections": [
                {"workspaceId": "main", "linkId": "m1", "libraryEntryId": "lm"},
                {"workspaceId": "child", "linkId": "c1", "libraryEntryId": "lc"},
                {"workspaceId": "shortcut", "linkId": "s1", "libraryEntryId": "ls"},
                {"workspaceId": "other", "linkId": "o1", "libraryEntryId": "lo"},
            ],
        },
        "knowledge": {
            "scopedStorage": {
                "alpha": {"wikiEntries": [{"title": "Alpha Wiki"}]},
                "beta": {"wikiEntries": [{"title": "Beta Wiki"}]},
                "gamma": {"wikiEntries": [{"title": "Gamma Wiki"}]},
            }
        },
    }


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def collect_tree_bookmarks(card):
    items = list(card.get("rootBookmarks") or [])

    def walk(folder):
        items.extend(folder.get("bookmarks") or [])
        for child in folder.get("folders") or []:
            walk(child)

    for folder in card.get("folders") or []:
        walk(folder)
    return items


def collect_tree_bookmark_ids(card):
    return [bookmark["id"] for bookmark in collect_tree_bookmarks(card)]


def main():
    state = build_state()

    branch = build_gemini_context_from_state(
        state,
        mode="summary",
        sample_limit=25,
        scope="workspace",
        workspace_id="main",
    )["payload"]
    assert_true(branch["scope"]["scope"] == "workspace", "branch scope should be workspace")
    assert_true(branch["counts"]["bookmarks"] == 4, "branch should include main + child + shortcut bookmarks")
    assert_true(branch["counts"]["workspaces"] == 3, "branch should include main + child + shortcut workspaces")
    assert_true("main" in branch["breakdown"]["bookmarksByWorkspace"], "main workspace missing")
    assert_true("child" in branch["breakdown"]["bookmarksByWorkspace"], "child workspace missing")
    assert_true("shortcut" in branch["breakdown"]["bookmarksByWorkspace"], "shortcut workspace missing")
    assert_true("other" not in branch["breakdown"]["bookmarksByWorkspace"], "unrelated workspace leaked")
    assert_true(branch["breakdown"]["folders"]["totalFolders"] == 4, "folder overview should be scoped")
    by_card = branch["breakdown"]["folders"]["byCard"]
    assert_true(by_card["main::Alpha"]["folderCount"] == 2, "main::Alpha folder count missing")
    assert_true(by_card["child::Beta"]["folderCount"] == 1, "child::Beta folder count missing")
    assert_true(by_card["shortcut::Shortcut Local"]["folderCount"] == 1, "shortcut folder count missing")
    assert_true("other::Gamma" not in by_card, "unrelated card leaked into folder overview")
    health = branch["breakdown"]["nexusSignals"]["health"]
    assert_true(health["done"] == 1, "Nexus done count mismatch")
    assert_true(health["pending"] == 3, "Nexus pending count mismatch")
    assert_true(health["withCovers"] == 1 and health["missingCovers"] == 3, "Nexus cover counts mismatch")
    assert_true(health["withAdditionalCovers"] == 1 and health["missingIcons"] == 4, "Nexus extra cover/icon counts mismatch")
    assert_true(health["withNotes"] == 1, "Nexus note signal missing")
    assert_true(health["withProgress"] == 1, "Nexus progress signal missing")
    assert_true(health["withRelatedUrls"] == 1, "Nexus related-url signal missing")
    assert_true(branch["breakdown"]["nexusSignals"]["topTags"]["Video"] == 1, "Nexus tag signal missing")
    assert_true(branch["breakdown"]["libraryByStatus"]["Reading"] == 1, "library status count missing")
    assert_true(branch["breakdown"]["libraryByStatus"]["Unknown"] == 2, "library unknown status count missing")

    assert_true("bookmarks" not in branch["samples"], "samples.bookmarks should be dropped (bookmarks ship in cardTrees)")

    structured = branch["structuredScope"]
    workspaces = structured["workspaces"]
    main_workspace = next(item for item in workspaces if item["id"] == "main")
    assert_true(any(child.get("isShortcut") and child.get("linkedTo") == "child" for child in main_workspace["children"]), "shortcut tab context missing")
    plain_child = next(child for child in main_workspace["children"] if child["id"] == "child")
    assert_true("isShortcut" not in plain_child and "linkedTo" not in plain_child, "non-shortcut tabs should not carry shortcut fields")

    alpha_card = next(card for card in structured["cardTrees"] if card["scopedKey"] == "main::Alpha")
    assert_true(alpha_card["pinned"] is True, "card pin missing")
    assert_true(alpha_card["cardType"] == "graphicNovels", "card type missing")
    assert_true(alpha_card["libraryEntryCount"] == 1, "library entry count missing")
    assert_true(alpha_card["settings"]["taskModeEnabled"] is True, "task mode state missing")
    assert_true(alpha_card["settings"]["customOrderEnabled"] is True, "custom order enabled missing")
    assert_true(alpha_card["settings"]["customOrderSort"] == "asc", "custom order sort missing")
    assert_true(alpha_card["settings"]["cardOrderIndex"] == 1, "card order index missing")
    assert_true(alpha_card["rootBookmarks"][0]["id"] == "m2", "root bookmark custom order missing")

    alpha_folder = alpha_card["folders"][0]
    video_folder = alpha_folder["folders"][0]
    assert_true(video_folder["id"] == "fa-child", "nested folder missing")
    assert_true(video_folder["pinned"] is True, "folder pin missing")
    youtube = video_folder["bookmarks"][0]
    assert_true(youtube["id"] == "m1", "foldered bookmark missing")
    assert_true(youtube["title"] == "YouTube", "YouTube tree bookmark missing")
    assert_true(youtube["card"] == "main::Alpha", "bookmark card locator missing")
    assert_true("bookmarkIdentifiers" not in youtube, "empty bookmark identifiers should be pruned")
    assert_true("folderPath" not in youtube and "location" not in youtube, "folder placement is encoded by tree nesting")
    assert_true("cardCategory" not in youtube and "category" not in youtube and "workspace" not in youtube, "card locator should not be duplicated")
    assert_true(youtube["urls"]["primary"] == "https://youtube.com/watch?v=abc", "tree primary URL missing")
    assert_true(youtube["urls"]["related"] == ["https://example.test/mirror"], "tree related URL missing")
    assert_true("url" not in youtube and "relatedUrls" not in youtube, "duplicate top-level url keys should be dropped")
    assert_true("taskStatus" not in youtube and youtube["done"] is False, "done boolean should replace taskStatus")
    assert_true("bookmarkLabels" not in youtube and "identifiers" not in youtube, "identifier duplicates should be dropped")
    assert_true(youtube["library"]["linked"] is True, "tree library link missing")
    assert_true(youtube["library"]["aliases"] == ["YT"], "library aliases missing")
    assert_true(youtube["pinned"] is True and youtube["pin"]["scopeType"] == "card", "bookmark pin scope missing")
    assert_true(youtube["sort"]["customOrderNumber"] == 2, "custom order number missing")

    # Token-budget guard: super-long titles/URLs must be truncated on the server relay path too.
    long_state = build_state()
    long_state["bookmarks"]["links"].append({
        "id": "long1",
        "title": "Very Long Title " * 40,
        "url": "https://example.test/really/long/path?" + "&".join(f"p{i}={'x' * 40}" for i in range(30)) + "&utm_source=tracker",
        "workspace": "main",
        "category": "Alpha",
        "relatedUrls": ["https://mirror.test/" + "y" * 500],
        "coverImage": "https://img.test/" + "z" * 500 + ".jpg",
    })
    long_branch = build_gemini_context_from_state(
        long_state, mode="summary", sample_limit=25, scope="workspace", workspace_id="main",
    )["payload"]
    long_card = next(card for card in long_branch["structuredScope"]["cardTrees"] if card["scopedKey"] == "main::Alpha")
    long_view = next(item for item in collect_tree_bookmarks(long_card) if item["id"] == "long1")
    assert_true(len(long_view["title"]) <= 160, "long title should be capped at 160 chars")
    assert_true(long_view["title"].endswith("..."), "capped title should end with ellipsis")
    assert_true(len(long_view["urls"]["primary"]) <= 180, "long primary URL should be capped at 180 chars")
    assert_true("utm_source" not in long_view["urls"]["primary"], "tracking params should be stripped")
    assert_true(all(len(url) <= 180 for url in long_view["urls"]["related"]), "long related URLs should be capped")
    assert_true(len(long_view["covers"]["primary"]) <= 180, "long cover URL should be capped")

    tree_ids = collect_tree_bookmark_ids(alpha_card)
    assert_true(tree_ids.count("m1") == 1 and tree_ids.count("m2") == 1, "card tree duplicated bookmarks")
    assert_true(any(card["scopedKey"].startswith("shortcut::") for card in structured["cardTrees"]), "shortcut card tree missing")
    assert_true(structured["systemViews"]["withCovers"]["count"] >= 1, "with-cover system view missing")
    assert_true(structured["systemViews"]["withAdditionalCovers"]["count"] >= 1, "additional-cover system view missing")
    assert_true(structured["systemViews"]["libraryLinked"]["count"] >= 3, "library-linked system view missing")

    nexus_log = branch["nexusLog"]
    assert_true(nexus_log["schema"] == "eveos.nexus-log.compact.v1", "Nexus log schema missing")
    assert_true(any(item["title"] == "YouTube" and item["card"] == "main::Alpha" for item in nexus_log["recentUpdates"]), "Nexus recent update log missing bookmark card locator")
    assert_true(any(item["scopedKey"] == "main::Alpha" and "Video Sources" in item["folderNames"] for item in nexus_log["folderCards"]), "Nexus folder-card log missing folder names")
    assert_true(any(item["bookmarkTitle"] == "YouTube" and item["libraryTitle"] == "Library Main" for item in nexus_log["libraryConnections"]), "Nexus library connection log missing")
    assert_true(nexus_log["systemViewHints"]["withCovers"] >= 1, "Nexus system-view hints missing covers")

    # Whitespace guard: every tier ships compact JSON — header line + exactly one JSON line,
    # no pretty-print indentation anywhere (JSON escapes embedded newlines, so real newlines
    # only come from indent).
    for tier in ["brief", "summary", "deep", "full"]:
        tier_text = build_gemini_context_from_state(
            state, mode=tier, sample_limit=25, scope="workspace", workspace_id="main",
        )["contextText"]
        assert_true(len(tier_text.split("\n")) == 2, f"{tier} tier should ship compact single-line JSON")

    # Merge-history notes must ship as one-line markers, never the raw block.
    merge_state = build_state()
    merge_state["bookmarks"]["links"].append({
        "id": "merged1",
        "title": "Merged Bookmark",
        "url": "https://example.test/merged",
        "workspace": "main",
        "category": "Alpha",
        "notes": (
            "My own note about this.\n"
            "=== Bookmark Merge ===\n"
            "Merged At: 2026-05-03T23:57:43.294Z\n"
            "Reason: Manual bulk merge with explicit base from Search Monitor.\n"
            "Mode: manual\n"
            "Destination Kept: Merged Bookmark <https://example.test/merged>\n"
            "Incoming Title: Old Duplicate Bookmark\n"
            "Incoming URL: https://example.test/old-dupe\n"
            "Incoming Scope: child / Beta\n"
            "\n"
            "Incoming Bookmark Notes:\n"
            "Some long incoming notes that should not ship.\n"
            "=== Alternate Links ===\n"
            "https://mirror-a.test/x\n"
            "https://mirror-b.test/y\n"
        ),
    })
    merge_branch = build_gemini_context_from_state(
        merge_state, mode="summary", sample_limit=25, scope="workspace", workspace_id="main",
    )["payload"]
    merge_card = next(card for card in merge_branch["structuredScope"]["cardTrees"] if card["scopedKey"] == "main::Alpha")
    merged_view = next(item for item in collect_tree_bookmarks(merge_card) if item["id"] == "merged1")
    merged_notes = merged_view["notes"]
    assert_true(merged_notes.startswith("My own note about this."), "freeform note text should be kept")
    assert_true('[Merged "Old Duplicate Bookmark" from Child/Beta on 2026-05-03]' in merged_notes, "merge block should compact to a one-line marker with resolved tab name")
    assert_true("[+2 alternate links in stored notes]" in merged_notes, "alternate links should compact to a count marker")
    assert_true("Merged At:" not in merged_notes and "Incoming URL" not in merged_notes, "raw merge block should not ship")
    assert_true("should not ship" not in merged_notes, "incoming merged notes body should not ship")

    card = build_gemini_context_from_state(
        state,
        mode="full",
        sample_limit=25,
        scope="card",
        workspace_id="main",
        category_name="Alpha",
    )["payload"]
    assert_true(card["scope"]["scope"] == "card", "card scope metadata missing")
    assert_true(card["counts"]["bookmarks"] == 2, "card scope should include requested card links")
    assert_true(card["counts"]["cards"] == 1, "card scope should include one selected card")
    card_tree = next(item for item in card["structuredScope"]["cardTrees"] if item["scopedKey"] == "main::Alpha")
    assert_true(set(collect_tree_bookmark_ids(card_tree)) == {"m1", "m2"}, "card scope link set wrong")
    assert_true(any(folder["id"] == "fa" for folder in card_tree["folders"]), "card folder state missing")
    assert_true(not any(item["scopedKey"] == "child::Beta" for item in card["structuredScope"]["cardTrees"]), "child card leaked into card scope")

    # A repeated card name in another workspace must not enter the count or take a sample slot.
    crowded = build_state()
    links = crowded["bookmarks"]["links"]
    links.insert(0, {"id": "foreign", "workspace": "other", "category": "Alpha", "done": True,
                     "title": "Other Alpha", "url": "https://example.test/other-alpha"})
    links.extend({"id": f"extra-{i}", "workspace": "main", "category": "Alpha", "done": True,
                  "title": f"Extra {i}", "url": f"https://example.test/extra-{i}"} for i in range(12))
    for limit, expected_size in ((25, 10), (6, 6)):
        scoped = build_gemini_context_from_state(
            crowded, mode="full", sample_limit=limit, scope="card", workspace_id="main", category_name="Alpha",
        )["payload"]["structuredScope"]
        done = scoped["systemViews"]["done"]
        assert_true(done["count"] == 13, "done count should include every selected match before sampling")
        assert_true([item["id"] for item in done["samples"]] == ["m2"] + [f"extra-{i}" for i in range(expected_size - 1)],
                    "done samples lost their order, exceeded the budget or crossed the workspace boundary")
        assert_true(all(item["card"] == "main::Alpha" for item in done["samples"]), "wrong card locator")

    all_scope = build_gemini_context_from_state(
        state,
        mode="summary",
        sample_limit=25,
        scope="all",
    )["payload"]
    assert_true(all_scope["scope"]["scope"] == "all", "all scope metadata missing")
    assert_true(all_scope["counts"]["bookmarks"] == 5, "all scope should include full datapack")

    selected_group = build_gemini_context_from_state(
        state,
        mode="summary",
        sample_limit=25,
        scope="all",
        workspace_ids="main,child",
    )["payload"]
    assert_true(selected_group["scope"]["scope"] == "all", "selected group should keep all-scope metadata")
    assert_true(selected_group["counts"]["bookmarks"] == 3, "selected group should filter to workspaceIds")
    assert_true("other" not in selected_group["breakdown"]["bookmarksByWorkspace"], "selected group leaked unrelated workspace")
    group_workspaces = selected_group["structuredScope"]["workspaces"]
    assert_true([item["id"] for item in group_workspaces] == ["main"], "nested selected tab should not duplicate at top level")
    assert_true(any(child["id"] == "child" for child in group_workspaces[0]["children"]), "selected sub tab should stay nested under its parent")

    manual_group = build_gemini_context_from_state(
        state,
        mode="summary",
        sample_limit=25,
        scope="group",
        workspace_id="main",
        workspace_ids="main,child",
    )["payload"]
    assert_true(manual_group["scope"]["scope"] == "group", "manual group scope metadata missing")
    assert_true(manual_group["counts"]["bookmarks"] == 3, "manual group should include only its selected tab branches")
    assert_true("other" not in manual_group["breakdown"]["bookmarksByWorkspace"], "manual group leaked unrelated workspace")

    nested_state = build_state()
    nested_state["bookmarks"]["folders"]["main::Alpha"] = {
        "nodes": [
            "malformed-non-dict-entry",
            None,
            {
                "id": "fa",
                "name": "Alpha Folder",
                "children": [
                    {"id": "fa-nested", "name": "Nested Child", "subFolders": [{"id": "fa-leaf", "name": "Leaf"}]}
                ],
            },
        ]
    }
    nested_summary = build_gemini_context_from_state(
        nested_state, mode="summary", sample_limit=25, scope="workspace", workspace_id="main"
    )["payload"]
    assert_true(
        nested_summary["breakdown"]["folders"]["byCard"]["main::Alpha"]["folderCount"] == 3,
        "folder overview must count nested children/subFolders and skip malformed non-dict entries",
    )

    import server_modules.eve_state_store_gemini_structure as gemini_structure_facade
    assert_true(
        hasattr(gemini_structure_facade, "__all__")
        and "build_structured_scope" in gemini_structure_facade.__all__,
        "gemini structure facade must publish __all__ including build_structured_scope",
    )

    print("GEMINI_CONTEXT_SCOPE_SMOKE_OK")


if __name__ == "__main__":
    main()
