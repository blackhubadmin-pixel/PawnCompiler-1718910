"""Continue the starter quests after the server confirms Slava's payout."""

import random
import re
from queue import Empty, SimpleQueue

from story_actions import active_dialog, clean
from story_guard import skip_label


PROMO = "Моня"
QUESTS = ("приобрести скин", "шоппинг", "банковские услуги")
LIST_STYLES = (2, 4, 5)
EVENT_STAGES = {
    "reward": ("promo_rewards",),
    "notice": ("quest_confirm",),
    "npc": ("bank_next", "bank_ok"),
}
NEXT_BUTTONS = ("выбрать", "далее", "продолжить", "открыть", "активировать", "выполнить")
ACK_BUTTONS = ("хорошо", "ок", "ok", "понятно", "закрыть", "далее")


def live_dialog(api):
    dialog = api.GetDialog()
    if not active_dialog(dialog):
        return None
    if any(skip_label(dialog.get(key)) for key in
           ("dialog_title", "dialog_info", "dialog_button1", "dialog_button2")):
        return None
    return dialog


def menu_row(dialog, label):
    style = dialog.get("dialog_style")
    if style not in LIST_STYLES or clean(dialog.get("dialog_button1")) not in NEXT_BUTTONS:
        return None
    rows = (dialog.get("dialog_info") or "").splitlines()[int(style == 5):]
    matches = [
        index for index, row in enumerate(rows)
        if re.sub(r"^\d+[.)]\s*", "", clean(row.split("\t", 1)[0])) == label
    ]
    return matches[0] if len(matches) == 1 else None


def reward_kind(item):
    name = clean(item.get("name"))
    if re.search(r"\bскин\w*\b", name):
        return "скин"
    if re.search(r"\bаксессуар\w*\b", name):
        return "аксессуар"
    return None


