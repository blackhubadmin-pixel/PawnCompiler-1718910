"""Claim only the two quest items, using the current account's reward IDs."""
import time


class QuestPromo:
    def __init__(self):
        self.phase = "start"
        self.due = time.monotonic() + 1.5
        self.ids = []
        self.received = set()

    def dialog(self, q, title, info):
        title, info = title.lower(), info.lower()
        if "промокод" not in title:
            return
        if self.phase == "menu" and "активировать промокод" in info:
            q.send_ui(10, {"r":1,"l":0,"i":"#1 Активировать промокод"})
            self.phase = "input"
        elif self.phase in ("menu","input") and "введите промокод" in info:
            q.send_ui(10, {"r":1,"l":0,"i":"моня"})
            self.phase = "confirm"
        elif self.phase == "confirm" and ("успешно активировали" in info or "уже активир" in info):
            q.send_ui(10, {"r":1,"l":0,"i":""})
            q.send_ui(31, {"c":1}, .65)
            self.phase, self.due = "open", time.monotonic()+1.5

    def packet(self, q, screen, data):
        if screen == 13:
            text = str(data.get("i","")).lower()
            if "голова окак" in text and "инвентар" in text:
                self.received.add("head")
            if "новая одежда" in text and "инвентар" in text:
                self.received.add("skin")
            if "уже активир" in text and self.phase in ("menu","confirm"):
                self.phase = "open"
        if screen != 74:
            return
        if self.phase == "list" and isinstance(data.get("pr"),list):
            for name in ("голова окак на 12 ч.", "временная одежда на 12 ч."):
                match = next((p for p in data["pr"] if isinstance(p,dict) and p.get("st")==1
                              and str(p.get("n","")).lower()==name and type(p.get("id")) is int), None)
                if match:
                    self.ids.append(match["id"])
                    if name.startswith("временная"):
                        self.clothing_id = match["id"]
            self.phase = "next"
        elif self.ids and data.get("id")==self.ids[0] and data.get("t")==4:
            if self.phase=="preview" and data.get("s")==2:
                q.send_ui(74, {"id":self.ids[0],"s":1,"t":4}, .4)
                self.phase = "claim"
            elif self.phase=="claim" and data.get("s")==1:
                self.ids.pop(0)
                self.phase = "next"

    def tick(self, q, now):
        if now < self.due or q.pending:
            return
        if self.phase == "start":
            q.send_command("/promo")
            self.phase, self.deadline = "menu", now+18
            q.status = "Активация промокода моня"
        elif self.phase == "open":
            q.send_command("/reward")
            self.phase, self.deadline = "list", now+20
            q.status = "Получаю одежду и аксессуар через /reward"
        elif self.phase == "next" and self.ids:
            q.send_ui(74, {"id":self.ids[0],"s":2,"t":4})
            self.phase = "preview"
        elif self.phase == "next" or now >= self.deadline:
            if self.phase in ("next","list","claim","preview"):
                q.send_ui_now(74, {"c":1})
            q.promo_ready = len(self.received)==2
            q.promo = None
            q.next_menu = now + 1.5
            q.status = "Проверяю задания через /quest"


class QuestRewards:
    """Collect at most the three recorded quest payouts, never open cases."""
    def __init__(self):
        self.phase = "open"
        self.due = time.monotonic() + 1.5
        self.ids = []
        self.claimed = set()
        self.attempts = 0
        self.exhausted = False
        self.limits = {"12000 рублей":1, "10000 рублей":1, "6000 рублей":1,
                       "4 exp":1, "3 exp":2, "кейс бомжа (x1)":3}
        self.names = {}

    def packet(self, q, screen, data):
        if screen != 74:
            return
        if self.phase == "list" and isinstance(data.get("pr"), list):
            counts = self.limits.copy()
            self.ids.clear()
            for item in data["pr"]:
                if not isinstance(item,dict) or item.get("st") != 1:
                    continue
                rid = item.get("id")
                name = " ".join(str(item.get("n","")).casefold().replace("х","x").split())
                if (type(rid) is int and rid not in self.claimed and rid not in self.ids
                        and counts.get(name,0) > 0):
                    counts[name] -= 1
                    self.ids.append(rid)
                    self.names[rid] = name
            self.phase = "next"
        elif self.ids and data.get("id") == self.ids[0] and data.get("t") == 4:
            if self.phase == "preview" and data.get("s") == 2:
                q.send_ui(74, {"id":self.ids[0],"s":1,"t":4}, .3)
                self.phase = "claim"
            elif self.phase == "claim" and data.get("s") == 1:
                rid = self.ids.pop(0)
                self.claimed.add(rid)
                self.limits[self.names[rid]] -= 1
                q.log("[QUEST] Получено · " + self.names[rid])
                self.phase = "next"
                self.due = time.monotonic()+.25

    def tick(self, q, now):
        if now < self.due or q.pending:
            return
        if self.phase == "open":
            self.attempts += 1
            q.send_command("/reward")
            q.status = "Проверяю награды за три задания"
            self.phase, self.deadline = "list", now+10
        elif self.phase == "next":
            if not self.ids:
                q.send_ui_now(74, {"c":1})
                q.status = f"Сбор завершён · получено наград {len(self.claimed)}"
                q.finished = True
                return
            rid = self.ids[0]
            q.status = f"Получаю {self.names[rid]} · собрано {len(self.claimed)}"
            q.send_ui(74, {"id":rid,"s":2,"t":4})
            self.phase, self.deadline = "preview", now+8
        elif now >= self.deadline:
            q.send_ui_now(74, {"c":1})
            if self.attempts < 3:
                self.phase, self.due = "open", now+2
            else:
                self.exhausted = True
                q.status = f"Сбор не подтверждён · получено наград {len(self.claimed)}"
                q.finished = True
