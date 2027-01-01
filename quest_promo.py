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