class StoryFollowup:
    def __init__(self, now):
        self.events = SimpleQueue()
        self.stage = "promo_open"
        self.wait_until = now + random.uniform(5, 7)
        self.deadline = self.wait_until + 20
        self.status = "После Дяди Славы · пауза перед /promo"
        self.last_dialog = None
        self.rewards = None
        self.claimed = set()
        self.awaiting_reward = None
        self.quest_index = 0
        self.quest_confirmed = False

    def observe(self, kind, value):
        if self.stage in EVENT_STAGES[kind]:
            self.events.put((kind, value))

    def pause(self, status):
        self.stage = "paused"
        self.status = "После Дяди Славы · " + status

    def _enter(self, stage, now, status):
        self.stage = stage
        self.deadline = now + 20
        self.status = "После Дяди Славы · " + status

    def _request(self, api, command, stage, now, status):
        if active_dialog(api.GetDialog()):
            return
        self._enter(stage, now, status)
        if api.sendchat(command) is False:
            self._enter("paused", now, "серверное меню не запрошено: " + command)

    def _answer(self, api, dialog, now, stage, status, **reply):
        self.last_dialog = dict(dialog)
        self._enter(stage, now, status)
        if api.SendDialogResponse(r=1, **reply) is False:
            self._enter("paused", now, "ответ на диалог не отправлен")

    def _dialog(self, api):
        dialog = live_dialog(api)
        return dialog if dialog != self.last_dialog else None

    def _confirmation(self, text):
        text = clean(text)
        return bool(
            re.search(r"\b(?:квест|задание)\b.{0,110}\b(?:выполнен\w*|завершен\w*)\b", text)
            or re.search(r"\b(?:вы (?:выполнили|завершили)|поздравляем с выполнением)\b", text)
        )

    def _collect_promo_rewards(self, api, now):
        if self.rewards is None or api.get_rewards() != self.rewards:
            return
        visible = {
            item["id"]: item for item in self.rewards
            if isinstance(item, dict) and type(item.get("id")) is int and item["id"] > 0
        }
        if self.awaiting_reward:
            reward_id, kind = self.awaiting_reward
            if reward_id in visible:
                return
            self.claimed.add(kind)
            self.awaiting_reward = None
            self.deadline = now + 20
        if self.claimed == {"скин", "аксессуар"}:
            self._enter("quest_open", now, "скин и аксессуар получены")
            if api.close_reward() is False:
                self._enter("paused", now, "не удалось закрыть список наград")
            return
        kind = "скин" if "скин" not in self.claimed else "аксессуар"
        matches = [item["id"] for item in visible.values() if reward_kind(item) == kind]
        if len(matches) == 1:
            self.awaiting_reward = (matches[0], kind)
            if api.take_reward(reward_id=matches[0]) is False:
                self._enter("paused", now, "не удалось забрать награду «" + kind + "»")

    def tick(self, api, now, *, ready, frozen):
        if self.stage in ("paused", "bank_route"):
            return
        if not ready:
            return
        if now >= self.deadline:
            self._enter("paused", now, "нет подтверждения сервера · " + self.status.partition(" · ")[2])
            return
        if now < self.wait_until:
            return

        quest = QUESTS[self.quest_index]
        npc_choices = None
        while True:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if self.stage == "promo_rewards" and kind == "reward":
                self.rewards = value
            elif self.stage == "quest_confirm" and kind == "notice":
                self.quest_confirmed |= quest in clean(value) and self._confirmation(value)
            elif self.stage in ("bank_next", "bank_ok") and kind == "npc":
                npc_choices = value

        dialog = self._dialog(api)
        title = clean(dialog.get("dialog_title")) if dialog else ""
        body = clean(dialog.get("dialog_info")) if dialog else ""
        button = clean(dialog.get("dialog_button1")) if dialog else ""
        style = dialog.get("dialog_style") if dialog else None
        if self.stage == "promo_open" and frozen is False:
            self._request(api, "/promo", "promo_menu", now, "жду меню промокодов")
        elif self.stage == "promo_menu" and dialog:
            row = menu_row(dialog, "активировать промокод")
            if row is not None:
                self._answer(api, dialog, now, "promo_input", "жду поле промокода", l=row)
        elif self.stage == "promo_input" and dialog and style == 1:
            if "промокод" in title + " " + body and button in ("активировать", "ввести", "далее", "принять", "ок", "ok"):
                self._answer(api, dialog, now, "rewards_open", "промокод отправлен, жду награды", i=PROMO)
        elif self.stage == "rewards_open":
            if dialog and style == 0 and button in ACK_BUTTONS and "промокод" in title + " " + body:
                if any(word in body for word in ("неверн", "не найден", "ошибка", "недействител")):
                    self._enter("paused", now, "сервер отклонил промокод")
                else:
                    self._answer(api, dialog, now, "rewards_open", "жду закрытия окна промокода", i="")
            elif frozen is False:
                self._request(api, "/reward", "promo_rewards", now, "жду скин и аксессуар из /reward")
        elif self.stage == "promo_rewards":
            self._collect_promo_rewards(api, now)
        elif self.stage == "quest_open" and frozen is False:
            self._request(api, "/quest", "quest_menu", now, "жду задание «" + quest + "»")
        elif self.stage == "quest_menu" and dialog:
            row = menu_row(dialog, quest)
            if row is not None:
                self._answer(api, dialog, now, "quest_details", "жду карточку задания «" + quest + "»", l=row)
        elif self.stage == "quest_details" and style == 0 and (quest in title or quest in body):
            if button in ("выполнить", "начать", "принять", "взять задание", "взять"):
                next_stage = "bank_next" if self.quest_index == 2 else "quest_confirm"
                self.quest_confirmed = False
                self._answer(api, dialog, now, next_stage, "жду ответ на задание «" + quest + "»", i="")
        elif self.stage == "quest_confirm":
            confirmed_dialog = dialog and style == 0 and self._confirmation(title + " " + body)
            if confirmed_dialog and button in ACK_BUTTONS:
                self.quest_index += 1
                self._answer(api, dialog, now, "quest_open", "задание выполнено", i="")
            elif self.quest_confirmed and not active_dialog(api.GetDialog()):
                self.quest_index += 1
                self._enter("quest_open", now, "задание выполнено")
        elif self.stage in ("bank_next", "bank_ok"):
            accepting = self.stage == "bank_next"
            label = "далее" if accepting else "хорошо"
            next_stage = "bank_ok" if accepting else "bank_route"
            status = "жду кнопку «Хорошо»" if accepting else "банковский квест принят · требуется маршрут в Южном"
            choices = [
                choice["key"] for choice in (npc_choices or [])
                if isinstance(choice, dict) and type(choice.get("key")) is int
                and clean(choice.get("text")) == label
            ]
            if len(choices) == 1:
                self._enter(next_stage, now, status)
                if api.send_npc_dialog_response(choices[0]) is False:
                    self._enter("paused", now, "ответ NPC не отправлен")
            elif dialog and style == 0 and button == label and (not accepting or "банк" in title + " " + body):
                self._answer(api, dialog, now, next_stage, status, i="")
