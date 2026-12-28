"""The NGRSK promotion for one connected RakBot player."""
from collections import deque
import json
from pathlib import Path
import re
import time

CODE = "NGRSK"
CASE_ID = 43
CASE_NAME = "КЕЙС: Новогодние Игрушки"
AWARDS = {
    item["id"]: {"name": item["name"], "count": item["count"]}
    for item in json.loads(
        Path(__file__).with_name("assets").joinpath("promo_case_43.json").read_text(encoding="utf-8")
    )
}

STEP_TIMEOUT = 15
STEPS = {
    "spawn": "Первый спавн",
    "tutorial_dialog": "Диалог /stopq",
    "tutorial_spawn": "Спавн после пропуска обучения",
    "promo_menu": "Меню /promo",
    "promo_input": "Ввод NGRSK",
    "promo_confirm": "Подтверждение NGRSK",
    "reward_list": "Список /reward",
    "reward_preview": "Выбор кейса в /reward",
    "reward_claim": "Забор кейса",
    "cases": "Меню кейсов",
    "case_selected": "Выбор кейса 43",
    "case_result": "Открытие кейса",
    "collection": "Сбор приза",
    "close": "Закрытие кейсов",
}
COLORS = re.compile(r"\{[0-9A-Fa-f]{6,8}\}")


def plain(value):
    return COLORS.sub("", str(value or "")).strip()


def dialog_text(dialog, key):
    return " ".join(plain(dialog.get(key)).casefold().split())


class TrainingSpawn:
    """Track the second spawn for both automatic and promo-triggered /stopq."""

    def __init__(self):
        self.state = "idle"

    def choose_stop(self, api, index=-1, label=""):
        self.state = "waiting"
        try:
            sent = api.SendDialogResponse(r=1, l=index, i=label)
        except Exception:
            self.state = "idle"
            raise
        if not sent:
            self.state = "idle"
        return sent

    def grant(self):
        if self.state == "waiting":
            self.state = "granted"

    def spawn_sent(self):
        if self.state in ("granted", "sending"):
            self.state = "sent"

    def quest_update(self, payload):
        # The quest UI acknowledges the new spawn after the grant is answered.
        if self.state in ("sending", "sent") and payload.get("t") == 4:
            self.state = "ready"

    def tick(self, api):
        if self.state == "granted":
            self.state = "sending"
            api.session.send_rpc_spawn()


