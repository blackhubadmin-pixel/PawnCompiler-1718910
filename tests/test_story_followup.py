import math
import unittest
from unittest.mock import patch

from story_followup import CASES, COMPLETION, NPC_DIALOG, NOTIFY, QUEST_TASK, REWARD, StoryFollowup
from story_followup_route import HELPER, PARKING, SCOOTER_BAY, FollowupRoute, tracks


class FakeAPI:
    def __init__(self):
        self.dialog = self.target = None
        self.actions = []
        self.vehicles = {}
        self.vehicle = None
        self.position = HELPER
        self.interior = 0
        self.session = self

    def show(self, title, button, info="", *, style=0):
        self.dialog = {
            "dialog_id": 0, "dialog_style": style, "dialog_title": title,
            "dialog_button1": button, "dialog_info": info, "updated_at": len(self.actions),
        }

    def GetDialog(self):
        # The pinned engine can retain the previous server dialog until another arrives.
        return self.dialog

    def sendchat(self, command):
        self.actions.append(command)

    def SendDialogResponse(self, **answer):
        self.actions.append(answer)
        return True

    def send_json(self, interface, data, *, packet_name=None):
        self.actions.append((interface, data))
        return True

    def close_reward(self):
        return self.send_json(REWARD, {"c": 1})

    def CaseOpen(self, case_id, *, skip_animation):
        self.actions.append(("open case", case_id, skip_animation))
        return True

    def CaseCollectReward(self, prizes):
        self.actions.append(("collect prizes", prizes))
        return True

    def send_npc_dialog_response(self, key):
        self.actions.append(("npc", key))

    def getallvehicles(self):
        return self.vehicles

    def getvehicle(self, key):
        return self.vehicles.get(key)

    def getbotvehicle(self):
        return {"vehicle_id": self.vehicle, "seat_id": 0}

    def getbotsyncstate(self):
        return "vehicle" if self.vehicle else "onfoot"

    def getbotinterior(self):
        return self.interior

    def getbotposition(self):
        return self.position

    def getbottargetposition(self):
        return self.target

    def MoveToCoord(self, *goal, **options):
        self.actions.append(("move", goal, options["mode"]))
        self.position = goal
        return len(self.actions)

    def StopMoveToCoord(self, *, movement_id):
        self.target = None

    def setbotvehicle(self, key, **options):
        self.actions.append(("board", key))
        self.vehicle = key or None
        return True

    def SendPickup(self, key):
        self.actions.append(("pickup", key))

    def pickup_interact(self, key):
        self.actions.append(("interact", key))


class StoryFollowupTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.flow = StoryFollowup(100)
        self.now = self.flow.wait_until
        self.icons = {8: {"type": 85, "style": 0, "position": HELPER}}

    def tick(self, *, ready=True, frozen=False):
        self.flow.tick(self.api, self.now, ready=ready, frozen=frozen, icons=self.icons)
        self.now += .4

    def event(self, interface, **value):
        self.flow.observe(interface, value)
        self.tick()

    def dialog(self, title, button, info="", *, style=0):
        self.api.show(title, button, info, style=style)
        self.tick()

    def reward(self, rid, *, confirm=1):
        for step in (2, confirm):
            self.event(REWARD, t=4, id=rid, s=step)

    def select_quest(self, name):
        self.tick()
        self.assertEqual(self.api.actions[-1], "/quest")
        self.dialog("BLACK RUSSIA | Квесты", "Выбрать",
                    "Наименование\tДоступность\n1. " + name + "\tДоступно", style=5)

    def completion(self):
        self.event(COMPLETION, o=1, h="Задание выполнено")

    def cases(self, available):
        self.event(CASES, o=1, t=1, cc=[{"id": 2, "cot": available}])
        if available:
            self.event(CASES, t=1)
        for remaining in range(available, 0, -1):
            self.assertEqual(self.api.actions[-1], ("open case", 2, True))
            self.event(CASES, t=2, pr=[22])
            self.assertEqual(self.api.actions[-1], ("collect prizes", [22]))
            self.event(CASES, t=3, cc=[{"id": 2, "cot": remaining - 1}])
        self.assertEqual(self.api.actions[-1], (CASES, {"t": 6}))

    def test_promo_and_real_quest_completions(self):
        self.assertTrue(105 <= self.now <= 107)
        self.flow.tick(self.api, 104.9, ready=True, frozen=False)
        self.tick(ready=False)
        self.assertEqual(self.api.actions, [])
        self.tick()
        self.dialog("Промокод", "Далее", "{E0584B}#1 {FFFFFF}Активировать промокод\tнажмите", style=4)
        self.dialog("Промокод", "Ввести", "Введите промокод", style=1)
        self.assertEqual(self.api.actions[-1], {"r": 1, "l": 0, "i": "Моня"})
        self.dialog("Активация промокода", "Хорошо", "Вы успешно активировали промокод Моня.")
        self.tick()
        self.assertEqual(self.api.actions[-1], "/reward")
        self.event(REWARD, o=1, pr=[
            {"id": 101, "n": "Голова ОКАК на 12 ч.", "td": 11},
            {"id": 102, "n": "Временная одежда на 12 ч.", "td": 11},
            {"id": 103, "n": "VIP-Gold на 1 дн.", "td": 9},
        ])
        self.assertEqual(self.api.actions[-1], (REWARD, {"t": 4, "id": 101, "s": 2}))
        self.event(REWARD, t=4, id=999, s=2)
        self.assertEqual(self.api.actions.count((REWARD, {"t": 4, "id": 101, "s": 2})), 1)
        self.reward(101)
        self.tick()
        self.reward(102)
        self.tick()
        for name in ("Покупка скина", "Шоппинг"):
            self.select_quest(name)
            self.completion()
        self.select_quest("Банковские услуги")
        self.event(NPC_DIALOG, n="Помощник", o=1, b=[{"bk": 11, "bn": "Далее"}])
        self.event(NPC_DIALOG, n="Помощник", t=1, b=[{"bk": 13, "bn": "Хорошо"}])
        self.assertEqual(self.api.actions[-2:], [("npc", 11), ("npc", 13)])
        self.assertEqual(self.flow.stage, "parking")

    def test_bank_trip_reuses_the_same_scooter(self):
        self.flow._enter("parking", self.now, "парковка")
        with patch.object(self.flow.route, "follow", return_value=True), \
             patch.object(self.flow.route, "pickup", return_value=17), \
             patch("story_followup.sync_standing", return_value=True):
            self.event(QUEST_TASK, mq="Открыть счёт в банке")
            self.dialog("Управление транспортом", "Выбрать", "##\tНазв.\tНомер\tДействие\n1.\tСкутер\t--\tАрендовать", style=5)
            self.dialog("Аренда", "Да", "Арендовать Скутер за 100 рублей?")
            self.api.vehicles[19] = dict(zip(("x", "y", "z"), SCOOTER_BAY), model_id=462)
            self.api.vehicle = 19
            self.tick()
            self.tick()
            self.tick()
            self.assertEqual(self.api.actions[-1], ("pickup", 17))
            self.api.interior = 1
            self.tick()
            self.tick()
            self.assertEqual(self.api.actions[-1], "/bank")
            self.dialog("Банк", "Выбрать", "Мои счета\nОткрыть новый счет", style=2)
            self.dialog("Создание счета", "Далее", style=1)
            self.assertEqual(self.api.actions[-1], {"r": 1, "l": 0, "i": "123123"})
            self.event(QUEST_TASK, mq="Вернуться к Помощнику")
            self.dialog("Счет создан", "Готово", "Счет с названием 123123")
            self.dialog("Банк", "Выбрать", "Мои счета", style=2)
            self.tick()
            self.api.interior = 0
            self.api.position = SCOOTER_BAY
            self.tick()
            self.tick()
            self.assertEqual(self.api.actions[-1], ("board", 19))
            self.tick()
            self.tick()
            self.tick()
            self.assertEqual(self.api.actions[-1], ("interact", 18))
            self.completion()
            self.tick()
            self.assertEqual(self.api.actions[-1], "/reward")

    def test_cases_car_quest_and_two_sales_with_pause(self):
        self.flow._enter("rewards", self.now, "награды")
        self.flow.reward_mode = "npc"
        self.event(REWARD, o=1, pr=[{"id": 105, "n": "КЕЙС БОМЖА (x1)", "td": 4}])
        self.reward(105)
        self.tick()
        self.cases(2)
        self.event(REWARD, o=1, pr=[{"id": 106, "n": "АЗ 2170", "td": 5, "el": 529}])
        self.reward(106)
        self.select_quest("Приобрести первый автомобиль")
        self.completion()
        self.tick()
        self.assertEqual(self.api.actions[-1], "/reward")
        self.event(REWARD, o=1, pr=[{"id": 107, "n": "4 EXP"}, {"id": 108, "n": "20000 рублей"}])
        self.reward(107)
        self.tick()
        self.reward(108)
        self.tick()
        self.cases(1)
        self.event(REWARD, o=1, pr=[{"id": 109, "n": "АЗ 21099", "td": 5, "el": 28670}])
        self.reward(109, confirm=-1)
        self.assertEqual(self.flow.sale_car, ("АЗ 2170", 529))

        with patch.object(self.flow.route, "follow", return_value=True), patch.object(self.flow.route, "pickup", return_value=21):
            self.sell("АЗ 2170", 529, 22)
            self.tick()
            self.event(REWARD, o=1, pr=[{"id": 109, "n": "АЗ 21099", "td": 5, "el": 28670}])
            start = self.now
            self.reward(109)
            self.assertTrue(15 <= self.flow.wait_until - (start + .4) <= 20)
            previous = len(self.api.actions)
            self.tick()
            self.assertEqual(len(self.api.actions), previous)
            self.now = self.flow.wait_until + .1
            self.api.vehicle = None
            self.sell("АЗ 21099", 28670, 23)
        self.assertEqual(self.flow.stage, "done")
        self.assertEqual(self.api.actions.count("/sellcar"), 2)

    def sell(self, name, model, key):
        self.tick()
        self.dialog("Управление транспортом", "Выбрать", f"##\tНомер\tДействие\n2.\t{name} (D: 10)\t--\tДоставить ТС", style=5)
        self.dialog("Система управления транспортом", "Выбрать", "1. Отметить транспорт на GPS (300 руб)\n2. Загрузить транспорт на этой парковке (3000 рублей)", style=2)
        self.api.vehicles[key] = dict(zip(("x", "y", "z"), PARKING), model_id=model)
        self.api.vehicle = key
        self.tick()
        self.assertEqual(self.api.actions[-1], "/sellcar")
        self.dialog("Продажа транспорта", "Да", f"Транспортное средство: {name} (№40)\nСтоимость продажи: 75000\nВы уверены?")
        self.event(NOTIFY, i="Вы получили 75000 рублей")

    def test_unrelated_dialog_times_out_without_answer(self):
        self.tick()
        self.dialog("Прочее", "Принять", "Доступно другое действие")
        self.now += 21
        self.tick()
        self.assertEqual(self.api.actions, ["/promo"])
        self.assertEqual(self.flow.stage, "paused")

    def test_recorded_vehicle_tracks_reach_both_ends(self):
        self.api.vehicle = 19
        route = FollowupRoute()
        self.api.position = tracks()["bank_drive"][0]
        for leg in ("bank_drive", "return_drive"):
            for _ in range(len(tracks()[leg]) + 3):
                if route.follow(self.api, leg, self.now, vehicle=True):
                    break
                self.now += .1
            else:
                self.fail(f"Route {leg} did not finish")
            self.assertLess(math.dist(self.api.position, tracks()[leg][-1]), 1.1)


if __name__ == "__main__":
    unittest.main()
