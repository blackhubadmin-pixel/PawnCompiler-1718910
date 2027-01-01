import unittest
from unittest.mock import Mock, patch
from br_quest import QuestChain, prologue_complete
from quest_navigation import BANKS, EXIT, INTERIOR, HELPERS


class QuestTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        clock = patch("time.monotonic", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.api = Mock()
        self.api.getbotposition.return_value = HELPERS[0]
        self.api.getbotsyncstate.return_value = "onfoot"
        self.api.getbottargetposition.return_value = None
        self.api.getallpickups.return_value = {}
        self.api.getalltextdraws.return_value = {}
        self.q = QuestChain(Mock(), Mock(), Mock(), Mock())

    def tick(self, dt=1, *events):
        self.now += dt
        for event in events:
            self.q.inbox.put(event)
        self.q.tick(self.api, False)

    def test_notice(self):
        for text in ("Пролог пройден!", "Вы успешно завершили пролог!",
                     "Ты успешно завершил стартовое обучение", "Прохождение пролога завершено"):
            self.assertTrue(prologue_complete(text), text)
        for text in ("Получено 20 000 ₽", "Пролог не завершён", "Прохождение пролога прекращено"):
            self.assertFalse(prologue_complete(text))

    def test_gps_bank(self):
        self.tick()
        self.tick(1, (10, {"c":"Квесты", "s":"1. Банковские услуги"}))
        self.tick(1, (39, {"o":1,"mq":"Открыть счёт в банке"}))
        self.tick()
        for branch in [5,3]:
            self.q.send_command.assert_called_with("/gps")
            self.tick(1,(10,{"c":"GPS","s":"2. Банки"}))
            self.tick(1,(10,{"c":"Банки","s":"5. Банк 5\n3. Банк 3"}))
            self.tick(1,("marker",BANKS[branch][0]))
            self.tick(3)
        self.assertEqual(self.q.nav.branch,3)
        self.api.getbotposition.return_value = BANKS[3][0]
        self.tick()
        self.api.SendPickup.assert_called_with(45)
        self.api.getbotposition.return_value = INTERIOR
        self.tick(4)
        self.tick(2)
        self.q.send_command.assert_called_with("/bank")
        self.tick(1,(10,{"c":"Банк","s":"Открыть новый счет"}))
        self.tick(1,(10,{"c":"Создание счета","s":""}))
        self.tick(1,(10,{"c":"Счет создан","s":"PIN-код от счета: 1234"}))
        self.assertEqual(self.q.bank_pin, "1234")
        self.tick(1,(39,{"o":1,"mq":"Вернуться к Помощнику"}),("marker",HELPERS[0]))
        self.tick()
        self.api.getbotposition.return_value = EXIT
        self.tick()
        self.api.SendPickup.assert_called_with(63)
        self.api.getbotposition.return_value = HELPERS[0]
        self.tick(4)
        self.tick(2)
        self.q.send_rpc.assert_called_once_with(413,bytes([18,0,0,0]))

    def test_store(self):
        self.q.remaining = ["shop"]
        self.tick()
        self.tick(1,(10,{"c":"Квесты","s":"3. Шоппинг"}))
        self.tick(1,(39,{"o":1,"mq":"Купить аксессуар в магазине аксессуаров"}))
        self.tick()
        self.tick(1,(10,{"c":"GPS","s":"1. Поиск ближайших мест"}))
        self.tick(1,(10,{"c":"Поиск ближайших мест","s":"2. Найти ближайший магазин аксессуаров"}))
        self.api.getallpickups.return_value = {959:dict(x=10,y=20,z=30,model_id=1318)}
        self.api.getbotposition.return_value = (10,20,30)
        self.tick(1,("marker",(10,20,30)))
        self.api.SendPickup.assert_called_with(959)
        self.api.getbotposition.return_value = (10,20,1002)
        self.tick(4,(112,{"o":1}))
        self.tick(2)
        self.api.SendPickup.assert_called_with(955)
        self.tick(1,(181,{"o":1}),(181,{"o":1}))
        self.tick(4)
        calls = [c.args[1]["cmd"] for c in self.q.send_ui_now.call_args_list if c.args[0]==181]
        self.assertEqual(calls,[1]*15+[2])

    def test_queue(self):
        import main
        status = {"story_reward":{"amount":20000},"tutorial":"completed","post_quest":"running"}
        entry = {}
        with patch.object(main, "read_status", return_value=status):
            self.assertFalse(main.story_account_completed(entry))
            status["post_quest"] = "completed"
            self.assertTrue(main.story_account_completed(entry))

    def test_partial_gps_and_stall(self):
        import main
        nav = self.q.nav
        nav.phase, nav.kind, nav.tries = "marker", "bank", 3
        nav.branches = [5, 3]
        nav.results = {5: (-2112.39, 2169.02, 57.71)}
        nav.tick(self.q, self.api, self.now)
        self.assertEqual((nav.phase, nav.branch), ("entry", 5))
        char = {"position":(-2113, 2157.77, 58.72), "target":nav.target}
        self.assertIn("10.0 м", self.q.progress_text(char, False, False))
        self.now += 31
        detail = self.q.progress_text(char, False, False)
        self.assertIn("Нет прогресса 31", detail)
        summary = main.tutorial_summary({"quest_detail":detail, "tutorial":"completed"}, True)
        self.assertIn("Банк №5", summary)
        self.assertNotIn("уведомление о награде", summary)
        char["position"] = (-2113, 2160, 58.72)
        self.assertNotIn("Нет прогресса", self.q.progress_text(char, False, False))
