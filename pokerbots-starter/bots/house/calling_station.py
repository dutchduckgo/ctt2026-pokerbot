"""House bot: never folds, never raises."""
from pokerbots import Bot, Call, Check


class CallingStation(Bot):
    def get_action(self, state):
        return Check() if state.can_check else Call()
