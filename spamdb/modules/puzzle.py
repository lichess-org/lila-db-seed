import random
from modules.env import env
import modules.util as util


def update_puzzle_colls() -> None:
    args = env.args
    db = env.db

    if args.drop:
        db.puzzle2_round.drop()

    puzzles: list[PuzzleRound] = []

    for uid in env.uids:
        count = random.randint(0, min(5000, len(env.puzzles)))
        for puzzle in random.sample(env.puzzles, count):
            pid = f'{uid}:{puzzle.get("_id")}'
            puzzles.append(PuzzleRound(uid, pid))

    if args.no_create:
        return

    util.bulk_write(db.puzzle2_round, puzzles)


class PuzzleRound:
    def __init__(self, uid: str, pid: str):
        self._id = pid
        self.w = random.choice([True, False])
        self.d = util.time_since_days_ago(10)
        self.u = uid
