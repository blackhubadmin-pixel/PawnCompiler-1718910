"""Navigation from system/bot_gui.pyw, driven by live PyRakBR events."""
from game_interaction import sync_standing, standing_at
import math
import re
import time

OFFSETS = ((0,0), (1,0), (0,-1), (-1,0), (0,1), (1,-1), (-1,-1), (-1,1), (1,1))
HELPERS = ((2743.3, -2432.9, 21.8), (2742.3, -2434.4, 21.8),
           (2741.7, -2434.3, 21.8), (2743.3, -2434.7, 21.8))
BANKS = {3: ((1850.93, 2037.30, 16.40), 45, 63),
         5: ((-2113.00, 2167.77, 58.72), 66, 68)}
INTERIOR = (2890.47, 2487.49, 1051.04)
EXIT = (2892.55, 2483.04, 1051.04)


class Navigation:
    def __init__(self):
        self.recorded_bank = False
        self.phase = ""
        self.kind = None
        self.branches = []
        self.results = {}
        self.helper = self.target = self.branch = None
        self.due = self.tries = 0
        self.ui = None
        self.opened = False
        self.clicks = []
        self.synced = None

    def goal(self, q):
        if q.need_helper:
            if self.phase not in ("return", "exit", "helper"):
                self.phase, self.tries, self.due = "return", 0, time.monotonic() + .8
            return
        kind = "bank" if q.bank_step else q.shop
        if kind and kind != self.kind:
            self.kind, self.phase, self.due = kind, "gps", time.monotonic() + .8

    def dialog(self, q, title, info):
        bank = self.kind == "bank"
        child = "банки" if bank else "поиск ближайших мест"
        if not ((self.phase == "root" and "gps" in title.lower()) or
                (self.phase == "list" and child in title.lower())):
            return False
        rows = {}
        for line in info.splitlines():
            label = re.sub(r"\{[0-9a-fA-F]{6}\}", "", line).split("\t")[0].strip()
            match = re.match(r"^(\d+)\.\s*(.*)", label)
            if match:
                rows[int(match[1])] = (label, match[2].lower())
        if self.phase == "root":
            num = next((i for i, (_, name) in rows.items() if child == name or
                        (not bank and child in name)), None)
            phase = "list"
        elif bank:
            if not self.branches:
                self.branches = [i for i, (_, name) in rows.items() if "банк" in name]
            num = next((i for i in self.branches if i not in self.results), None)
            self.branch = num
            phase = "marker"
        else:
            num = next((i for i, (_, name) in rows.items()
                        if "магазин " + self.kind in name), None)
            phase = "marker"
        if num not in rows:
            q.status = "GPS · нет подходящего пункта"
            return True
        q.send_ui(10, {"r": 1, "i": rows[num][0], "l": num-1})
        self.phase, self.due = phase, time.monotonic() + 10
        return True

    def marker(self, api, xyz):
        if len(xyz) != 3 or not all(math.isfinite(x) and abs(x) < 10000 for x in xyz):
            return
        if self.phase in ("return", "exit", "helper"):
            self.helper = xyz
        elif self.phase == "marker":
            if self.kind == "bank":
                self.results[self.branch] = xyz
                if len(self.results) < len(self.branches):
                    self.phase, self.due, self.tries = "gps", time.monotonic() + 2, 0
                    return
                self.choose_bank(api)
                return
            self.phase, self.target, self.tries, self.due = "entry", xyz, 0, 0

    def choose_bank(self, api):
        pos = api.getbotposition()
        if not pos:
            return
        self.branch = min(self.results, key=lambda i: math.dist(pos[:2], self.results[i][:2]))
        self.target = BANKS[self.branch][0] if self.branch in BANKS else self.results[self.branch]
        self.phase, self.tries, self.due = "entry", 0, 0

    def pickup(self, api, exit_bank):
        anchor = EXIT if exit_bank else self.target
        bank = self.kind == "bank"
        found = []
        for pid, row in api.getallpickups().items():
            point = tuple(row[k] for k in "xyz")
            d = math.dist(point[:2], anchor[:2])
            if abs(point[2]-anchor[2]) > 3:
                continue
            model = row.get("model_id")
            if ((bank and model == 1318 and d <= 12) or
                (not bank and ((model == 19132 and d <= .75) or
                               ((model == 1318 or pid in (963, 959)) and d <= 8)))):
                found.append((d, pid, point))
        if found:
            if not bank and len(found) > 1:
                return None, anchor
            return min(found)[1:]
        if bank and self.recorded_bank:
            return (64, (2893.08,2481.4,1051.05)) if exit_bank else (47, anchor)
        if bank and self.branch in BANKS:
            return BANKS[self.branch][2 if exit_bank else 1], anchor
        if self.kind == "одежды" and math.dist(anchor[:2], (-2427.04,1128.51)) < 3:
            return 963, (-2425.61,1127.82,10.86)
        return None, anchor

    @staticmethod
    def approach(api, point, radius=.45):
        if api.getbottargetposition() is not None:
            return False
        if math.dist(api.getbotposition(), point) <= radius:
            return True
        api.MoveToCoord(*point, mode="walk", completion_distance=radius*.8, stop_on_dialog=True)
        return False

    def tick(self, q, api, now):
        if not self.phase or now < self.due:
            return
        pos = api.getbotposition()
        if not pos:
            return
        bank = self.kind == "bank"
        inside = math.dist(pos, INTERIOR) < 12 if bank else pos[2] >= 1000
        if self.phase in ("gps", "root", "list", "marker"):
            if self.tries >= 3:
                if bank and self.results:
                    self.choose_bank(api)
                    q.status = q.goal
                    q.log(f"[QUEST] GPS · выбран банк №{self.branch} из полученных меток")
                    return
                q.status = "GPS · не получена метка"
                return
            self.tries += 1
            q.send_command("/gps")
            self.phase, self.due = "root", now + 10
        elif self.phase in ("entry", "exit"):
            exiting = self.phase == "exit"
            if inside != exiting:
                self.phase = "helper" if exiting else "inside"
                self.due, self.tries = now + 1.5, 0
                return
            pid, point = self.pickup(api, exiting)
            if not self.approach(api, point):
                return
            if pid is None or self.tries >= 2:
                q.status = "Жду подтверждения перехода · " + self.kind
                return
            api.SendPickup(pid)
            self.tries += 1
            self.due = now + 3
        elif self.phase == "inside":
            if not inside:
                return
            if bank:
                if q.bank_step == "menu" and self.tries < 2:
                    q.send_command("/bank")
                    self.tries += 1
                    self.due = now + 5.5
            elif self.ui == 112 and not self.opened:
                api.SendPickup(959 if self.kind == "одежды" else 955)
                self.opened = True
            elif not q.shop_buying and not q.shop_confirmed and self.ui != 181:
                buttons = api.getalltextdraws()
                if 764 in buttons and (self.kind == "одежды" or 773 in buttons):
                    q.shop_buying = True
                    count = 13 if self.kind == "аксессуаров" else 0
                    self.clicks = [(now + .18*i, 773) for i in range(count)]
                    self.clicks.append((now + .18*count + .69, 764))
            while self.clicks and self.clicks[0][0] <= now:
                api.sendClickTextdraw(self.clicks.pop(0)[1])
        elif self.phase == "return":
            if not inside:
                self.phase, self.tries = "helper", 0
            elif bank:
                self.phase = "exit"
            elif self.tries < 8:
                if self.ui == 181:
                    q.send_ui(181, {"c": 1})
                    self.ui = None
                elif 765 in api.getalltextdraws():
                    api.sendClickTextdraw(765)
                else:
                    q.send_ui(181, {"c": 1})
                self.tries += 1
                self.due = now + 1.5
        elif self.phase == "helper" and self.helper and self.tries < len(OFFSETS):
            dx, dy = OFFSETS[self.tries]
            x, y, z = self.helper
            target = (x + dx, y + dy, z)
            if not self.approach(api, target, .45):
                self.synced = None
                q.status = "Подхожу к Помощнику"
                return
            if self.synced != target:
                if sync_standing(api, target, .5, inside=False):
                    self.synced, self.due = target, now + 1.5
                    q.status = "У Помощника · позиция отправлена"
                else:
                    q.status = "Жду синхронизацию у Помощника"
                return
            self.synced = None
            if not standing_at(api, target, .5, inside=False):
                return
            q.accept_left, q.accept_until = 2, now + 12
            if q.interact_helper() is False:
                q.status = "Повторяю нажатие у Помощника"
                self.due = now + 2
                return
            self.tries += 1
            q.status = "Нажал кнопку у Помощника · жду награду"
            q.log("[QUEST] " + q.status)
            self.due = now + 10
        elif self.phase == "helper" and self.tries >= len(OFFSETS):
            q.status = "Помощник не ответил после обхода метки"
