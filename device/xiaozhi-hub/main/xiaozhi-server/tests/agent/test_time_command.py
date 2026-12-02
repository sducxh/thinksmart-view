from datetime import datetime
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.agent import time_command  # noqa: E402


class TimeCommandTests(unittest.TestCase):
    def test_time_query_variants(self):
        for text in (
            "现在几点", "现在几点了？", "请问当前时间", "告诉我现在什么时间",
            "现在是几点", "现在多少点", "报一下时间", "看一下现在的时间",
        ):
            self.assertTrue(time_command.is_time_query(text), text)
        for text in ("现在几号", "今天的天气", "现在的时间怎么设置", "几点睡觉", "电影几点开始"):
            self.assertFalse(time_command.is_time_query(text), text)

    def test_date_query_variants(self):
        for text in ("今天几号？", "今天星期几", "今天是周几", "当前日期", "今天几月几号"):
            self.assertTrue(time_command.is_date_query(text), text)
        self.assertFalse(time_command.is_date_query("明天几号"))

    def test_spoken_time_uses_supplied_clock(self):
        self.assertEqual(time_command.current_time_reply(datetime(2026, 12, 2, 2, 5)),
                         "现在是凌晨两点零五分")
        self.assertEqual(time_command.current_time_reply(datetime(2026, 12, 2, 12, 0)),
                         "现在是中午十二点整")
        self.assertEqual(time_command.current_time_reply(datetime(2026, 12, 2, 23, 47)),
                         "现在是晚上十一点四十七分")

    def test_date_reply_uses_supplied_clock(self):
        self.assertEqual(time_command.current_date_reply(datetime(2026, 12, 2, 2, 53)),
                         "今天是2026年12月2日，星期三")

    def test_hook_precedes_models_and_prompt_is_authoritative(self):
        handler = (ROOT / 'core/handle/intentHandler.py').read_text(encoding='utf-8')
        prompt = (ROOT / 'hub-base-prompt.txt').read_text(encoding='utf-8')
        history = (ROOT / 'core/agent/chat_history.py').read_text(encoding='utf-8')
        self.assertIn('await time_command.handle(conn, text)', handler)
        self.assertLess(handler.index('await time_command.handle(conn, text)'),
                        handler.index('if conn.intent_type == "function_call"'))
        self.assertIn('[Current time authority]', prompt)
        self.assertIn('不能写成“现在几点”', history)


if __name__ == '__main__':
    unittest.main(verbosity=2)
