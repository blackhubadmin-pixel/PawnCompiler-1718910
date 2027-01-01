"""Логика /quest из relay.py без привязки к сети.

Ваш бот передаёт входящие UI-пакеты в on_ui_packet(payload),
а модуль отвечает через send_ui / send_rpc / send_command.
"""
from bank_route import Scooter, HELPER
from quest_promo import QuestPromo, QuestRewards
from quest_navigation import Navigation, HELPERS
import json
import re
import secrets
import string
import struct
import threading
import time

BR_RPC_PICKED_UP_INTERACT = 413
HELPER_ID = 18
QUESTS = {"bank": "банковские услуги", "skin": "покупка скина", "shop": "шоппинг"}


def clean(text):
    return re.sub(r"\{[0-9a-fA-F]{6}\}", "", str(text)).strip()


def pack_ui(screen, data):
    """Тело UI-пакета: uint16 экран, uint32 длина, JSON."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return struct.pack("<HI", screen, len(raw)) + raw


def unpack_ui(payload):
    if len(payload) < 6:
        return None, None
    screen, size = struct.unpack_from("<HI", payload)
    try:
        data = json.loads(payload[6:6 + size].decode("utf-8", errors="ignore"))
    except ValueError:
        return None, None
    return (screen, data) if isinstance(data, dict) else (None, None)


class QuestBot:
    def __init__(self, send_ui, send_rpc, send_command, log=print):
        self.send_ui_now = send_ui          # (screen: int, data: dict)
        self.send_rpc = send_rpc            # (rpc_id: int, payload: bytes)
        self.send_command = send_command    # (text: str)
        self.log = log
        self.reset()

    def reset(self):
        self.wanted = None          # какой квест выбрать в меню
        self.deadline = 0.0
        self.accept_left = 0        # сколько подтверждений NPC осталось
        self.accept_until = 0.0
        self.bank_step = None       # menu -> name -> complete
        self.bank_name = None
        self.bank_pin = None
        self.shop = None            # "одежды" / "аксессуаров"
        self.shop_confirmed = False
        self.shop_buying = False
        self.need_helper = False    # пора сдавать задание Помощнику
        self.done = set()

    def send_ui(self, screen, data, delay=0.15):
        timer = threading.Timer(delay, self.send_ui_now, (screen, data))
        timer.daemon = True
        timer.start()

    # ---------- действия ----------
    def start(self, quest):
        """quest: 'bank', 'skin' или 'shop'."""
        self.wanted = QUESTS[quest]
        self.deadline = time.monotonic() + 10
        if quest == "bank":
            # банк берётся у Помощника: бот должен стоять рядом с ним
            self.interact_helper()
        else:
            self.send_command("/quest")

    def interact_helper(self):
        return self.send_rpc(BR_RPC_PICKED_UP_INTERACT, struct.pack("<i", HELPER_ID))

    # ---------- входящие пакеты ----------
    def on_ui_packet(self, payload):
        screen, data = unpack_ui(payload)
        if screen is None:
            return
        if screen == 10 and "c" in data:
            self.on_dialog(clean(data.get("c", "")), str(data.get("s", "")))
        elif screen == 39 and data.get("o") == 1:
            self.on_goal(str(data.get("mq", "")))
        elif screen == 31 and data.get("h") == "Задание выполнено":
            self.log("[QUEST] задание выполнено, награда получена")
            self.need_helper = False
            self.accept_left = 0
            self.shop = None
        elif screen == 13 and self.shop:
            text = str(data.get("i", ""))
            if "покупкой новой одежды" in text or "Новый аксессуар добавлен" in text:
                self.shop_confirmed = True
                self.log("[QUEST] покупка подтверждена")
        elif screen == 63:
            self.on_npc(data)
        elif screen == 181 and self.shop and data.get("o") != 0 and data.get("c") != 1:
            self.buy()

    def on_goal(self, goal):
        low = goal.strip().lower()
        self.log(f"[QUEST] цель: {goal}")
        kind = None
        if "магазин одежды" in low or low == "купить одежду":
            kind = "одежды"
        elif "магазине аксессуаров" in low:
            kind = "аксессуаров"
        if kind and kind != self.shop:
            self.shop, self.shop_confirmed, self.shop_buying = kind, False, False
        if goal == "Вернуться к Помощнику":
            self.need_helper = True
        if low == "открыть счёт в банке":
            self.bank_step, self.accept_left = "menu", 0

    def on_dialog(self, title, info):
        low = title.lower()
        if self.wanted and "квесты" in low:
            self.pick_quest(info)
        elif self.bank_step:
            self.bank_dialog(low, info)
        elif (self.shop and not self.shop_confirmed
              and f"магазин {self.shop}" in low):
            self.send_ui(10, {"r": 1, "i": "", "l": -1}, delay=0.75)
            self.shop_confirmed = True

    def pick_quest(self, info):
        wanted, self.wanted = self.wanted, None
        if time.monotonic() > self.deadline:
            self.log("[QUEST] меню пришло слишком поздно")
            return
        for line in info.splitlines():
            plain = clean(line)
            label = plain.split("\t", 1)[0].strip()
            match = re.match(r"^(\d+)\.\s*(.*)$", label)
            if not match or wanted not in match[2].lower():
                continue
            if "Выполнено" in plain:
                self.done.add(wanted)
                self.log(f"[QUEST] уже выполнено: {label}")
            elif "Недоступно" in plain:
                self.log(f"[QUEST] недоступно: {label}")
            else:
                self.send_ui(10, {"r": 1, "i": label, "l": int(match[1]) - 1})
                self.accept_left = 2
                self.accept_until = time.monotonic() + 12
                self.log(f"[QUEST] выбрано: {label}")
            return
        self.log(f"[QUEST] в меню нет пункта: {wanted}")

    def on_npc(self, data):
        buttons = data.get("b")
        if (self.accept_left and time.monotonic() <= self.accept_until
                and "помощник" in str(data.get("n", "")).lower()
                and isinstance(buttons, list)
                and any(isinstance(b, dict) and b.get("bk") == 0 for b in buttons)):
            self.accept_left -= 1
            self.send_ui(63, {"bk": 0}, delay=1.5)

    def bank_dialog(self, title, info):
        response = None
        if self.bank_step == "menu" and title == "банк":
            for index, line in enumerate(info.splitlines()):
                if "открыть новый счет" in line.lower():
                    response = {"r": 1, "i": "{ffffff}Открыть новый счет", "l": index}
                    self.bank_step = "name"
                    break
        elif self.bank_step == "name" and "создание счета" in title:
            chars = string.ascii_letters + string.digits
            self.bank_name = "".join(secrets.choice(chars) for _ in range(4 + secrets.randbelow(3)))
            response = {"r": 1, "i": self.bank_name, "l": -1}
            self.bank_step = "complete"
        elif self.bank_step == "complete" and "счет создан" in title:
            pin = re.search(r"PIN-код от счета:\s*([0-9]{4,8})", clean_all(info))
            self.bank_pin = pin[1] if pin else None
            self.log("[QUEST] счёт создан")
            response = {"r": 1, "i": "", "l": -1}
            self.bank_step = None
        if response:
            self.send_ui(10, response)

    def buy(self):
        if self.shop_buying:
            return
        self.shop_buying = True
        if self.shop == "аксессуаров":
            # 15 переключений взяты из оригинала: зависят от порядка товаров
            for i in range(15):
                self.send_ui(181, {"cmd": 1, "direct": 1}, delay=0.18 * (i + 1))
            self.send_ui(181, {"cmd": 2}, delay=0.18 * 15 + 0.69)
        else:
            self.send_ui(181, {"cmd": 2})


def clean_all(text):
    return re.sub(r"\{[0-9a-fA-F]{6}\}", "", text)


def prologue_complete(text):
    value = " ".join(clean_all(str(text)).casefold().replace("ё", "е").split())
    return bool(re.search(
        r"(?:^|[!.,:\]\s])(?:(?:ты|вы) )?(?:успешно )?"
        r"(?:(?:завершил[аи]?|прош[е]?л[аи]?) (?:пролог|стартовое обучение)"
        r"|(?:прохождение )?(?:пролог[а]?|стартовое обучение) (?:успешно )?"
        r"(?:завершен[о]?|пройден[о]?))(?=$|[!.,\s])", value)
        and not re.search(r"\b(?:не|если|когда|чтобы)\b", value))


class QuestChain(QuestBot):
    """Run on the worker thread. Network callbacks only enqueue incoming UI."""
    def __init__(self, send_ui, send_rpc, send_command, log):
        from queue import SimpleQueue
        super().__init__(send_ui, send_rpc, send_command, log)
        self.inbox = SimpleQueue()
        self.pending = []
        self.rewards = None
        self.promo = None
        self.promo_ready = False
        self.promo_attempted = False
        self.scooter = None
        self.remaining = list(QUESTS)
        self.finished = False
        self.status = "Подготовка /quest"
        self.next_menu = time.monotonic() + 1
        self.attempts = 0
        self.selected = False
        self.goal = ""
        self.nav = Navigation()
        self.bank_answers = 0

    def send_ui(self, screen, data, delay=0.15):
        self.pending.append((time.monotonic() + delay, screen, data))

    def advance(self):
        if self.remaining.pop(0) == "bank":
            self.promo = QuestPromo()
            self.promo_attempted = True
            self.scooter = None
        self.pending.clear()
        self.reset()
        self.selected = False
        self.nav = Navigation()
        self.bank_answers = 0
        self.goal = ""
        self.attempts = 0
        if not self.remaining:
            self.rewards = QuestRewards()
        self.status = "Сбор наград /reward" if self.rewards else "Следующий квест"
        self.next_menu = time.monotonic() + 1.5

    def pick_quest(self, info):
        wanted = self.wanted
        super().pick_quest(info)
        if wanted in self.done:
            self.send_ui_now(10, {"r": 0, "i": "", "l": -1})
            self.advance()
        elif self.accept_left:
            self.selected = True
            self.status = wanted
        else:
            self.send_ui_now(10, {"r": 0, "i": "", "l": -1})
            self.status = "Жду доступности задания · " + wanted

    def on_npc(self, data):
        if not self.selected or self.remaining[0] != "bank" or self.need_helper:
            return super().on_npc(data)
        if self.bank_answers >= 2 or "помощник" not in str(data.get("n", "")).casefold():
            return
        if any(screen == 63 for _, screen, _ in self.pending):
            return
        wanted = ("далее", "хорошо")[self.bank_answers]
        for button in data.get("b") or []:
            if not isinstance(button, dict):
                continue
            label = clean(button.get("bn", "")).casefold().rstrip(" .!…»>")
            key = button.get("bk")
            if label == wanted and type(key) is int and key >= 0:
                self.send_ui(63, {"bk": key}, delay=.7)
                return

    def on_goal(self, goal):
        if not self.selected or not goal:
            return
        if goal != self.goal:
            self.goal = self.status = goal
        if goal.strip().casefold().replace("ё", "е") == "открыть счет в банке" and self.bank_step:
            return
        super().on_goal(goal)
        self.need_helper = goal.strip().casefold().startswith("вернуться к помощнику")

        self.nav.goal(self)
        if self.need_helper and self.scooter and self.nav.helper is None:
            self.nav.helper = HELPER

    def on_dialog(self, title, info):
        if self.promo:
            self.promo.dialog(self, title, clean_all(info))
            return
        if self.scooter and self.nav.phase == "scooter":
            self.scooter.dialog(self, title, clean_all(info))
            return
        if self.need_helper and title.lower() == "банк":
            self.send_ui(10, {"r":0,"l":0,"i":""})
            return
        if self.promo_attempted and self.shop and "магазин" in title.lower():
            return
        if not self.nav.dialog(self, title, info):
            super().on_dialog(title, info)

    def tick(self, api, frozen):
        now = time.monotonic()
        while not self.inbox.empty() and not self.finished:
            screen, data = self.inbox.get()
            if self.rewards:
                self.rewards.packet(self, screen, data)
            elif self.promo and screen != 10:
                self.promo.packet(self, screen, data)
            elif screen == "marker":
                self.nav.marker(api, data)
            elif self.promo_attempted and screen in (112, 181):
                continue
            elif screen in (112, 181) and self.shop:
                self.nav.ui = screen if data.get("o") != 0 and data.get("c") != 1 else None
                if self.nav.ui == 181 and not self.need_helper:
                    self.buy()
            elif screen == 31:
                if data.get("o") != 0 and self.selected and (self.goal or (self.remaining[0] != "bank" and not self.pending)) and clean(data.get("h")) == "Задание выполнено":
                    self.log("[QUEST] выполнено · " + self.remaining[0])
                    self.send_ui_now(31, {"c": 1})
                    self.advance()
            elif self.selected or screen == 10:
                self.on_ui_packet(pack_ui(screen, data))
        if self.finished:
            return
        for item in self.pending[:]:
            if item[0] <= now:
                self.pending.remove(item)
                sent = self.send_ui_now(*item[1:])
                if (item[1] == 63 and sent is not False and self.remaining[0] == "bank"
                        and not self.need_helper and self.bank_answers < 2):
                    self.bank_answers += 1
                    self.log("[QUEST] Помощник · " + ("Далее", "Хорошо")[self.bank_answers-1])
        if self.rewards:
            self.rewards.tick(self, now)
            return
        if self.promo:
            self.promo.tick(self, now)
            return
        mobile = frozen is not True and api.getbotsyncstate() == "onfoot"
        if not self.selected and now >= self.next_menu:
            key = self.remaining[0]
            if key == "bank" and not (mobile and api.getbotposition()):
                self.status = "Жду возможности подойти к Помощнику"
                return
            if key == "bank":
                target = HELPER if not self.attempts else HELPERS[(self.attempts-1) % len(HELPERS)]
                if not self.nav.approach(api, target, 1):
                    self.status = "Иду к Помощнику"
                    return
            self.wanted = QUESTS[key]
            self.deadline = now + 15
            self.next_menu = now + (16 if self.attempts < 2 else 60)
            self.attempts += 1
            self.status = "/quest · " + self.wanted
            self.log("[QUEST] " + self.status)
            if key == "bank" and mobile and api.getbotposition():
                api.session.sync.send_player_sync()
                self.interact_helper()
            else:
                self.send_command("/quest")
        if self.selected and self.remaining[0] == "bank" and not self.need_helper:
            if self.bank_answers < 2:
                if now < self.accept_until - 11:
                    return
                self.status = "Помощник · жду «" + ("Далее", "Хорошо")[self.bank_answers] + "»"
                return
            if self.bank_step == "menu" and self.nav.phase == "gps":
                self.nav.phase = "scooter"
                self.scooter = Scooter()
            if self.nav.phase == "scooter":
                if frozen is not True and not self.pending:
                    self.scooter.tick(self, api, now)
                return
            if not self.goal:
                self.status = "Жду цель «Открыть счёт в банке»"
        if self.selected and not self.goal and now > self.accept_until + 5:
            self.bank_answers = 0
            self.selected = False
            self.accept_left = 0
            self.next_menu = now + 1
            self.status = "Нет подтверждения задания · повторяю запрос"
        if self.selected and self.promo_attempted and self.shop and not self.need_helper:
            self.status = ("Предметы получены · жду подтверждения задания" if self.promo_ready else "Промонаграды не подтверждены · покупка отключена")
            return
        if (self.need_helper and self.nav.phase == "helper" and self.scooter
                and self.scooter.state != "done"):
            if frozen is not True and not self.pending:
                self.scooter.return_trip(self, api, now)
            return
        if self.selected and mobile and not self.pending:
            self.nav.tick(self, api, now)

    def progress_text(self, character, frozen, paused):
        import math
        if self.rewards:
            return "/quest · 3/3 выполнены\n" + self.status
        if self.finished:
            return "✅ /quest · выполнены все 3 задания"
        nav, now = self.nav, time.monotonic()
        key = self.remaining[0]
        phase = nav.phase
        title = f"/quest · {4-len(self.remaining)}/3 · {QUESTS[key].capitalize()}"
        step = {
            "gps": "Готовлю запрос /gps", "root": "Жду меню GPS",
            "list": "Жду список мест", "marker": "Жду метку GPS",
            "entry": "Иду ко входу", "exit": "Иду к выходу из банка",
            "return": "Выход из интерьера", "helper": "Иду к Помощнику" if nav.helper else "Жду метку Помощника",
            "inside": "Жду подтверждение покупки" if self.shop_buying else "Жду меню магазина",
        }.get(phase, "Жду цель от сервера" if self.selected else self.status)
        if phase == "inside" and key == "bank":
            step = {"menu": "Жду меню /bank", "name": "Создание счёта",
                    "complete": "Жду подтверждение банка"}.get(self.bank_step, "Жду следующую цель")
        if phase in ("entry", "exit") and nav.tries:
            step = ("Жду подтверждение входа" if phase == "entry" else "Жду подтверждение выхода")
        if phase == "helper" and nav.helper:
            step = self.status
        if self.status.startswith(("GPS ·", "Жду подтверждения перехода")):
            step = self.status
        if key == "bank" and self.selected and not self.need_helper and self.bank_answers < 2:
            step = self.status
        if self.promo:
            title, step = "/promo · моня", self.status
        if phase == "scooter" or (self.promo_attempted and self.shop and not self.need_helper):
            step = self.status
        lines = [title, step]
        if nav.branches and phase in ("gps", "root", "list", "marker"):
            lines.append(f"Проверено отделений {len(nav.results)}/{len(nav.branches)}")
        if nav.branch and phase in ("entry", "inside", "exit"):
            lines.append(f"Банк №{nav.branch}")
        if nav.tries:
            lines[-1] += f" · попытка {nav.tries}"
        pos = character.get("position")
        target = character.get("target") or {"entry": nav.target, "helper": nav.helper}.get(phase)
        distance = math.dist(pos, target) if pos and target else None
        if distance is not None:
            lines.append(f"До точки {distance:.1f} м")
        # Menu retries and repeated markers must not reset the stall timer.
        milestone = (key, self.status, self.bank_answers, self.selected, self.goal, len(nav.results), self.bank_step,
                     self.shop_buying, self.shop_confirmed,
                     "gps" if phase in ("gps","root","list","marker") else phase)
        if paused or milestone != getattr(self, "_milestone", None):
            self._milestone, self._best, self._changed = milestone, distance, now
        elif distance is not None and (self._best is None or distance < self._best - .25):
            self._best, self._changed = distance, now
        idle = int(now - self._changed)
        if paused:
            lines.append("⏸ Пауза или ручное управление")
        elif idle >= 30:
            lines.append(f"⚠️ Нет прогресса {idle} с · возможное зависание")
        elif character.get("target") and idle < 3:
            lines.append("🟢 Движение к цели")
        else:
            lines.append(f"Последний прогресс {idle} с назад")
        if frozen and not paused:
            lines.append("Игра заблокировала движение")
        return "\n".join(lines)

    def stage(self):
        if self.rewards:
            return 48, "Сбор наград" if not self.finished else "Все задания выполнены"
        if self.finished:
            return 48, "Все задания выполнены"
        if self.promo:
            if self.promo.phase in ("start", "menu", "input", "confirm"):
                return 44, "Активировать промокод «моня»"
            if self.promo.ids and self.promo.ids[0] == getattr(self.promo, "clothing_id", None):
                return 46, "Забрать одежду"
            return 45, "Забрать аксессуар"
        if self.remaining[0] == "skin":
            return 47, "Получить награду за «Покупку скина»"
        if self.remaining[0] == "shop":
            return 48, "Получить награду за «Шоппинг»"
        if self.need_helper:
            if self.nav.phase in ("return", "exit"):
                return 41, "Выйти из банка"
            if self.nav.synced or self.nav.tries:
                return 43, "Взаимодействовать с Помощником и получить награду"
            return 42, "Вернуться к Помощнику"
        if self.nav.phase == "inside":
            return 40, "Открыть счёт в банке"
        if self.nav.phase == "entry":
            return 39, "Войти в банк"
        if self.scooter:
            return {"walk": (35, "Подойти к аренде транспорта"),
                    "menu": (36, "Выбрать скутер"), "confirm": (36, "Подтвердить аренду"),
                    "seat": (37, "Сесть за руль скутера"),
                    "drive": (38, "Доехать до банка"), "exit": (39, "Войти в банк")}[self.scooter.state]
        if self.selected:
            if not self.bank_answers:
                return 33, "Помощник · Далее"
            return 34, "Помощник · Хорошо и подтверждение цели"
        if self.wanted:
            return 32, "Выбрать «Банковские услуги»"
        return 31, "Подойти к Помощнику"
