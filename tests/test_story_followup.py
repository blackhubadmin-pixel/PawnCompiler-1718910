import unittest

from story_followup import StoryFollowup


class FakeAPI:
    def __init__(self):
        self.dialog = self.rewards = None
        self.actions = []

    def show(self, title, button, info="", *, style=0):
        self.dialog = {
            "dialog_id": 1,
            "dialog_style": style,
            "dialog_title": title,
            "dialog_button1": button,
            "dialog_info": info,
            "updated_at": len(self.actions),
        }

    def GetDialog(self):
        return self.dialog

    def sendchat(self, command):
        self.actions.append(command)

    def SendDialogResponse(self, **answer):
        self.actions.append(answer)
        self.dialog = None
        return True

    def get_rewards(self):
        return self.rewards

    def take_reward(self, *, reward_id):
        self.actions.append(("reward", reward_id))
        return True

    def close_reward(self):
        self.actions.append("close rewards")
        return True

    def send_npc_dialog_response(self, key):
        self.actions.append(("npc", key))


class StoryFollowupTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.flow = StoryFollowup(100)
        self.now = self.flow.wait_until

    def tick(self, *, ready=True, frozen=False):
        self.flow.tick(self.api, self.now, ready=ready, frozen=frozen)
        self.now += 0.1

    def show_rewards(self, *items):
        self.api.rewards = [{"id": key, "name": label} for key, label in items]
        self.flow.observe("reward", self.api.rewards)

    def test_promo_reward_and_quests_in_order(self):
        self.assertTrue(105 <= self.now <= 107)
        self.flow.tick(self.api, 104.9, ready=True, frozen=False)
        self.tick(ready=False)
        self.assertEqual(self.api.actions, [])

        self.tick()
        self.api.show("Промокоды", "Выбрать", "Действие\tОписание\nДругой пункт\n{AAAAAA}Активировать промокод", style=5)
        self.tick()
        self.api.show("Введите промокод", "Активировать", style=1)
        self.tick()
        self.tick()
        self.assertEqual(self.api.actions, ["/promo", {"r": 1, "l": 1}, {"r": 1, "i": "Моня"}, "/reward"])

        self.show_rewards((10, "Скин"), (20, "Аксессуар"), (30, "EXP"))
        self.tick()
        self.tick()
        self.assertEqual(self.api.actions.count(("reward", 10)), 1)
        self.show_rewards((20, "Аксессуар"), (30, "EXP"))
        self.tick()
        self.show_rewards((30, "EXP"))
        self.tick()
        self.assertEqual(self.api.actions[-3:], [("reward", 10), ("reward", 20), "close rewards"])

        for quest in ("Приобрести скин", "Шоппинг", "Банковские услуги"):
            self.tick()
            self.assertEqual(self.api.actions[-1], "/quest")
            self.api.show("Задания", "Выбрать", f"Другое задание\n{quest}", style=2)
            self.tick()
            self.api.show(quest, "Выполнить")
            self.tick()
            if quest == "Банковские услуги":
                break
            self.flow.observe("notice", "Задание «Другая задача» выполнено")
            self.tick()
            self.assertEqual(self.flow.stage, "quest_confirm")
            self.flow.observe("notice", f"Задание «{quest}» выполнено")
            self.tick()

        self.flow.observe("npc", [{"key": 15, "text": "Переместиться"}, {"key": 77, "text": "Далее"}])
        self.tick()
        self.flow.observe("npc", [{"key": 78, "text": "Хорошо"}])
        self.tick()
        self.assertEqual(self.api.actions[-2:], [("npc", 77), ("npc", 78)])
        self.assertEqual(self.flow.stage, "bank_route")
        self.tick()
        self.assertEqual(self.api.actions[-1], ("npc", 78))

    def test_unrelated_dialog_and_server_timeout(self):
        self.tick()
        self.api.show("Прочее", "Принять", "Доступно другое действие")
        self.tick()
        self.now += 21
        self.tick()
        self.tick()
        self.assertEqual(self.api.actions, ["/promo"])
        self.assertEqual(self.flow.stage, "paused")

    def test_duplicate_promo_entries_do_not_claim_ambiguous_rewards(self):
        self.flow.stage = "promo_rewards"
        self.show_rewards((10, "Скин"), (11, "Скин"))
        self.tick()
        self.assertEqual(self.api.actions, [])


if __name__ == "__main__":
    unittest.main()
