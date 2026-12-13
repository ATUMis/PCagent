"""Регрессионные тесты PCagent. Требуется только Python 3.10+.

Запуск из корня репозитория
    python -I -B tests/test_pc_agent.py -v

При импорте выполняется код pc_agent.py из текущей копии проекта.
На 74a4761 проходят 9 проверок, 19 воспроизводят известные проблемы.
Связь тестов с задачами и примеры запуска есть в docs/PCagent-review.md.
"""
import importlib.util
import io
import json
import queue
import sys
import tempfile
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


def load_agent():
    path = Path(__file__).resolve().parents[1] / "pc_agent.py"
    spec = importlib.util.spec_from_file_location("pc_agent", path)
    module = importlib.util.module_from_spec(spec)
    tk = NS(Toplevel=object, filedialog=Mock(), messagebox=Mock(), TclError=RuntimeError)
    deps = dict(tkinter=tk, openai=None, pyautogui=None, pyperclip=None, pc_agent=module)
    with patch.dict(sys.modules, deps):
        spec.loader.exec_module(module)
    return module


pc = load_agent()


def response(*names, text=""):
    calls = [NS(id=f"call-{i}", function=NS(name=name, arguments="{}"))
             for i, name in enumerate(names)]
    return NS(choices=[NS(message=NS(content=text, tool_calls=calls))])