class PromoRun:
    def __init__(self):
        self.events = deque(maxlen=32)
        self.snapshot = None
        self.step = None
        self.deadline = 0.0
        self.training = TrainingSpawn()
        self.dialog_stamp = None
        self.reward_id = None
        self.prizes = []
        self.collected = False

    @property
    def active(self):
        return self.step is not None

    def start(self, run_id):
        if self.active:
            return False
        self.events.clear()
        self.dialog_stamp = None
        self.reward_id = None
        self.prizes = []
        self.collected = False
        self.snapshot = {"run_id": run_id}
        self._advance("spawn")
        return True

    def on_ui(self, interface, data):
        if self.active and interface in (73, 74, 127):
            self.events.append((self.step, interface, data))

    def fail(self, reason):
        if self.active:
            if self.collected:
                self._finish("ok", cleanup_error=reason)
            else:
                self._finish("error", error=reason)

    def _publish(self, status, **fields):
        rewards = [{"award_id": value, **AWARDS.get(value, {})} for value in self.prizes]
        self.snapshot = {
            "run_id": self.snapshot["run_id"],
            "status": status,
            "step": self.step,
            "stage": STEPS[self.step],
            "rewards": rewards,
            "collected": self.collected,
            **fields,
        }

    def _advance(self, step):
        self.step = step
        self.deadline = time.monotonic() + (30 if step in ("spawn", "tutorial_spawn") else STEP_TIMEOUT)
        self._publish("running")

    def _finish(self, status, **fields):
        self._publish(status, **fields)
        self.step = None

    def _send(self, api, notify_step, interface, data):
        self._advance(notify_step)
        if not api.send_json(interface, data):
            self.fail("Движок не отправил действие")

    def _reply(self, api, next_step, dialog, index, text):
        self.dialog_stamp = dialog.get("updated_at")
        self._advance(next_step)
        if not api.SendDialogResponse(r=1, l=index, i=text):
            self.fail("Движок не отправил ответ диалогу")

    def tick(self, api, *, spawned, is_tutorial_confirmation):
        if not self.active:
            return
        try:
            self._tick(api, spawned, is_tutorial_confirmation)
        except Exception as exc:
            self.fail(f"Ошибка движка ({type(exc).__name__})")

    def _tick(self, api, spawned, is_tutorial_confirmation):
        if time.monotonic() >= self.deadline:
            self.fail("Сервер не подтвердил действие за отведённое время")
            return

        if self.step == "spawn" and spawned:
            dialog = api.GetDialog() or {}
            self.dialog_stamp = dialog.get("updated_at")
            if self.training.state == "ready":
                self._advance("promo_menu")
                api.sendchat("/promo")
            elif self.training.state in ("waiting", "granted", "sending", "sent"):
                self._advance("tutorial_spawn")
            else:
                self._advance("tutorial_dialog")
                if is_tutorial_confirmation(dialog):
                    self._handle_dialog(api, dialog, is_tutorial_confirmation)
                else:
                    api.sendchat("/stopq")
        elif self.step == "tutorial_spawn" and self.training.state == "ready":
            self.dialog_stamp = (api.GetDialog() or {}).get("updated_at")
            self._advance("promo_menu")
            api.sendchat("/promo")
        elif self.step == "tutorial_spawn" and self.training.state == "waiting":
            dialog = api.GetDialog() or {}
            if dialog.get("updated_at") != self.dialog_stamp and is_tutorial_confirmation(dialog):
                self.dialog_stamp = dialog.get("updated_at")
                if not self.training.choose_stop(api):
                    self.fail("Не удалось подтвердить прекращение обучения")
        elif self.step in ("tutorial_dialog", "promo_menu", "promo_input", "promo_confirm"):
            dialog = api.GetDialog() or {}
            if (dialog.get("dialog_id") not in (None, -1, 65535)
                    and dialog.get("updated_at") != self.dialog_stamp):
                self._handle_dialog(api, dialog, is_tutorial_confirmation)

        while self.active and self.events:
            step, interface, data = self.events.popleft()
            if step == self.step:
                self._handle_ui(api, interface, data)

    def _handle_dialog(self, api, dialog, is_tutorial_confirmation):
        title = dialog_text(dialog, "dialog_title")
        info = dialog_text(dialog, "dialog_info")
        style = dialog.get("dialog_style")
        if self.step == "tutorial_dialog":
            if is_tutorial_confirmation(dialog):
                self.dialog_stamp = dialog.get("updated_at")
                self._advance("tutorial_spawn")
                if not self.training.choose_stop(api):
                    self.fail("Не удалось подтвердить прекращение обучения")
            elif title == "управление заданием" and style in (2, 4, 5):
                if not self._stop_task(api, dialog):
                    self.fail("В меню задания нет пункта прекращения обучения")
        elif self.step == "promo_menu" and title == "промокод" and style in (2, 4, 5):
            row = self._find_row(dialog, "активировать промокод")
            if row:
                self._reply(api, "promo_input", dialog, *row)
        elif self.step == "promo_input" and title == "промокод" and style == 1 and "введите промокод" in info:
            self._reply(api, "promo_confirm", dialog, 0, CODE)
        elif self.step == "promo_confirm" and "активация промокода" in title and style == 0:
            if "успешно активировали промокод" not in info or CODE.casefold() not in info:
                self.fail("Сервер не подтвердил активацию NGRSK")
                return
            self._reply(api, "reward_list", dialog, 0, "")
            if self.active:
                api.sendchat("/reward")

    @staticmethod
    def _find_row(dialog, fragment):
        rows = str(dialog.get("dialog_info") or "").splitlines()
        if dialog.get("dialog_style") == 5:
            rows = rows[1:]
        for index, row in enumerate(rows):
            label = plain(row.split("\t", 1)[0])
            if fragment in label.casefold():
                return index, label
        return None

    def _stop_task(self, api, dialog):
        row = self._find_row(dialog, "прекратить прохождение") or self._find_row(dialog, "прекратить обучение")
        if row is None:
            return False
        self.dialog_stamp = dialog.get("updated_at")
        self._advance("tutorial_spawn")
        if not self.training.choose_stop(api, *row):
            self.fail("Не удалось выбрать прекращение обучения")
        return True

    def _handle_ui(self, api, interface, data):
        step = self.step
        if interface == 74 and step == "reward_list" and isinstance(data.get("pr"), list):
            matches = [
                item["id"] for item in data["pr"]
                if isinstance(item, dict) and item.get("el") == CASE_ID and item.get("td") == 4
                and item.get("st") == 1 and type(item.get("id")) is int and item["id"] > 0
            ]
            if len(matches) != 1:
                self.fail("В /reward нет единственной доступной награды с кейсом 43")
                return
            self.reward_id = matches[0]
            self._send(api, "reward_preview", 74, {"t": 4, "id": self.reward_id, "s": 2})
        elif interface == 74 and data.get("t") == 4 and data.get("id") == self.reward_id:
            if step == "reward_preview" and data.get("s") == 2:
                self._send(api, "reward_claim", 74, {"t": 4, "id": self.reward_id, "s": 1})
            elif step == "reward_claim" and data.get("s") == 1:
                self._send(api, "cases", 74, {"t": 3})
        elif interface == 73:
            self._handle_cases(api, data)
        elif interface == 127 and step == "close" and data.get("o") == 1:
            if api.send_json(127, {"c": 1}):
                self._finish("ok")
            else:
                self.fail("Не удалось закрыть меню доната")

    def _handle_cases(self, api, data):
        step = self.step
        if step == "cases" and data.get("o") == 1 and data.get("t") == 1:
            counts = data.get("cc")
            available = isinstance(counts, list) and any(
                isinstance(item, dict) and item.get("id") == CASE_ID
                and type(item.get("cot")) is int and item["cot"] > 0
                for item in counts
            )
            if not available:
                self.fail("Сервер не показал бесплатный кейс 43")
                return
            self._send(api, "case_selected", 73, {"t": 1, "cs": CASE_ID})
        elif step == "case_selected" and data.get("t") == 1 and data.get("cs", CASE_ID) == CASE_ID:
            self._send(api, "case_result", 73, {"t": 2, "cs": CASE_ID, "type": 1})
        elif step == "case_result" and data.get("t") == 2 and data.get("s") == 1:
            prizes = data.get("pr")
            if not isinstance(prizes, list) or not prizes or not all(type(p) is int and p > 0 for p in prizes):
                self.fail("Сервер вернул неизвестный формат наград кейса")
                return
            self.prizes = list(prizes)
            self._send(api, "collection", 73, {"t": 3, "bt1": self.prizes})
        elif step == "collection" and data.get("t") == 3 and data.get("s") == 1:
            self.collected = True
            self._send(api, "close", 73, {"t": 4, "d": 1})
