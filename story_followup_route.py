"""Movement through the recorded Southern parking and bank route."""

import json
import math
from functools import lru_cache
from pathlib import Path

from game_interaction import sync_standing
from story_gps import point
from story_routes import join_index
from story_transport import position_of


PARKING = (2747.945, -2424.091, 21.773)
BANK_DOOR = (2376.667, -2139.260, 22.078)
BANK_EXIT = (2893.080, 2481.400, 1051.050)
SCOOTER_BAY = (2758.083, -2420.055, 22.793)
HELPER = (2742.773, -2434.122, 21.813)


@lru_cache(maxsize=1)
def tracks():
    return json.loads(Path(__file__).with_name("story_followup_routes.json").read_text(encoding="utf-8"))


def driver(api):
    seat = api.getbotvehicle()
    if api.getbotsyncstate() in ("vehicle", "driver", "invehicle") and isinstance(seat, dict):
        if seat.get("seat_id") == 0 and type(seat.get("vehicle_id")) is int:
            return seat["vehicle_id"]
    return None


def entity_position(data):
    return point([data.get(axis) for axis in ("x", "y", "z")]) if isinstance(data, dict) else None


class FollowupRoute:
    def __init__(self):
        self.leg = None
        self.index = None
        self.move_id = None
        self.target = None
        self.started = None
        self.board_id = None

    def stop(self, api):
        if self.move_id is not None and api.getbottargetposition() is not None:
            api.StopMoveToCoord(movement_id=self.move_id)
        self.move_id = self.target = None

    def _walk_or_drive(self, api, goal, now, *, vehicle=False, reach=0.65):
        here = point(api.getbotposition())
        if here is None:
            return False
        if (vehicle and driver(api) is None) or (not vehicle and api.getbotsyncstate() != "onfoot"):
            return False
        distance = math.dist(here, goal)
        if distance <= reach:
            self.stop(api)
            return True
        if self.target == tuple(goal):
            if now - self.started > 12:
                raise RuntimeError("точка маршрута не достигнута")
            if api.getbottargetposition() is not None or now - self.started < 1:
                return False
            raise RuntimeError("движение прервалось до точки маршрута")
        if api.getbottargetposition() is not None:
            return False
        self.move_id = api.MoveToCoord(
            *goal, mode="vehicle" if vehicle else "walk", coord_delay=2.7 if vehicle else .72,
            completion_distance=reach * .64, accel_time=0, brake_time=0, randomization=0,
            movement_keys_mode="always:8", movement_direction_control=(True, True, 0),
            stop_on_dialog=True,
        )
        self.started, self.target = now, tuple(goal)
        return False

    def follow(self, api, leg, now, *, vehicle=False):
        if self.leg != leg:
            self.stop(api)
            self.leg, self.index = leg, None
        route = tracks()[leg]
        here = point(api.getbotposition())
        if here is None:
            return False
        if self.index is None:
            reach = 9 if vehicle else 5
            if math.dist(here, route[0]) <= reach:
                self.index = 0
            else:
                self.index = join_index(here, route)
            if self.index is None:
                return False
        # The previous tick has already issued any current move.
        while self.index < len(route) and self._walk_or_drive(
            api, route[self.index], now, vehicle=vehicle, reach=1.1 if vehicle else .62
        ):
            self.index += 1
        return self.index == len(route)

    def pickup(self, api, model, where, now, *, inside=False):
        matches = [
            (key, p) for key, definition in api.getallpickups().items()
            if isinstance(definition, dict) and definition.get("model_id") == model
            and (p := entity_position(definition)) and math.dist(where, p) <= 2
        ]
        if len(matches) != 1:
            return None
        key, target = matches[0]
        if self._walk_or_drive(api, target, now, reach=1.25) and sync_standing(api, target, 1.45, inside=inside):
            return key
        return None

    def board(self, api, vehicle_id, model, now):
        if driver(api) == vehicle_id:
            self.board_id = None
            return True
        if self.board_id == vehicle_id:
            return False
        here, vehicle = point(api.getbotposition()), api.getvehicle(vehicle_id)
        location = position_of(vehicle)
        if here is None or location is None or vehicle.get("model_id") != model:
            return False
        if math.dist(here, location) > 20:
            return False
        if self._walk_or_drive(api, (location[0], location[1], here[2]), now, reach=2.4):
            self.board_id = vehicle_id
            if not api.setbotvehicle(vehicle_id, switch_state_after=0.75):
                raise RuntimeError("не удалось сесть в выбранный транспорт")
        return False
