"""Continue the Southern starter quests after Slava's confirmed payout."""

import math
import random
import re
from queue import Empty, SimpleQueue

from game_interaction import CONTEXT_INTERACTION, sync_standing
from story_actions import active_dialog, clean
from story_gps import point
from story_guard import skip_label
from story_followup_route import BANK_DOOR, BANK_EXIT, HELPER, PARKING, SCOOTER_BAY, FollowupRoute, driver, entity_position


PROMO = "Моня"
ACCOUNT_NAME = "123123"
QUESTS = (
    ("покупка скина", "приобрести скин"),
    ("шоппинг",),
    ("банковские услуги",),
    ("приобрести первый автомобиль",),
)
LIST_STYLES = (2, 4, 5)
NPC_DIALOG, QUEST_TASK, COMPLETION, NOTIFY, CASES, REWARD = 63, 39, 31, 13, 73, 74
CASE_ID, SCOOTER_MODEL = 2, 462
ROUTE_STAGES = {
    "parking", "scooter", "bank_drive", "bank_door", "bank_desk", "bank_exit", "same_scooter",
    "return_drive", "helper", "sale_parking", "sale_vehicle",
}
MENU_TITLE = "управление транспортом"


def menu_row(dialog, match):
    style = dialog.get("dialog_style")
    if style not in LIST_STYLES:
        return None
    rows = (dialog.get("dialog_info") or "").splitlines()[int(style == 5):]
    choices = []
    for index, row in enumerate(rows):
        columns = [clean(cell) for cell in row.split("\t")]
        columns[0] = re.sub(r"^#?\d+(?:[.)])?\s+", "", columns[0])
        if match(columns):
            choices.append(index)
    return choices[0] if len(choices) == 1 else None


def reward_kind(item):
    name = clean(item["name"])
    kind = item["raw"].get("td")
    if kind == 5 and type(item["raw"].get("el")) is int:
        return "car"
    if kind == 2 or re.fullmatch(r"[\d ]+ рублей", name):
        return "cash"
    if kind == 11:
        if "одежда" in name or "скин" in name:
            return "skin"
        if "голова окак" in name or "аксессуар" in name:
            return "accessory"
    if re.fullmatch(r"[\d ]+ exp", name):
        return "exp"
    if "кейс бомжа" in name:
        return "case"
    return None