class AgentTests(unittest.TestCase):
    def replace(self, obj, key, value):
        p = patch.object(obj, key, value)
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.replace(pc, "CFG_PATH", Path(folder.name) / "sessions.json")
        self.replace(pc, "KEY_PATH", Path(folder.name) / "test.key")
        self.replace(pc, "SHOT_DIR", Path(folder.name) / "shots")
        self.time_tool = Mock(return_value={"local": "12:00"})
        self.screen = Mock(return_value={"ok": True, "__image_b64__": "AA=="})
        self.replace(pc, "TOOL_IMPL", {"get_time": self.time_tool,
                                       "take_screenshot": self.screen})
        self.replace(pc, "OpenAI", Mock())
        self.replace(pc, "urlreq", Mock())
        self.app = a = pc.AgentApp.__new__(pc.AgentApp)
        a.q, a.tasks, a.stop_event = queue.Queue(), queue.Queue(), threading.Event()
        a._running = a.allow_all_dangerous = False
        a.pending_images, a.plan_steps, a.plan_states = [], [], []
        a.chat, a.inp, a.danger_lbl, a.v_trust = Mock(), Mock(), Mock(), Mock()
        a.plan, a.sess_list, a.root = Mock(), Mock(), Mock()
        a.e_key, a.e_host, a.e_model = Mock(), Mock(), Mock()
        a._client = a._client_sig = None
        a._load()
        a._new_session(silent=True)
        self.client = Mock()
        a._get_client = Mock(return_value=self.client)
        self.api = self.client.chat.completions.create

    def test_roundtrip(self):
        self.app._persist({"role": "user", "content": "пример"})
        self.app._load()
        self.assertEqual(self.app._sess()["messages"], [{"role": "user", "content": "пример"}])

    def test_text_reply(self):
        self.api.return_value = response(text="ответ")
        self.assertTrue(self.app._agent_turn("вопрос"))
        self.assertEqual([m["role"] for m in self.app._window()], ["system", "user", "assistant"])

    def test_stop_before_turn(self):
        self.app.stop()
        self.assertFalse(self.app._agent_turn("пример"))
        self.api.assert_not_called()

    def test_stop_while_awaiting_reply(self):
        def delayed(**kw):
            self.app.stop()
            return response("get_time")

        self.api.side_effect = delayed
        self.app._agent_turn("пример")
        self.time_tool.assert_not_called()

    def test_stop_between_calls(self):
        def first(args):
            self.app.stop()
            return {"local": "12:00"}

        self.time_tool.side_effect = first
        self.api.return_value = response("get_time", "get_time")
        self.app._agent_turn("пример", max_steps=1)
        self.assertEqual(self.time_tool.call_count, 1)

    def test_tools_off_is_respected(self):
        self.app.settings["use_tools"] = False
        self.api.return_value = response("get_time")
        self.app._agent_turn("пример", max_steps=1)
        self.time_tool.assert_not_called()

    def test_invalid_args_skip_handler(self):
        reply = response("get_time")
        reply.choices[0].message.tool_calls[0].function.arguments = "{"
        self.api.return_value = reply
        self.app._agent_turn("пример", max_steps=1)
        self.time_tool.assert_not_called()

    def test_single_call(self):
        self.api.side_effect = [response("get_time"), response(text="12:00")]
        self.assertTrue(self.app._agent_turn("время"))
        self.time_tool.assert_called_once_with({})

    def test_switch_to_ollama_does_not_inherit_other_profile(self):
        marker = "dummy-profile-a"
        self.app.e_key.get.return_value = marker
        self.app.settings.update(api_key=marker, api_host="https://example.invalid/v1")
        self.app._save = Mock()
        self.app.set_ollama("http://localhost:11434", "test")
        self.assertNotEqual(self.app.settings.get("api_key"), marker)

    def test_reply_stays_with_original_session(self):
        original = self.app._sess()

        def switch(**kw):
            self.app._new_session(silent=True)
            return response(text="ответ A")

        self.api.side_effect = switch
        self.app._agent_turn("вопрос A")
        other = [m["content"] for s in self.app.sessions if s["id"] != original["id"]
                 for m in s["messages"]]
        self.assertEqual(([m["content"] for m in original["messages"]], other),
                         (["вопрос A", "ответ A"], []))

    def test_new_chat_resets_session_grant(self):
        self.app._trust(True)
        self.app._new_session(silent=True)
        self.assertFalse(self.app.allow_all_dangerous)

    def test_russian_stop(self):
        self.app._running = True
        self.app.inp.get.return_value = "/стоп"
        self.app.send()
        self.assertTrue(self.app.stop_event.is_set())
        self.assertTrue(self.app.tasks.empty())

    def test_russian_plan(self):
        self.app.inp.get.return_value = "/план пример"
        self.app.send()
        self.assertEqual(self.app.tasks.get_nowait(), ("plan", "пример"))

    def test_english_stop(self):
        self.app._running = True
        self.app.inp.get.return_value = "/stop"
        self.app.send()
        self.assertTrue(self.app.stop_event.is_set())

    def test_english_clear(self):
        self.app._persist({"role": "user", "content": "пример"})
        self.app.inp.get.return_value = "/clear"
        self.app.send()
        self.app._load()
        self.assertFalse(self.app._sess()["messages"])

    def test_russian_clear(self):
        self.app._persist({"role": "user", "content": "пример"})
        self.app.inp.get.return_value = "/очистить"
        self.app.send()
        self.app._load()
        self.assertFalse(self.app._sess()["messages"])

    def test_new_keeps_old_chat(self):
        old = self.app._sess()
        self.app._persist({"role": "user", "content": "пример"})
        self.app.inp.get.return_value = "/new"
        self.app.send()
        self.assertTrue(old["messages"])
        self.assertNotEqual(self.app.active, old["id"])

    def test_clear_button_clears_history(self):
        # На проверенной версии кнопка привязана непосредственно к clear_chat.
        # При разделении методов вызывать здесь новый обработчик кнопки.
        self.app._persist({"role": "user", "content": "пример"})
        self.app.clear_chat()
        self.app._load()
        self.assertEqual(self.app._sess()["messages"], [])

    def test_render_preserves_messages(self):
        self.app._persist({"role": "user", "content": "пример"})
        self.app._render_session()
        self.assertEqual(len(self.app._sess()["messages"]), 1)

    def test_stop_plan_after_failed_step(self):
        self.api.return_value = response(text='["первый","второй"]')
        self.app._agent_turn = Mock(return_value=False)
        self.app._planner("пример")
        self.assertEqual(self.app._agent_turn.call_count, 1)

    def test_empty_reply_is_not_success(self):
        self.api.return_value = response()
        self.assertFalse(self.app._agent_turn("пример"))

    def test_image_only_keeps_system_message(self):
        self.app.pending_images = [("пример.jpg", "data:image/jpeg;base64,AA==")]
        self.api.return_value = response(text="ответ")
        self.app._agent_turn("")
        sent = self.api.call_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user"])

    def test_group_tool_results_before_image(self):
        sent = []

        def reply(**kw):
            sent.append(deepcopy(kw["messages"]))
            return response("take_screenshot", "get_time") if len(sent) == 1 else response(text="ок")

        self.api.side_effect = reply
        self.app._agent_turn("пример")
        batch = sent[1]
        start = next(i for i, m in enumerate(batch) if m.get("tool_calls"))
        tool_results = batch[start + 1 : start + 3]
        ids = [m.get("tool_call_id") for m in tool_results]
        self.assertEqual(ids, ["call-0", "call-1"])
        self.assertEqual([m["role"] for m in tool_results], ["tool", "tool"])
        self.assertTrue(any("image_url" in str(m["content"]) for m in batch[start + 3 :]))

    def test_bad_session_file_survives_close(self):
        damaged = b'{"version": 2, "sessions": ['
        pc.CFG_PATH.write_bytes(damaged)
        self.app._load()
        self.app._sess()
        self.app.root = Mock()
        self.app._on_close()
        self.assertTrue(any(f.read_bytes() == damaged for f in pc.CFG_PATH.parent.iterdir()
                            if f.is_file()), "Нет исходного файла или сохранённой копии")

    def pull_notes(self, lines):
        dialog = pc.OllamaDialog.__new__(pc.OllamaDialog)
        dialog._busy = False
        dialog.pull_name, dialog.host, dialog._note, dialog.check = Mock(), Mock(), Mock(), Mock()
        dialog.pull_name.get.return_value = "тест"
        dialog.host.get.return_value = "http://localhost:11434"
        dialog._post = lambda fn, *args: fn(*args)
        data = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
        pc.urlreq.urlopen.return_value = io.BytesIO(data)
        with patch.object(pc, "threading", NS(Thread=lambda target, daemon: NS(start=target))):
            dialog.pull()
        return [c.args for c in dialog._note.call_args_list]

    def test_pull_success(self):
        notes = self.pull_notes([{"status": "success"}])
        self.assertTrue(any(pc.OK_CLR in note for note in notes))

    def test_pull_stream_error(self):
        notes = self.pull_notes([{"status": "downloading"}, {"error": "тест"}])
        self.assertFalse(any(pc.OK_CLR in note for note in notes))
        self.assertTrue(any(pc.FAIL_CLR in note for note in notes))

    def test_pull_early_eof(self):
        notes = self.pull_notes([{"status": "downloading"}])
        self.assertFalse(any(pc.OK_CLR in note for note in notes))

    def test_registry(self):
        # Реальный реестр проверяем отдельно от подмен обработчиков.
        original = load_agent()
        self.assertFalse(original.tools_sanity())
        self.assertEqual(len(original.TOOLS), len(original.TOOL_IMPL))


if __name__ == "__main__":
    unittest.main()
