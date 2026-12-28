import unittest
from unittest.mock import patch

from promo import CODE, PromoRun
from rakbot import is_tutorial_confirmation


class Game:
    def __init__(self, promo):
        self.promo = promo
        self.dialog = None
        self.dialog_stamp = 0
        self.actions = []
        self.session = self

    def show(self, style, title, info, yes="", no=""):
        self.dialog_stamp += 1
        self.dialog = {
            "dialog_id": 0, "dialog_style": style, "updated_at": self.dialog_stamp,
            "dialog_title": title, "dialog_info": info, "dialog_button1": yes, "dialog_button2": no,
        }

    def GetDialog(self):
        return self.dialog

    def sendchat(self, message):
        self.actions.append(message)

    def SendDialogResponse(self, *, r, l, i):
        self.actions.append(("dialog", r, l, i))
        return True

    def send_rpc_spawn(self):
        self.actions.append("spawn")
        self.promo.training.spawn_sent()

    def send_json(self, interface, data):
        self.actions.append((interface, data))
        return True


class PromoTest(unittest.TestCase):
    def setUp(self):
        self.run = PromoRun()
        self.api = Game(self.run)
        self.run.start("0123456789abcdef")

    def tick(self, spawned=True):
        self.run.training.tick(self.api)
        self.run.tick(self.api, spawned=spawned, is_tutorial_confirmation=is_tutorial_confirmation)

    def ui(self, interface, **data):
        self.run.on_ui(interface, data)
        self.tick()

    def enter_promo(self):
        self.tick(spawned=False)
        self.assertEqual(self.api.actions, [])
        self.tick()
        self.assertEqual(self.api.actions, ["/stopq"])
        self.api.show(0, "Прекратить обучение?", "Вы хотите прекратить обучение?",
                      "Прекратить", "Вернуться в обучение")
        self.tick()
        self.assertEqual(self.api.actions[-1], ("dialog", 1, -1, ""))
        self.run.training.quest_update({"t": 4})
        self.tick()
        self.assertNotIn("/promo", self.api.actions)
        self.run.training.grant()
        self.tick()
        self.assertEqual(self.api.actions[-1], "spawn")
        self.assertNotIn("/promo", self.api.actions)
        self.run.training.quest_update({"t": 4})
        self.tick()
        self.assertEqual(self.api.actions[-1], "/promo")

    def activate_promo(self):
        self.enter_promo()
        self.api.show(4, "{FF0000}Промокод", "#1 {FFFFFF}Активировать промокод\tнажмите")
        self.tick()
        self.api.show(1, "Промокод", "Введите промокод для того чтобы получить приз:")
        self.tick()
        self.assertEqual(self.api.actions[-1], ("dialog", 1, 0, CODE))
        self.api.show(0, "BLACK RUSSIA | Активация промокода",
                      "Вы успешно активировали промокод {FFFF00}#NGRSK.")
        self.tick()
        self.assertEqual(self.api.actions[-2:], [("dialog", 1, 0, ""), "/reward"])

    def claim_case(self):
        self.activate_promo()
        self.ui(74, o=1, pr=[{"id": 789, "el": 1156, "td": 11, "st": 1},
                             {"id": 712, "el": 43, "td": 4, "st": 1}])
        self.assertEqual(self.api.actions[-1], (74, {"id": 712, "s": 2, "t": 4}))
        self.ui(74, id=999, s=2, t=4)
        self.assertEqual(self.run.step, "reward_preview")
        self.ui(74, id=712, s=2, t=4)
        self.assertEqual(self.api.actions[-1], (74, {"id": 712, "s": 1, "t": 4}))
        self.ui(74, id=712, s=1, t=4)
        self.assertEqual(self.api.actions[-1], (74, {"t": 3}))

    def test_reuses_an_already_confirmed_automatic_skip(self):
        self.run.training.choose_stop(self.api)
        self.run.training.grant()
        self.run.training.tick(self.api)
        self.run.training.quest_update({"t": 4})
        self.api.actions.clear()
        self.tick()
        self.assertEqual(self.api.actions, ["/promo"])

    def test_waits_for_an_automatic_skip_already_in_progress(self):
        self.run.training.choose_stop(self.api)
        self.api.actions.clear()
        self.tick()
        self.assertEqual(self.run.step, "tutorial_spawn")
        self.assertEqual(self.api.actions, [])
        self.run.training.grant()
        self.tick()
        self.assertEqual(self.api.actions, ["spawn"])
        self.run.training.quest_update({"t": 4})
        self.tick()
        self.assertEqual(self.api.actions, ["spawn", "/promo"])

    def test_orders_training_skip_case_open_and_collect(self):
        self.claim_case()
        self.ui(73, o=1, t=1, cs=42, cc=[{"id": 43, "cot": 1}])
        self.assertEqual(self.api.actions[-1], (73, {"cs": 43, "t": 1}))
        self.ui(73, t=1, cb=[])
        self.assertEqual(self.api.actions[-1], (73, {"cs": 43, "t": 2, "type": 1}))
        self.ui(73, s=1, t=2, pr=[9])
        self.assertFalse(self.run.snapshot["collected"])
        self.assertEqual(self.api.actions[-1], (73, {"bt1": [9], "t": 3}))
        self.ui(73, s=1, t=3)
        self.ui(127, o=1)
        self.assertFalse(self.run.active)
        self.assertEqual(self.api.actions[-2:], [(73, {"d": 1, "t": 4}), (127, {"c": 1})])
        self.assertEqual(self.run.snapshot["status"], "ok")
        self.assertEqual(self.run.snapshot["rewards"],
                         [{"award_id": 9, "name": "ИГРУШКА КОСМОНАВТ X5", "count": 5}])

    def test_does_not_open_a_paid_case(self):
        self.claim_case()
        self.ui(73, o=1, t=1, cc=[{"id": 43, "cot": 0}])
        self.assertEqual(self.run.snapshot["status"], "error")
        self.assertEqual(self.api.actions[-1], (74, {"t": 3}))

    def test_no_promo_if_stopq_never_confirms(self):
        self.tick()
        with patch("promo.time.monotonic", return_value=self.run.deadline + 1):
            self.tick()
        self.assertEqual(self.api.actions, ["/stopq"])
        self.assertEqual(self.run.snapshot["step"], "tutorial_dialog")
        self.assertEqual(self.run.snapshot["status"], "error")

    def test_does_not_collect_unrelated_case_or_accessories(self):
        self.activate_promo()
        self.ui(74, pr=[{"id": 789, "el": 1156, "td": 11, "st": 1},
                        {"id": 553, "el": 44, "td": 4, "st": 1}])
        self.assertEqual(self.run.snapshot["status"], "error")
        self.assertEqual(self.api.actions[-1], "/reward")

    def test_cancels_the_quest_using_the_observed_menu(self):
        self.tick()
        self.api.show(2, "Управление заданием",
                      "1. Перезапустить задание с конт. точки\n2. {E0584B}Прекратить прохождение")
        self.tick()
        self.assertEqual(self.api.actions[-1], ("dialog", 1, 1, "2. Прекратить прохождение"))
        self.assertNotIn("/promo", self.api.actions)
