"""Wave 45 CRITICAL behavioral contracts for EveOS state-store paths, backup, session, and reader."""
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from server_modules import (
    eve_state_store_backup as store_backup,
    eve_state_store_io_read as store_read,
    eve_state_store_paths as store_paths,
    eve_state_store_session as store_session,
)
from server_modules.eve_state_store_transaction import UncertainTransaction


def _mk_tab(root: Path, folder: str, tab_id: str, name: str | None = None) -> Path:
    tab = root / folder
    (tab / "cards").mkdir(parents=True, exist_ok=True)
    payload = {"id": tab_id}
    if name:
        payload["name"] = name
    (tab / "tab.json").write_text(json.dumps(payload), encoding="utf-8")
    return tab


def _mk_card(cards_dir: Path, folder: str, card_meta: dict | None = None, entries: dict[str, dict] | None = None) -> Path:
    card = cards_dir / folder
    (card / "entries").mkdir(parents=True, exist_ok=True)
    if card_meta is not None:
        (card / "card.json").write_text(json.dumps(card_meta), encoding="utf-8")
    for fname, data in (entries or {}).items():
        (card / "entries" / fname).write_text(json.dumps(data), encoding="utf-8")
    return card


class StateStorePathsAndBackupTests(unittest.TestCase):
    def test_paths_resolution_coercion_and_target_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            store = base / "store"
            tabs = store / "tabs"
            ws_main = _mk_tab(tabs, "main--abcd", "main", "Main")
            nested = _mk_tab(ws_main / "tabs", "sub-1--ef01", "sub-1", "Sub")
            card = _mk_card(nested / "cards", "Art", {"categoryName": "Art", "workspaceId": "sub-1"})
            card_no_ws = _mk_card(ws_main / "cards", "Fallback", {"title": "Fallback Title"})
            loose_cards = base / "loose" / "cards"
            _mk_card(loose_cards, "LooseCard", {"workspaceId": "ws-loose"})
            wrapper = base / "wrapper"
            wrapped_store = wrapper / "inner"
            (wrapped_store / "_meta").mkdir(parents=True)

            self.assertEqual(store_paths.resolve_raw_path(""), store_paths.DEFAULT_STORE_ROOT.resolve())
            self.assertEqual(store_paths.guess_workspace_id_from_folder_name(""), "main")
            self.assertEqual(store_paths.guess_workspace_id_from_folder_name("alpha-2--ff"), "alpha")
            self.assertEqual(store_paths.read_json_dict(base / "missing.json"), {})
            (base / "list.json").write_text("[1,2]", encoding="utf-8")
            self.assertEqual(store_paths.read_json_dict(base / "list.json"), {})

            self.assertEqual(store_paths.infer_workspace_from_card_folder(card_no_ws), "main")
            self.assertEqual(store_paths.infer_category_from_card_folder(card_no_ws), "Fallback Title")
            self.assertEqual(store_paths.infer_workspace_from_cards_root(loose_cards, config={"activeWorkspace": "cfg-ws"}), "cfg-ws")
            self.assertEqual(store_paths.infer_workspace_from_cards_root(loose_cards, store_meta={"activeWorkspace": "meta-ws"}), "meta-ws")
            self.assertEqual(store_paths.infer_workspace_from_cards_root(loose_cards), "ws-loose")
            self.assertEqual(store_paths.infer_workspace_from_cards_root(base / "missing-cards"), "main")

            self.assertEqual(store_paths.coerce_store_root(tabs), store)
            self.assertEqual(store_paths.coerce_store_root(nested / "cards"), store)
            self.assertEqual(store_paths.coerce_store_root(card / "entries"), store)
            self.assertEqual(store_paths.coerce_store_root(nested), store)
            self.assertEqual(store_paths.coerce_store_root(card), store)
            self.assertEqual(store_paths.coerce_store_root(wrapper), wrapped_store)
            self.assertEqual(store_paths.coerce_store_root(store, depth=7), store)
            self.assertEqual(store_paths.coerce_store_root(store / "tabs" / "cards"), store)
            self.assertEqual(store_paths.coerce_store_root(loose_cards), base / "loose")

            req, root, sel = store_paths.resolve_store_target(str(tabs))
            self.assertEqual((root, sel["layer"]), (store, "store"))
            _, root, sel = store_paths.resolve_store_target(str(nested))
            self.assertEqual((root, sel["layer"], sel["workspaceId"]), (store, "tab", "sub-1"))
            _, root, sel = store_paths.resolve_store_target(str(nested / "cards"))
            self.assertEqual((root, sel["layer"], sel["workspaceId"]), (store, "tab", "sub-1"))
            _, _, sel = store_paths.resolve_store_target(str(loose_cards))
            self.assertEqual((sel["layer"], sel["workspaceId"]), ("tab", "ws-loose"))
            req, root, sel = store_paths.resolve_store_target(str(card / "entries"))
            self.assertEqual((req, root, sel["layer"], sel["workspaceId"], sel["categoryName"]),
                             (card, store, "card", "sub-1", "Art"))
            _, root, sel = store_paths.resolve_store_target(str(store))
            self.assertEqual((root, sel["layer"]), (store, "store"))

    def test_backup_card_and_folder_layers_and_collision_scoping(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            active = {"root": base / "none"}

            @contextmanager
            def temp_root(path):
                prev = active["root"]
                active["root"] = Path(path)
                try:
                    yield
                finally:
                    active["root"] = prev

            def fake_write(state, progress_callback=None):
                r = active["root"]
                (r / "knowledge").mkdir(parents=True, exist_ok=True)
                (r / "knowledge" / "scoped-storage.json").write_text('{"scopedStorage":{"k":"v"}}', encoding="utf-8")
                t1 = _mk_tab(r / "tabs", "ws1", "ws1")
                t2 = _mk_tab(t1 / "tabs", "ws2", "ws2")
                _mk_card(t1 / "cards", "Shared", {"name": "Shared"})
                _mk_card(t2 / "cards", "Shared", {"name": "Shared"})
                if callable(progress_callback):
                    progress_callback({"phase": "writing"})
                return {"ok": True}

            self.assertEqual(
                store_backup.read_state_from_root(base, temporary_store_root=temp_root, read_modular_state=lambda apply_selection=False: {"sel": apply_selection}),
                {"sel": False},
            )
            self.assertEqual(
                store_backup.write_state_to_root({"a": 1}, base / "direct", temporary_store_root=temp_root, write_modular_state_full=lambda s: {"w": s}),
                {"w": {"a": 1}},
            )
            self.assertEqual(list(store_backup.iter_tab_folders_recursive(base / "absent", looks_like_tab_folder=store_paths.looks_like_tab_folder)), [])

            events = []
            sample_state = {"bookmarks": {"links": [{"id": "l1"}, {"id": "l2"}]}}
            card_out = base / "card-backup"
            res_card = store_backup.write_card_layer_backup_to_root(
                sample_state, card_out, progress_callback=events.append,
                temporary_store_root=temp_root, write_modular_state_full=fake_write,
                looks_like_tab_folder=store_paths.looks_like_tab_folder,
                safe_filename=lambda name, _fb: name.replace(" ", "_"),
            )
            self.assertEqual(res_card["summary"], {"tabs": 2, "cards": 2, "bookmarks": 2})
            self.assertTrue((card_out / "cards" / "Shared").is_dir())
            self.assertTrue((card_out / "cards" / "ws2--Shared").is_dir())
            self.assertTrue((card_out / "knowledge" / "scoped-storage.json").is_file())

            folder_out = base / "folder-backup"
            res_folder = store_backup.write_folder_layer_backup_to_root(
                sample_state, folder_out, progress_callback=events.append,
                temporary_store_root=temp_root, write_modular_state_full=fake_write,
                looks_like_tab_folder=store_paths.looks_like_tab_folder,
                safe_filename=lambda name, _fb: name.replace(" ", "_"),
            )
            self.assertEqual(res_folder["summary"], {"tabs": 2, "cards": 2, "bookmarks": 2})
            self.assertTrue((folder_out / "state" / "folder-state.json").is_file())
            self.assertTrue((folder_out / "cards" / "ws2--Shared").is_dir())
            self.assertGreaterEqual(len(events), 4)


class StateStoreSessionAndReadTests(unittest.TestCase):
    def test_session_picker_settings_transactional_and_active_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            store = base / "modular-state"
            tabs = store / "tabs"
            ws = _mk_tab(tabs, "main", "main", "Main")
            settings_file = base / "settings.json"
            logger = logging.getLogger("test-store-session")

            # Native picker via fake tkinter/filedialog module.
            class _FakeRoot:
                def withdraw(self): pass
                def attributes(self, *_a): pass
                def destroy(self): pass

            fake_tk = types.ModuleType("tkinter")
            fake_tk.Tk = _FakeRoot
            fake_fd = types.ModuleType("tkinter.filedialog")
            fake_fd.askdirectory = lambda **kw: str(store) if kw.get("initialdir") else ""
            fake_tk.filedialog = fake_fd
            with mock.patch.dict(sys.modules, {"tkinter": fake_tk, "tkinter.filedialog": fake_fd}):
                self.assertEqual(store_session.pick_folder_path_native(store_paths.resolve_raw_path, str(store)), str(store))
                self.assertEqual(store_session.pick_folder_path_native(store_paths.resolve_raw_path, ""), "")

            resolved, meta_d, tabs_d = store_session.build_store_paths(store_paths.resolve_store_path, str(tabs))
            self.assertEqual((resolved, meta_d, tabs_d), (store, store / "_meta", store / "tabs"))

            # Non-transactional settings load branches.
            self.assertEqual(store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger), (store, False))
            settings_file.write_text("{corrupt", encoding="utf-8")
            self.assertEqual(store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger), (store, True))

            store_session.save_store_settings(base, settings_file, 1, store, ws)
            self.assertEqual(store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger), (ws, False))

            # Missing requested path coerced back to existing store root.
            store_session.save_store_settings(base, settings_file, 1, base / "gone-active", store / "tabs" / "missing-tab" / "cards")
            p, dirty = store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger)
            self.assertEqual((p, dirty), (store, True))
            store_session.save_store_settings(base, settings_file, 1, store / "cards", base / "missing-req")
            p2, dirty2 = store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger)
            self.assertEqual((p2, dirty2), (store, True))
            store_session.save_store_settings(base, settings_file, 1, base / "missing-a", base / "missing-r")
            self.assertEqual(store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger), (store, True))

            # Transactional startup settings (valid + error guards).
            store_session.save_store_settings(base, settings_file, 1, store, ws)
            selected, dirty_tx = store_session.load_store_settings_path(
                store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger, recover_transactions=True,
            )
            self.assertEqual((selected, dirty_tx), (ws, False))
            settings_file.write_text(json.dumps({"schema": "bad", "version": 1}), encoding="utf-8")
            with self.assertRaises(UncertainTransaction):
                store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger, recover_transactions=True)
            store_session.save_store_settings(base, settings_file, 1, store, base)
            with self.assertRaises(UncertainTransaction):
                store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger, recover_transactions=True)
            store_session.save_store_settings(base, settings_file, 1, store, store / "tabs" / "no-such")
            with self.assertRaises(UncertainTransaction):
                store_session.load_store_settings_path(store, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger, recover_transactions=True)
            settings_file.unlink()
            fresh = base / "nonexistent-parent" / "modular-state"
            self.assertEqual(
                store_session.load_store_settings_path(fresh, settings_file, store_paths.resolve_raw_path, store_paths.resolve_store_path, logger, recover_transactions=True),
                (fresh, False),
            )

            # resolve_active_store_change: file-not-dir, create_if_missing, reject_owned.
            plain_file = base / "a-file.txt"
            plain_file.write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):
                store_session.resolve_active_store_change(str(plain_file), resolve_store_target=store_paths.resolve_store_target, logger=logger)
            created_dir = base / "new-store"
            _, res_new, _ = store_session.resolve_active_store_change(str(created_dir), create_if_missing=True, resolve_store_target=store_paths.resolve_store_target, logger=logger)
            self.assertTrue(res_new.is_dir())
            with mock.patch("server_modules.eve_state_store_transaction_service.has_transaction_ownership", return_value=True):
                with self.assertRaises(ValueError):
                    store_session.resolve_active_store_change(str(store), resolve_store_target=store_paths.resolve_store_target, logger=logger, reject_owned=True)

    def test_read_modular_state_raw_nested_tabs_direct_cards_duplicates_and_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            with self.assertRaises(FileNotFoundError):
                store_read.read_modular_state_raw(store_root=base / "nope", meta_dir=base / "_meta", tabs_dir=base / "tabs", format_version="3.0")

            store = base / "store"
            meta = store / "_meta"
            tabs = store / "tabs"
            meta.mkdir(parents=True)
            (meta / "store.json").write_text(json.dumps({"updatedAt": "2027-01-01T00:00:00Z", "activeWorkspace": "main"}), encoding="utf-8")
            (meta / "config.json").write_text(json.dumps({"workspaces": [{"id": "main", "name": "Main"}], "activeWorkspace": "main"}), encoding="utf-8")
            (meta / "pins.json").write_text(json.dumps({"schema": "bad"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                store_read.read_modular_state_raw(store_root=store, meta_dir=meta, tabs_dir=tabs, format_version="3.0")

            (meta / "pins.json").write_text(json.dumps({"schema": "eveos.quick-pins.v1", "pins": []}), encoding="utf-8")
            (store / "knowledge").mkdir(parents=True)
            (store / "knowledge" / "scoped-storage.json").write_text(json.dumps({"scopedStorage": {"ns": {"a": 1}}}), encoding="utf-8")

            ws_main = _mk_tab(tabs, "main", "main", "Main Renamed")
            ws_sub = _mk_tab(ws_main / "tabs", "child", "child", "Child Tab")
            _mk_tab(tabs, "orphan", "orphan", "Orphan Tab")
            card_a = _mk_card(ws_main / "cards", "CardA", {"categoryName": "CardA"}, {
                "b1.json": {
                    "bookmark": {"id": "dup1", "title": "Old", "url": "https://old.example"},
                    "library": {"linked": True, "connection": {}, "entry": {"id": "lib-1", "title": "Comic 1"}},
                }
            })
            card_b = _mk_card(ws_sub / "cards", "CardB", {"categoryName": "CardB"}, {
                "b2.json": {
                    "bookmark": {"id": "dup1", "title": "New", "url": "https://new.example"},
                    "library": {"linked": True, "connection": {}, "entry": {"id": "lib-2", "title": "Comic 2"}},
                }
            })
            os.utime(card_a / "entries" / "b1.json", (1000, 1000))
            os.utime(card_b / "entries" / "b2.json", (2000, 2000))

            state = store_read.read_modular_state_raw(store_root=store, meta_dir=meta, tabs_dir=tabs, format_version="3.0", stable_metadata=True)
            self.assertEqual(state["metadata"]["date"], "2027-01-01T00:00:00Z")
            self.assertEqual(len(state["bookmarks"]["links"]), 1)
            self.assertEqual(state["bookmarks"]["links"][0]["title"], "New")
            self.assertEqual(state["library"]["connections"][0]["id"], "conn-dup1")
            self.assertEqual(state["knowledge"]["scopedStorage"], {"ns": {"a": 1}})
            ws_list = state["bookmarks"]["config"]["workspaces"]
            self.assertEqual(ws_list[0]["subTabs"][0]["id"], "child")
            self.assertTrue(any(w["id"] == "orphan" for w in ws_list))

            # Direct cards/ store (no tabs/ folder).
            direct = base / "direct-store"
            (direct / "_meta").mkdir(parents=True)
            _mk_card(direct / "cards", "DirectCat", {"categoryName": "DirectCat", "workspaceId": "ws-direct"}, {
                "d1.json": {"bookmark": {"id": "d1", "title": "Direct", "url": "https://d.example"}}
            })
            d_state = store_read.read_modular_state_raw(store_root=direct, meta_dir=direct / "_meta", tabs_dir=direct / "tabs", format_version="3.0")
            self.assertEqual(d_state["bookmarks"]["config"]["activeWorkspace"], "ws-direct")
            self.assertEqual(len(d_state["bookmarks"]["links"]), 1)


if __name__ == "__main__":
    unittest.main()
