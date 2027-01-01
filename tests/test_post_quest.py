import unittest
from unittest.mock import Mock, patch
from bank_route import RETURN_ROUTE, ROUTE, BANK, RENT, HELPER
from br_quest import QuestChain, prologue_complete
from quest_navigation import BANKS, EXIT, INTERIOR, HELPERS


class QuestTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        clock = patch("time.monotonic", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.api = Mock()
        self.api.session.connected = self.api.session.sync.enabled = True
        self.api.getbotinterior.return_value = 0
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

    def test_scooter_bank(self):
        self.api.getbotposition.return_value = HELPER
        self.tick()
        self.tick(1, (10, {"c":"Квесты", "s":"1. Банковские услуги"}))
        self.tick(1, (39, {"o":1,"mq":"Открыть счёт в банке"}))
        self.tick(2, (63, {"n":"Помощник","b":[{"bn":"Отказаться","bk":0},{"bn":"Далее","bk":7}]}))
        self.tick()
        self.q.send_ui_now.assert_called_with(63, {"bk":7})
        self.q.send_rpc.assert_called_once_with(413,bytes([18,0,0,0]))
        self.q.send_command.assert_not_called()
        self.tick(1,(63,{"n":"Помощник","b":[{"bn":"Хорошо","bk":5}]}))
        self.tick()
        self.q.send_ui_now.assert_called_with(63, {"bk":5})
        self.api.getbotposition.return_value = RENT
        self.api.getallpickups.return_value = {2055:dict(zip(("x","y","z","model_id"),(*RENT,19131)))}
        self.tick()
        self.api.SendPickup.assert_called_with(2055)
        self.tick(1,(10,{"c":"Управление транспортом","s":"1.\tСкутер\t[------]\tАрендовать"}))
        self.tick()
        self.q.send_ui_now.assert_called_with(10,{"r":1,"i":"1.","l":0})
        self.tick(1,(10,{"c":"Аренда","s":"Арендовать Скутер за 100 рублей?"}))
        self.tick()
        self.api.getbotsyncstate.return_value = "vehicle"
        self.api.getbotvehicle.return_value = dict(vehicle_id=123,seat_id=0)
        self.api.getvehicle.return_value = dict(model_id=462)
        self.api.getbotposition.return_value = ROUTE[0]
        self.tick()
        self.tick(3)
        for point in ROUTE[1:]:
            self.assertEqual(self.api.MoveToCoord.call_args.args,point)
            self.api.getbotposition.return_value = point
            self.tick()
        self.api.setbotvehicle.assert_called_once_with(0)
        self.api.getbotsyncstate.return_value = "onfoot"
        self.tick()
        self.api.getbotposition.return_value = BANK
        self.tick()
        self.api.SendPickup.assert_called_with(47)
        self.q.send_rpc.reset_mock()
        self.api.session.sync.send_player_sync.reset_mock()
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
        self.api.getbotposition.return_value = (2893.08,2481.4,1051.05)
        self.tick()
        self.api.SendPickup.assert_called_with(64)
        self.api.getbotposition.return_value = RETURN_ROUTE[0]
        self.api.getvehicle.return_value = dict(vehicle_id=123,model_id=462,
                                               **dict(zip("xyz",RETURN_ROUTE[0])))
        self.tick(4)
        self.tick()
        self.api.setbotvehicle.assert_called_with(123,seat_id=0)
        self.api.getbotsyncstate.return_value = "vehicle"
        self.tick()
        for point in RETURN_ROUTE[1:]:
            self.assertEqual(self.api.MoveToCoord.call_args.args,point)
            self.assertEqual(self.api.MoveToCoord.call_args.kwargs["accel_time"],0)
            self.api.getbotposition.return_value = point
            self.tick()
        self.api.setbotvehicle.assert_called_with(0)
        self.api.getbotsyncstate.return_value = "onfoot"
        self.tick()
        self.api.getbotposition.return_value = HELPERS[0]
        self.tick(2)
        self.api.session.sync.send_player_sync.assert_called_once()
        self.q.send_rpc.assert_not_called()
        self.tick(1.6)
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

    def test_promo_and_instant_quests(self):
        self.q.advance()
        self.tick(2)
        self.q.send_command.assert_called_with("/promo")
        for title, info in (("Промокод","#1 Активировать промокод"),
                            ("Промокод","Введите промокод для того чтобы получить приз:"),
                            ("Активация промокода","Вы успешно активировали промокод Моня.")):
            self.tick(1,(10,dict(c=title,s=info)))
            self.tick(2)
        self.q.send_command.assert_called_with("/reward")
        self.tick(1,(74,{"pr":[dict(id=i,n=n,st=1) for i,n in enumerate(
            ("Кейс","Голова ОКАК на 12 ч.","Временная одежда на 12 ч."))]}))
        for i in [1,2]:
            self.tick()
            self.q.send_ui_now.assert_called_with(74,dict(t=4,s=2,id=i))
            self.tick(1,(74,dict(t=4,s=2,id=i)))
            self.tick()
            self.q.send_ui_now.assert_called_with(74,dict(t=4,s=1,id=i))
            self.tick(1,(74,dict(t=4,s=1,id=i)))
        for name in ("1. Покупка скина","5. Шоппинг"):
            self.tick(2)
            self.q.send_command.assert_called_with("/quest")
            self.tick(1,(10,dict(c="Квесты",s=name)))
            self.tick()
            self.tick(1,(31,dict(o=1,h="Задание выполнено")))
        self.assertFalse(self.q.finished)
        self.tick(2)
        self.q.send_command.assert_called_with("/reward")
        names = ["6000 рублей","3 EXP","КЕЙС БОМЖА (x1)","10000 рублей","3 EXP",
                 "КЕЙС БОМЖА (x1)","12000 рублей","4 EXP","КЕЙС БОМЖА (x1)",
                 "1000000 рублей","6000 рублей","АВТО-КЕЙС A-S CLASS 24Ч (x1)"]
        self.tick(1,(74,{"pr":[dict(id=i,n=n,st=1) for i,n in enumerate(names)]}))
        for i in range(9):
            self.tick()
            self.q.send_ui_now.assert_called_with(74,dict(t=4,s=2,id=i))
            self.tick(.1,(74,dict(t=4,s=2,id=i)))
            self.tick()
            self.q.send_ui_now.assert_called_with(74,dict(t=4,s=1,id=i))
            self.tick(.1,(74,dict(t=4,s=1,id=i)))
            self.tick()
        self.assertEqual(self.q.rewards.claimed,set(range(9)))
        self.assertTrue(self.q.finished)
        self.api.MoveToCoord.assert_not_called()

    def test_log_separates_server_and_local_step(self):
        from story_log import quest_header, format_story_log
        from bank_route import Scooter
        self.assertEqual(self.q.stage()[0],31)
        self.q.scooter = Scooter()
        self.q.scooter.state = "drive"
        number, name = self.q.stage()
        self.assertEqual(number,38)
        d = dict(quest_stage=number,quest_stage_name=name,server_goal="Открыть счёт в банке",
                 story_action_status="Скутер · путь в банк 12/72",post_quest="running")
        for text in (quest_header(d),format_story_log(1,{"online":True},d,True)):
            self.assertIn("38/48",text)
            self.assertIn("Сервер · Открыть счёт в банке",text)
            self.assertIn("12/72",text)
        d.update(server_goal=None,server_goal_state="цель скрыта сервером")
        self.assertIn("Сервер · цель скрыта сервером",quest_header(d))
        self.q.finished=True
        self.assertEqual(self.q.stage()[0],48)

    def test_return_never_takes_other_vehicle(self):
        from bank_route import Scooter
        ride = Scooter()
        ride.vehicle, ride.state = 123, "exit"
        self.api.getvehicle.return_value = dict(vehicle_id=456,model_id=462,
                                               **dict(zip("xyz",RETURN_ROUTE[0])))
        ride.return_trip(self.q,self.api,self.now)
        ride.return_trip(self.q,self.api,self.now+16)
        self.api.setbotvehicle.assert_not_called()
        self.assertEqual(ride.state,"done")

    def test_reward_duplicate_ack(self):
        self.q.remaining = ["shop"]
        self.q.advance()
        self.tick(2)
        self.tick(1,(74,{"pr":[dict(id=12,n="6000 рублей",st=1)]}))
        self.tick()
        self.tick(1,(74,dict(t=4,s=2,id=12)),(74,dict(t=4,s=2,id=12)))
        self.tick()
        self.tick(1,(74,dict(t=4,s=1,id=12)),(74,dict(t=4,s=1,id=12)))
        self.tick()
        self.assertEqual(self.q.rewards.claimed,{12})
        self.assertEqual(self.q.rewards.limits["6000 рублей"],0)
        self.assertTrue(self.q.finished)
