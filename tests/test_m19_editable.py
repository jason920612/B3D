"""第一方原生檔案範圍與兩平台隔離建置。"""
import os
import unittest
from hashlib import sha256
from unittest.mock import patch

from b3d import B3DError, m19linux
from b3d.m19source import DEFAULT, MODULE_EDIT, MODULE_FILES, build_jobs, change_source, editable, source_tree


class EditableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = source_tree(list(MODULE_FILES))

    def test_every_declared_unit_belongs_to_a_selected_module(self):
        self.assertEqual(len(MODULE_FILES), 10)
        self.assertIn("game/render/api.hpp", self.tree)
        for name in MODULE_EDIT:
            with self.subTest(name=name):
                self.assertIn(name, self.tree)
                self.assertTrue(editable(self.tree, name))
                isolated = {name: self.tree[name]}
                self.assertFalse(editable(isolated, name))
                mod = name.split("/")[1]
                isolated[f"game/{mod}/module.cmake"] = b""
                del isolated[name]
                self.assertFalse(editable(isolated, name))
        self.assertFalse(editable(source_tree(["npc"]), "game/npc/city.cpp"))

    def test_neither_metadata_nor_patch_implicitly_allow_new_or_protected_files(self):
        for name in ("game/physics/future.cpp", "game/physics/solver.cmake", "game/network/endpoint.hpp",
                     "game/network/transport.cpp", "game/network/server.cpp", "game/play/graph/lua/lapi.c",
                     "game/play/graph/script.cpp", "game/play/audio/test.cpp", "game/play/island_cooked.hpp",
                     "game/play/bot.cpp", "game/advanced/reference.hpp", "tests/test_m14_motion.cpp",
                     "game/advanced/pages.cpp", "game/network/replication.cpp", "game/render/api.hpp",
                     "game/lighting/optics.cpp", "game/lighting/shadow.cpp"):
            with self.subTest(name=name):
                tree = {**self.tree, name: b"abc"}
                self.assertFalse(editable(tree, name))
                with self.assertRaises(B3DError) as err:
                    change_source(tree, [dict(path=name, old_digest=sha256(b"abc").hexdigest(),
                                              action="replace", content="def")])
                self.assertEqual(err.exception.code, "PERMISSION_DENIED")

    def test_existing_core_contract_and_unselected_module(self):
        tree = source_tree(DEFAULT)
        self.assertTrue(editable(tree, "game/src/research.hpp"))
        self.assertTrue(editable(tree, "game/trial/query.hpp"))
        self.assertTrue(editable(tree, "game/physics/query.cpp"))
        self.assertFalse(editable(tree, "game/network/live.cpp"))
        self.assertFalse(editable(tree, "game/physics/new.cpp"))
        self.assertFalse(editable(tree, "game/physics/../src/memory.cpp"))

    def test_network_products_and_compile_slots(self):
        tools = {k: "/bin/" + k for k in ("clang++", "cmake", "ninja")}
        with patch.dict(os.environ, {"B3D_RESEARCH_JOBS": "1"}):
            _, outputs, (configure, build) = m19linux._commands(tools, DEFAULT + ["network"])
            self.assertEqual(outputs, {"network_server": "b3d-server", "network_client": "b3d-client"})
            self.assertEqual(build[-3:], ["b3d-game", "b3d-server", "b3d-client"])
            self.assertIn("-DBUILD_TESTING=OFF", configure)
            self.assertEqual(build[build.index("--parallel") + 1], "1")
        with patch.dict(os.environ, {"B3D_RESEARCH_JOBS": "3"}), self.assertRaises(B3DError):
            build_jobs()
