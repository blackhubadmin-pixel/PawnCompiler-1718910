import unittest
from unittest.mock import patch

from promo import CODE, PromoRun


class Game:
    def __init__(self):
        self.dialog = None
        self.dialog_stamp = 0
        self.actions = []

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

    def send_json(self, interface, data):
        self.actions.append((interface, data))
        return True


class PromoTest(unittest.TestCase):
    def setUp(self):
        self.run = PromoRun()
        self.api = Game()
        self.run.start("0123456789abcdef")

    def tick(self, spawned=True):
        self.run.tick(self.api, spawned=spawned)

    def ui(self, interface, **data):
        self.run.on_ui(interface, data)
        self.tick()

    def activate_promo(self):
        self.tick(spawned=False)
        self.assertEqual(self.api.actions, [])
        self.tick()
        self.assertEqual(self.api.actions, ["/promo"])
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

    def test_ignores_a_stale_dialog_and_uses_the_captured_promo_row(self):
        self.api.show(4, "{FF0000}Промокод", "#1 Активировать промокод")
        self.tick()
        self.tick()
        self.assertEqual(self.api.actions, ["/promo"])
        self.api.show(4, "{FF0000}Промокод", "#1 {FFFFFF}Активировать промокод\tнажмите")
        self.tick()
        self.assertEqual(self.api.actions[-1], ("dialog", 1, 0, "#1 Активировать промокод"))

    def test_opens_and_collects_the_captured_promo_case(self):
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

    def test_waits_for_a_promo_confirmation_before_opening_rewards(self):
        self.tick()
        self.api.show(4, "Промокод", "#1 Активировать промокод")
        self.tick()
        self.api.show(1, "Промокод", "Введите промокод для того чтобы получить приз:")
        self.tick()
        with patch("promo.time.monotonic", return_value=self.run.deadline + 1):
            self.tick()
        self.assertNotIn("/reward", self.api.actions)
        self.assertEqual(self.run.snapshot["step"], "promo_confirm")
        self.assertEqual(self.run.snapshot["status"], "error")

    def test_does_not_collect_unrelated_case_or_accessories(self):
        self.activate_promo()
        self.ui(74, pr=[{"id": 789, "el": 1156, "td": 11, "st": 1},
                        {"id": 553, "el": 44, "td": 4, "st": 1}])
        self.assertEqual(self.run.snapshot["status"], "error")
        self.assertEqual(self.api.actions[-1], "/reward")
