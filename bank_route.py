"""South station to bank, sampled from the supplied trip."""
ROUTE = (
    (2754.69, -2419.41, 22.78),
    (2760.35, -2412.1, 21.39),
    (2765.48, -2403.82, 21.5),
    (2769.19, -2394.97, 21.48),
    (2772.81, -2386.33, 21.46),
    (2776.41, -2377.74, 21.44),
    (2780.3, -2368.46, 21.36),
    (2783.89, -2359.9, 21.13),
    (2787.34, -2351.47, 20.82),
    (2790.75, -2342.68, 20.44),
    (2793.53, -2333.79, 19.88),
    (2795.29, -2324.92, 19.32),
    (2796.44, -2315.92, 18.75),
    (2796.71, -2305.92, 18.41),
    (2796.94, -2296.74, 18.43),
    (2797.16, -2287.34, 18.43),
    (2797.32, -2277.75, 18.43),
    (2797.45, -2267.91, 18.43),
    (2797.5, -2258.49, 18.43),
    (2797.55, -2248.54, 18.43),
    (2797.6, -2239.47, 18.43),
    (2797.56, -2230.38, 18.43),
    (2797.4, -2221.29, 18.43),
    (2797.1, -2212.1, 18.43),
    (2796.69, -2203.1, 18.43),
    (2796.11, -2193.6, 18.43),
    (2795.25, -2184.62, 18.42),
    (2792.62, -2175.82, 18.41),
    (2787.56, -2168.23, 18.4),
    (2781.39, -2161.17, 18.41),
    (2772.97, -2156.9, 18.77),
    (2764.38, -2154.01, 19.29),
    (2754.8, -2151.81, 20.04),
    (2745.79, -2150.71, 20.74),
    (2736.72, -2149.97, 21.16),
    (2727.26, -2149.72, 21.41),
    (2718.14, -2149.55, 21.4),
    (2708.36, -2149.77, 21.41),
    (2699.3, -2150.0, 21.41),
    (2689.73, -2150.25, 21.41),
    (2679.69, -2150.5, 21.41),
    (2670.28, -2150.74, 21.42),
    (2660.82, -2150.98, 21.42),
    (2650.92, -2151.23, 21.42),
    (2641.45, -2151.47, 21.42),
    (2632.45, -2151.7, 21.43),
    (2623.31, -2151.93, 21.43),
    (2613.72, -2152.17, 21.43),
    (2603.36, -2152.44, 21.43),
    (2593.98, -2152.67, 21.43),
    (2584.75, -2152.9, 21.43),
    (2575.61, -2153.07, 21.43),
    (2565.78, -2153.03, 21.43),
    (2555.67, -2152.94, 21.43),
    (2546.29, -2152.94, 21.43),
    (2536.79, -2152.94, 21.43),
    (2527.03, -2152.94, 21.43),
    (2517.43, -2152.94, 21.43),
    (2507.85, -2152.94, 21.45),
    (2498.01, -2152.94, 21.52),
    (2488.1, -2152.94, 21.49),
    (2478.46, -2152.94, 21.42),
    (2469.12, -2152.94, 21.44),
    (2459.72, -2152.67, 21.43),
    (2450.38, -2152.23, 21.43),
    (2440.62, -2151.47, 21.43),
    (2431.55, -2150.67, 21.43),
    (2422.16, -2149.47, 21.43),
    (2412.8, -2147.87, 21.43),
    (2404.12, -2145.32, 21.43),
    (2395.33, -2142.97, 21.59),
    (2386.49, -2140.87, 21.58),
    (2380.25, -2139.39, 21.58),
)

RENT = (2747.945, -2424.091, 21.773)
BANK = (2376.667, -2139.26, 22.078)
HELPER = (2742.15, -2434.43, 21.78)


class Scooter:
    def __init__(self):
        self.state = "walk"
        self.index = 1
        self.due = 0

    def dialog(self, q, title, info):
        if self.state == "menu" and "управление транспортом" in title.lower():
            for line in info.splitlines():
                cells = line.split("\t")
                if len(cells) >= 3 and cells[1].strip().lower() == "скутер" and "арендовать" in line.lower():
                    number = cells[0].strip().rstrip(".")
                    if number.isdigit() and int(number) > 0:
                        q.send_ui(10, {"r":1, "l":int(number)-1, "i":cells[0].strip()})
                        self.state = "confirm"
                        q.status = "Подтверждение аренды скутера"
                        return
        elif (self.state == "confirm" and "аренда" in title.lower()
              and "арендовать скутер за" in " ".join(info.lower().split())):
            q.send_ui(10, {"r":1, "l":0, "i":""})
            self.state = "seat"
            q.status = "Жду посадку на арендованный скутер"

    def tick(self, q, api, now):
        import math
        if now < self.due:
            return
        pos = api.getbotposition()
        if self.state == "walk":
            q.status = "Иду к аренде скутера"
            pickups = [(i, tuple(p[k] for k in "xyz")) for i,p in api.getallpickups().items()
                       if p.get("model_id") == 19131 and math.dist(RENT, tuple(p[k] for k in "xyz")) < 3]
            if not q.nav.approach(api, RENT, .7):
                return
            if len(pickups) != 1:
                q.status = "Жду пикап аренды у парковки"
                return
            api.SendPickup(pickups[0][0])
            self.state = "menu"
            q.status = "Жду меню аренды"
        elif self.state in ("seat", "drive"):
            seat = api.getbotvehicle() or {}
            vid = seat.get("vehicle_id")
            if not vid or seat.get("seat_id") != 0 or api.getbotsyncstate() not in ("vehicle","driver","invehicle"):
                return
            if self.state == "seat":
                if (api.getvehicle(vid) or {}).get("model_id") != 462 or math.dist(pos, ROUTE[0]) > 25:
                    return
                self.vehicle = vid
                self.state, self.due = "drive", now + 2.5
                q.send_rpc(413, b"\x02\0\0\0\x01\0\0\0")
                return
            if vid != self.vehicle or api.getbottargetposition() is not None:
                return
            while self.index < len(ROUTE) and math.dist(pos, ROUTE[self.index]) < 1.5:
                self.index += 1
            if self.index < len(ROUTE):
                q.status = f"Скутер · путь в банк {self.index}/{len(ROUTE)-1}"
                api.MoveToCoord(*ROUTE[self.index], mode="vehicle", completion_distance=1.0, stop_on_dialog=True)
            elif api.setbotvehicle(0):
                self.state = "exit"
                q.status = "Высаживаюсь у банка"
        elif self.state == "exit" and api.getbotsyncstate() == "onfoot":
            q.nav.phase, q.nav.target, q.nav.due = "entry", BANK, now + .5
            q.nav.recorded_bank = True
            q.status = q.goal