class StoryFollowup:
    def __init__(self, now):
        self.events = SimpleQueue()
        self.route = FollowupRoute()
        self.wait_until = now + random.uniform(5, 7)
        self._enter("promo_open", self.wait_until, "пауза перед /promo")
        self.last_dialog = None
        self.quest_index = 0
        self.reward_mode = "promo"
        self.rewards = {}
        self.pending_reward = None
        self.claimed = set()
        self.case_count = 0
        self.case_pass = 0
        self.scooter = None
        self.vehicle_before = set()
        self.first_car = None
        self.sale_car = None
        self.sale_price = None
        self.selling_first_car = False
        self.sold = 0
        self.pickup_sent_at = 0
        self.task = ""

    def observe(self, interface, data):
        if self.stage not in ("paused", "done") and interface in (NPC_DIALOG, QUEST_TASK, COMPLETION, NOTIFY, CASES, REWARD):
            self.events.put((interface, data))

    def pause(self, status):
        self.stage = "paused"
        self.status = "После Дяди Славы · " + status

    def _enter(self, stage, now, status, seconds=20):
        self.stage = stage
        self.deadline = now + seconds
        self.status = "После Дяди Славы · " + status

    def _request(self, api, command, stage, now, status):
        if self._dialog(api):
            return
        self._enter(stage, now, status)
        if api.sendchat(command) is False:
            self.pause("не удалось отправить " + command)

    def _answer(self, api, dialog, now, stage, status, *, r=1, **reply):
        self.last_dialog = dict(dialog)
        self._enter(stage, now, status)
        if api.SendDialogResponse(r=r, **reply) is False:
            self.pause("не удалось ответить на диалог")

    def _dialog(self, api):
        dialog = api.GetDialog()
        if active_dialog(dialog) and dialog != self.last_dialog:
            return dialog
        return None

    def _ui(self, api, interface, data):
        packet_name = {
            (REWARD, 4): "interface_reward_take",
            (REWARD, 3): "interface_reward_take",
            (CASES, 1): "interface_case_open",
            (CASES, 6): "interface_case_menu_close",
        }.get((interface, data.get("t")), "interface_sync")
        if api.session.send_json(interface, data, packet_name=packet_name) is False:
            self.pause("игровой интерфейс отклонил действие")

    def _open_rewards(self, now, mode):
        self.reward_mode = mode
        self.rewards = {}
        self._enter("reward_open", now, "открываю /reward")

    def _finish_rewards(self, api, now):
        if self.reward_mode == "promo":
            self._enter("quest_open", now, "скин и аксессуар получены")
            api.close_reward()
        else:
            self._enter("cases_count", now, "жду список принадлежащих бомж-кейсов")
            self._ui(api, REWARD, {"t": 3})

    def _pick_reward(self, api, now):
        if self.pending_reward is not None:
            return
        mode = self.reward_mode
        allowed = {"promo": {"accessory", "skin"}, "npc": {"cash", "exp", "case"},
                   "quest": {"cash", "exp", "case"}, "first_car": {"car"}, "sale": {"car"}}[mode]
        candidates = [
            (item, kind) for item in self.rewards.values()
            if (kind := reward_kind(item)) in allowed and (mode != "promo" or kind not in self.claimed)
        ]
        if not candidates:
            if mode in ("npc", "quest"):
                self._finish_rewards(api, now)
            elif mode == "promo" and self.claimed == allowed:
                self._finish_rewards(api, now)
            elif mode in ("first_car", "sale"):
                api.close_reward()
                if mode == "sale" and self.first_car:
                    self._prepare_sale(self.first_car, now, first_car=True)
                else:
                    self.pause("в /reward нет автомобиля из кейса")
            return
        if mode == "promo" and len({kind for _, kind in candidates}) != len(candidates):
            self.pause("несколько одинаковых наград за промокод")
            return
        item, kind = candidates[0]
        self.pending_reward = (item, kind, 2)
        self._enter("rewards", now, "получаю «" + item["name"] + "»")
        self._ui(api, REWARD, {"t": 4, "id": item["id"], "s": 2})

    def _reward_event(self, api, data, now):
        if isinstance(data.get("pr"), list):
            if self.pending_reward is not None:
                return
            self.rewards = {
                entry["id"]: {"id": entry["id"], "name": entry["n"], "raw": entry}
                for entry in data["pr"] if isinstance(entry, dict)
                and type(entry.get("id")) is int and entry["id"] > 0 and isinstance(entry.get("n"), str)
            }
            self.pending_reward = None
            self._pick_reward(api, now)
            return
        if not self.pending_reward or data.get("t") != 4:
            return
        item, kind, step = self.pending_reward
        if item["id"] != data.get("id"):
            return
        status = data.get("s")
        if status == -1:
            self.pending_reward = None
            if self.reward_mode == "sale" and self.first_car:
                api.close_reward()
                self._prepare_sale(self.first_car, now, first_car=True)
            else:
                self.pause("сервер не выдал награду «" + item["name"] + "»")
            return
        if status != step:
            return
        if step == 2:
            self.pending_reward = (item, kind, 1)
            self._ui(api, REWARD, {"t": 4, "id": item["id"], "s": 1})
            return
        self.pending_reward = None
        self.rewards.pop(item["id"], None)
        if kind == "car":
            car = (item["name"], item["raw"]["el"])
            api.close_reward()
            if self.reward_mode == "first_car":
                self.first_car = car
                self.quest_index = 3
                self._enter("quest_open", now, "проверяю квест первого автомобиля")
            else:
                self._prepare_sale(car, now)
            return
        if self.reward_mode == "promo":
            self.claimed.add(kind)
        self._enter("reward_next", now, "сервер подтвердил получение награды")
        self.wait_until = now + .3

    def _case_event(self, api, data, now):
        if self.stage == "cases_ready" and data.get("t") == 1:
            self._spin_case(api, now)
        elif self.stage == "case_result" and data.get("t") == 2:
            prizes = data.get("pr")
            if isinstance(prizes, list) and prizes and all(type(p) is int and p > 0 for p in prizes):
                self._enter("case_count_after", now, "забираю результат кейса")
                if api.CaseCollectReward(prizes) is False:
                    self.pause("сервер не принял награду кейса")
        elif self.stage in ("cases_count", "case_count_after") and isinstance(data.get("cc"), list):
            count = next((row.get("cot") for row in data["cc"]
                          if isinstance(row, dict) and row.get("id") == CASE_ID), None)
            if type(count) is not int or count < 0:
                self.pause("сервер не подтвердил количество бомж-кейсов")
            elif self.stage == "case_count_after" and count != self.case_count - 1:
                return
            elif count == 0:
                self.case_pass += 1
                self.reward_mode = "first_car" if self.case_pass == 1 else "sale"
                self.rewards = {}
                self._enter("rewards", now, "жду автомобили в /reward")
                self._ui(api, CASES, {"t": 6})
            elif self.stage == "cases_count":
                self.case_count = count
                self._enter("cases_ready", now, "выбираю бомж-кейс")
                self._ui(api, CASES, {"t": 1, "cs": CASE_ID})
            else:
                self.case_count = count
                self._spin_case(api, now)

    def _spin_case(self, api, now):
        self._enter("case_result", now, "открываю принадлежащий бомж-кейс")
        if api.CaseOpen(CASE_ID, skip_animation=True) is False:
            self.pause("движок не открыл кейс")

    def _prepare_sale(self, car, now, *, first_car=False):
        self.selling_first_car = first_car
        self.sale_car = car
        self._enter("sale_parking", now, "иду к парковке транспорта", seconds=45)
        if self.sold == 1:
            self.wait_until = now + random.uniform(15, 20)
            self.status = "После Дяди Славы · пауза перед загрузкой второго автомобиля"

    def _event(self, api, interface, data, now):
        stage = self.stage
        if interface == QUEST_TASK and isinstance(data.get("mq"), str):
            self.task = clean(data["mq"])
        elif interface == COMPLETION and data.get("o") == 1 and clean(data.get("h")) == "задание выполнено":
            expected = {"quest_result": "quest_next", "helper_result": "npc_rewards"}
            if stage in expected:
                self._ui(api, COMPLETION, {"c": 1})
                if self.stage != "paused":
                    self._enter(expected[stage], now, "сервер подтвердил выполнение квеста")
        elif interface == NPC_DIALOG and stage in ("bank_next", "bank_ok"):
            buttons = data.get("b") or []
            label = "далее" if stage == "bank_next" else "хорошо"
            choices = [item["bk"] for item in buttons if isinstance(item, dict)
                       and type(item.get("bk")) is int and clean(item.get("bn")) == label]
            if clean(data.get("n")) == "помощник" and len(choices) == 1:
                next_stage = "bank_ok" if stage == "bank_next" else "parking"
                self._enter(next_stage, now, "банковский квест · " + label, seconds=45)
                api.send_npc_dialog_response(choices[0])
        elif interface == REWARD and stage in ("rewards", "reward_next"):
            # A full initial list or an acknowledgement for this exact id may advance the sweep.
            if stage == "rewards" or self.pending_reward is not None:
                self._reward_event(api, data, now)
        elif interface == CASES and stage.startswith("case"):
            self._case_event(api, data, now)
        elif interface == NOTIFY and stage == "sale_result":
            if clean(data.get("i")) == "вы получили " + str(self.sale_price) + " рублей":
                if self.selling_first_car:
                    self.first_car = None
                self.sold += 1
                if self.sold == 2:
                    self._enter("done", now, "две машины проданы, бот остаётся онлайн")
                else:
                    self._open_rewards(now, "sale")

    def _vehicle(self, api, model, where, now, *, radius):
        seat = driver(api)
        matches = []
        for key, vehicle in api.getallvehicles().items():
            if key in self.vehicle_before or not isinstance(vehicle, dict) or vehicle.get("model_id") != model:
                continue
            location = entity_position(vehicle)
            if location is not None and math.dist(location, where) <= radius:
                matches.append(key)
        if len(matches) == 1 and (seat == matches[0] or self.route.board(api, matches[0], model, now)):
            self.route.board_id = None
            return matches[0]
        return None

    def _parking(self, api, now, *, sale):
        if api.getbotinterior() != 0:
            return
        if self.route.follow(api, "sale_parking" if sale else "parking", now):
            pickup = self.route.pickup(api, 19131, PARKING, now)
            if pickup is not None:
                stage = "sale_menu" if sale else "scooter_menu"
                self._enter(stage, now, "жду окно парковки")
                api.SendPickup(pickup)

    def _transport(self, api, now, frozen, icons):
        stage = self.stage
        interior = api.getbotinterior()
        if type(interior) is not int or interior < 0:
            return
        inside = interior > 0
        if stage == "parking" and frozen is False and self.task == "открыть счет в банке":
            self._parking(api, now, sale=False)
        elif stage == "scooter" and not inside and frozen is False:
            sid = self._vehicle(api, SCOOTER_MODEL, SCOOTER_BAY, now, radius=12)
            if sid is not None:
                self.scooter = sid
                self._enter("bank_drive", now, "еду к банку Южного", seconds=155)
        elif stage in ("bank_drive", "return_drive") and not inside and frozen is False:
            if driver(api) == self.scooter and self.route.follow(api, stage, now, vehicle=True):
                api.setbotvehicle(0)
                next_stage = "bank_door" if stage == "bank_drive" else "helper"
                self._enter(next_stage, now, "выхожу со скутера", seconds=45)
        elif stage == "bank_door":
            if inside:
                self.route.stop(api)
                self._enter("bank_desk", now, "вошёл в банк")
            elif frozen is False and now >= self.pickup_sent_at + 2 and self.route.follow(api, "bank_door", now):
                if (pickup := self.route.pickup(api, 1318, BANK_DOOR, now)) is not None:
                    self.pickup_sent_at = now
                    api.SendPickup(pickup)
        elif stage == "bank_desk" and inside and frozen is False and self.route.follow(api, "bank_desk", now):
            self._request(api, "/bank", "bank_menu", now, "жду меню банка")
        elif stage == "bank_exit" and self.task == "вернуться к помощнику":
            if not inside:
                self.route.stop(api)
                self._enter("same_scooter", now, "возвращаюсь к своему скутеру", seconds=35)
            elif frozen is False and now >= self.pickup_sent_at + 2 and self.route.follow(api, "bank_exit", now):
                if (pickup := self.route.pickup(api, 1318, BANK_EXIT, now, inside=True)) is not None:
                    self.pickup_sent_at = now
                    api.SendPickup(pickup)
        elif stage == "same_scooter" and not inside and frozen is False:
            if self.route.board(api, self.scooter, SCOOTER_MODEL, now):
                self._enter("return_drive", now, "еду обратно на спавн", seconds=155)
        elif stage == "helper" and not inside and frozen is False:
            target = HELPER
            pins = [point(i.get("position")) for i in icons.values()
                    if i.get("type") == 85 and i.get("style") == 0]
            if any(p and math.dist(p, target) < 3 for p in pins) and self.route.follow(api, "helper", now):
                if sync_standing(api, target, 1.2, inside=False):
                    self._enter("helper_result", now, "жду награду Помощника")
                    api.pickup_interact(CONTEXT_INTERACTION)
        elif stage == "sale_parking" and frozen is False:
            self._parking(api, now, sale=True)
        elif stage == "sale_vehicle" and not inside and frozen is False:
            if self._vehicle(api, self.sale_car[1], PARKING, now, radius=25) is not None:
                self._request(api, "/sellcar", "sale_confirm", now, "проверяю подтверждение продажи")

    def _dialog_step(self, api, dialog, now):
        title, body, button = (clean(dialog.get("dialog_" + field))
                               for field in ("title", "info", "button1"))
        if any(skip_label(text) for text in (title, body, button)):
            return
        stage, style = self.stage, dialog.get("dialog_style")
        if stage == "promo_menu" and "промокод" in title and button == "далее":
            row = menu_row(dialog, lambda cells: cells[0] == "активировать промокод")
            if row is not None:
                self._answer(api, dialog, now, "promo_input", "жду поле промокода", l=row)
        elif stage == "promo_input" and style == 1 and "промокод" in title and button == "ввести":
            self._answer(api, dialog, now, "promo_confirm", "жду подтверждение Моня", l=0, i=PROMO)
        elif stage == "promo_confirm" and style == 0 and button == "хорошо" and "промокод" in title:
            if "успешно активировали" in body and clean(PROMO) in body:
                self._answer(api, dialog, now, "reward_open", "промокод подтверждён", l=0, i="")
            else:
                self.pause("сервер не подтвердил промокод Моня")
        elif stage == "quest_menu" and "квесты" in title and button == "выбрать":
            labels = QUESTS[self.quest_index]
            row = menu_row(dialog, lambda cells: cells[0] in labels and "доступно" in cells)
            if row is not None:
                next_stage = "bank_next" if self.quest_index == 2 else "quest_result"
                self._answer(api, dialog, now, next_stage, "жду ответ на выбор квеста", l=row)
            elif menu_row(dialog, lambda cells: cells[0] in labels and "выполнено" in cells) is not None:
                self._answer(api, dialog, now, "quest_next", "квест уже выполнен", r=0, i="")
        elif stage == "quest_result" and style == 0 and button == "выполнить":
            if any(label in title or label in body for label in QUESTS[self.quest_index]):
                self._answer(api, dialog, now, stage, "жду подтверждение квеста", i="")
        elif stage in ("parking", "scooter_menu") and MENU_TITLE in title:
            row = menu_row(dialog, lambda cells: "скутер" in cells and "арендовать" in cells)
            if row is not None:
                self._answer(api, dialog, now, "scooter_rental", "выбираю аренду скутера", l=row, i="##")
        elif stage == "scooter_rental" and style == 0 and "аренда" in title and button == "да":
            if re.fullmatch(r"арендовать скутер за 100 рублей\?", body):
                self.vehicle_before = set(api.getallvehicles())
                self._answer(api, dialog, now, "scooter", "жду выданный скутер", l=0, i="")
        elif stage == "bank_menu" and title == "банк" and button == "выбрать":
            row = menu_row(dialog, lambda cells: cells[0] in ("открыть новый счет", "открыть банковский счет"))
            if row is not None:
                self._answer(api, dialog, now, "bank_input", "открываю банковский счёт", l=row)
        elif stage == "bank_input" and style == 1 and "создание счета" in title and button == "далее":
            self._answer(api, dialog, now, "bank_result", "ввожу название счёта", l=0, i=ACCOUNT_NAME)
        elif stage == "bank_result" and style == 0 and "счет создан" in title and ACCOUNT_NAME in body and button == "готово":
            self._answer(api, dialog, now, "bank_close", "счёт создан", l=0, i="")
        elif stage == "bank_close" and title == "банк":
            self._answer(api, dialog, now, "bank_exit", "выхожу из банка", r=0, l=0, i="")
        elif stage in ("sale_parking", "sale_menu") and MENU_TITLE in title and button == "выбрать":
            wanted = clean(self.sale_car[0])
            row = menu_row(dialog, lambda cells: len(cells) >= 4
                           and re.sub(r"\s*\(d:.*?\)$", "", cells[1]) == wanted and "доставить тс" in cells)
            if row is not None:
                self._answer(api, dialog, now, "sale_load", "выбираю полученный автомобиль", l=row)
        elif stage == "sale_load" and "система управления транспортом" in title and button == "выбрать":
            row = menu_row(dialog, lambda cells: re.fullmatch(
                r"загрузить транспорт на этой парковке \((?:2500|3000) рублей\)", cells[0]))
            if row is not None:
                self.vehicle_before = set(api.getallvehicles())
                self._answer(api, dialog, now, "sale_vehicle", "жду загруженный автомобиль", l=row)
        elif stage == "sale_confirm" and style == 0 and "продажа транспорта" in title and button == "да":
            price = re.search(r"стоимость продажи: ([\d ]+) *вы", body)
            wanted = clean(self.sale_car[0])
            if price and re.search(r"транспортное средство: " + re.escape(wanted) + r" \(№\d+\)", body):
                self.sale_price = int(price[1].replace(" ", ""))
                self._answer(api, dialog, now, "sale_result", "жду выплату за автомобиль", l=0, i="")

    def tick(self, api, now, *, ready, frozen, icons=None):
        if not ready:
            self.route.stop(api)
            return
        if self.stage in ("paused", "done"):
            return
        if now >= self.deadline:
            self.route.stop(api)
            self.pause("нет ответа сервера · " + self.status.partition(" · ")[2])
            return
        while self.stage not in ("paused", "done"):
            try:
                interface, data = self.events.get_nowait()
            except Empty:
                break
            self._event(api, interface, data, now)
        if self.stage in ("paused", "done") or now < self.wait_until:
            return
        dialog = self._dialog(api)
        if dialog is not None:
            self._dialog_step(api, dialog, now)
            return
        stage = self.stage
        if stage in ROUTE_STAGES:
            self._transport(api, now, frozen, icons or {})
        elif stage == "promo_open" and frozen is False:
            self._request(api, "/promo", "promo_menu", now, "жду меню промокодов")
        elif stage == "npc_rewards":
            self._open_rewards(now, "npc")
        elif stage == "reward_open":
            self._request(api, "/reward", "rewards", now, "жду актуальный список наград")
        elif stage == "reward_next":
            self._pick_reward(api, now)
        elif stage == "quest_next":
            if self.quest_index == 3:
                self._open_rewards(now, "quest")
            elif self.quest_index == 2:
                self._open_rewards(now, "npc")
            else:
                self.quest_index += 1
                self._enter("quest_open", now, "перехожу к следующему квесту")
        elif stage == "quest_open" and frozen is False:
            self._request(api, "/quest", "quest_menu", now, "жду список квестов")
