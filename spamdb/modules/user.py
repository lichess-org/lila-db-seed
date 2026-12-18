from bson import binary
import random
import hashlib
from datetime import datetime, timedelta
from modules.env import env
from modules.event import events
import modules.perf as perf
import modules.util as util
from typing import Tuple


def update_user_colls() -> None:
    args = env.args
    db = env.db

    if args.drop:
        db.perf_stat.drop()
        db.plan_patron.drop()
        db.streamer.drop()
        db.user_perf.drop()
        db.pref.drop()
        db.ranking.drop()
        db.history4.drop()
        db.user4.drop()
        db.oauth2_access_token.drop()

    users: list[User] = []
    patrons: list[Patron] = []
    streamers: list[Streamer] = []
    coaches: list[Coach] = []
    rankings: list[perf.Ranking] = []
    perfstats: list[perf.PerfStat] = []
    userperfs: list[perf.UserPerfs] = []
    history: list[History] = []
    tokens: list[Token] = []
    playbans: list[Playban] = []

    follow_factor = args.follow

    for uid in env.uids:
        users.append(User(uid))
        perfs, stats = users[-1].detach_perfs()
        userperfs.append(perf.UserPerfs(uid, perfs))
        history.append(History(userperfs[-1], users[-1].createdAt))
        for stat in stats:
            perfstats.append(stat)
            rankings.append(stat.get_ranking())
        tokens.append(Token(uid))

    for u in _create_rating_users():
        users.append(u)
        perfs, stats = u.detach_perfs()
        userperfs.append(perf.UserPerfs(u._id, perfs))
        history.append(History(userperfs[-1], u.createdAt, stable=True))
        for stat in stats:
            perfstats.append(stat)
            rankings.append(stat.get_ranking())

    users.extend(_create_special_users())

    for u in users:
        for f in random.sample(env.uids, int(follow_factor * len(env.uids))):
            events.follow(u._id, util.time_since(u.createdAt), f)
        if u.plan['active']:
            patrons.append(Patron(u._id))
        if args.streamers and util.chance(0.2):
            streamers.append(Streamer(u))
        if u._id == 'coach' or (args.coaches and util.chance(0.1)):
            coaches.append(Coach(u))

    playbans = [Playban('playban')]

    if args.no_create:
        return

    util.bulk_write(db.pref, [Pref(u._id) for u in users])
    util.bulk_write(db.user4, users)
    util.bulk_write(db.plan_patron, patrons)
    util.bulk_write(db.streamer, streamers)
    util.bulk_write(db.coach, coaches)
    util.bulk_write(db.ranking, rankings)
    util.bulk_write(db.perf_stat, perfstats)
    util.bulk_write(db.user_perf, userperfs)
    util.bulk_write(db.history4, history)
    util.bulk_write(db.playban, playbans)
    if args.tokens:
        tokens = [Token(u._id) for u in users] + [MobileToken(u._id) for u in users]
        util.bulk_write(db.oauth2_access_token, tokens)


class User:
    def __init__(
        self,
        name: str,
        marks: list[str] = [],
        roles: list[str] = [],
        with_perfs: bool = True,
        fixed_rating: int | None = None,
    ):
        self._id = name.lower()  # lila user ids are the lowercased username
        self.username = name.capitalize()
        self.email = f'{name}@localhost'
        self.bpass = binary.Binary(env.get_password_hash(name))
        self.enabled = True
        self.createdAt = util.time_since_days_ago()
        self.seenAt = util.time_since(self.createdAt)
        self.lang = 'en-US'
        self.time = {'total': util.rrange(10000, 20000), 'tv': 0}
        self.roles = []
        self.roles.extend(roles)
        self.marks = marks
        self.kid = False

        self.plan = {
            'months': 1,
            'active': util.chance(0.2),
            'since': util.time_since_days_ago(30),
        }
        rating = fixed_rating if fixed_rating is not None else env.stable_rating(self._id)
        if rating > 2100:
            self.title = random.choice(_titles)

        self.profile = {
            'country': env.random_country(),
            'location': self.username + ' City',
            'bio': env.random_paragraph()[:350],
            'firstName': self.username,
            'lastName': self.username + 'bertson',
            'fideRating': max(1400, rating),
            'uscfRating': util.rrange(rating - 200, rating + 200),
            'ecfRating': util.rrange(rating - 200, rating + 200),
            'rcfRating': util.rrange(rating - 200, rating + 200),
            'cfcRating': util.rrange(rating - 200, rating + 200),
            'dsbRating': util.rrange(rating - 200, rating + 200),
            'links': '\n'.join(env.random_social_media_links()),
        }
        if util.chance(0.6):
            self.flair = env.random_flair()
        total_games = util.rrange(2000, 10000)
        total_wins = total_losses = total_draws = 0

        if with_perfs:  # TODO: move this into perfstat.py
            self.perfStats = {}
            self.perfs = {}
            perf_games: list[int] = util.random_partition(total_games, len(perf.types), 0)

            for [index, perf_name, draw_ratio], num_games in zip(perf.types, perf_games):
                if num_games == 0:
                    continue
                p = perf.PerfStat(self._id, index, num_games, draw_ratio, rating, exact=fixed_rating is not None)

                total_wins = total_wins + p.count['win']
                total_losses = total_losses + p.count['loss']
                total_draws = total_draws + p.count['draw']
                self.perfStats[perf_name] = p
                if fixed_rating is not None:
                    # stable: lowest deviation lila allows (Glicko.minDeviation), well under
                    # the provisional (110) and rankable (75 standard / 65 variant) thresholds
                    self.perfs[perf_name] = {
                        'nb': p.count['all'],
                        'la': util.time_since_days_ago(2),
                        're': [util.rrange(-3, 3) for _ in range(12)],
                        'gl': {'r': p.r, 'd': 45.0, 'v': 0.06},
                    }
                else:
                    self.perfs[perf_name] = {
                        'nb': p.count['all'],
                        'la': util.time_since_days_ago(30),
                        're': [util.rrange(-32, 32) for _ in range(12)],
                        'gl': {
                            'r': p.r,
                            'd': random.uniform(0.5, 120),
                            'v': random.uniform(0.001, 0.1),
                        },
                    }
        else:
            total_games = 0

        self.count = {
            'game': total_games,
            'ai': 0,
            'rated': int(total_games * 0.8),
            'win': total_wins,
            'winH': total_wins,
            'loss': total_losses,
            'lossH': total_losses,
            'draw': total_draws,
            'drawH': total_draws,
        }

    def detach_perfs(self) -> Tuple[dict, list[perf.PerfStat]]:
        detached_list = list(self.perfStats.values())
        detached_perfs = self.perfs
        delattr(self, 'perfStats')
        delattr(self, 'perfs')
        return (detached_perfs, detached_list)


class Streamer:
    def __init__(self, u: User):
        self._id = u._id
        self.listed = True
        self.approval = {
            'requested': False,
            'granted': True,
            'ignored': False,
            'tier': 2,
            'chatEnabled': True,
            'lastGrantedAt': util.time_since_days_ago(30),
        }
        self.name = u.profile['firstName']
        self.seenAt = util.time_since_days_ago(30)
        self.createdAt = util.time_since_days_ago(30)
        self.updatedAt = util.time_since_days_ago(30)
        self.liveAt = util.time_since_days_ago(5)
        self.lastStreamLang = 'en'
        self.picture = 'streamer.png'
        self.headline = random.choice(env.msgs)
        self.description = random.choice(env.paragraphs)
        self.twitch = {
            'id': 'lichessdotorg',
            'login': 'lichessdotorg',
        }


class Coach:
    def __init__(self, u: User):
        self._id = u._id
        self.listed = True
        self.available = True
        self.profile = {
            'headline': random.choice(env.msgs),
            'hourlyRate': random.choice(env.msgs),
            'description': random.choice(env.msgs),
            'playingExperience': random.choice(env.msgs),
            'teachingExperience': random.choice(env.msgs),
            'otherExperience': random.choice(env.msgs),
            'skills': random.choice(env.msgs),
            'methodology': random.choice(env.msgs),
            'youtubeVideos': random.choice(env.msgs),
            'youtubeChannel': random.choice(env.msgs),
            'publicStudies': random.choice(env.msgs),
        }
        self.picture = 'coach.png'
        self.user = {
            'rating': u.profile['fideRating'],
            'seenAt': u.seenAt,
        }
        self.nbReviews = 0
        if 'ROLE_COACH' not in u.roles:
            u.roles.append('ROLE_COACH')
        self.languages = ['en-US']
        self.createdAt = util.time_since_days_ago(30)
        self.updatedAt = util.time_since_days_ago(30)


class Patron:
    def __init__(self, uid: str):
        patronedAt = util.time_since_days_ago(30)
        lifetime = util.chance(0.5)

        self._id = uid
        self.expiresAt = patronedAt + timedelta(days=30) if not lifetime else None
        self.free = {
            'at': patronedAt,
        }
        self.lastLevelUp = patronedAt
        self.lifetime = lifetime


class Pref:
    def __init__(self, uid: str):
        self._id = uid
        self.is3d = False  # completely mandatory
        self.showFlairs = not env.args.no_flair
        self.bg = env.user_bg_mode
        self.bgImg = env.random_bg_image_link()
        self.agreement = 2
        self.submitMove = 0


class History:
    def __init__(self, ups: perf.UserPerfs, since: datetime, stable: bool = False):
        self._id = ups._id
        days: int = (datetime.now() - since).days
        for name, user_perf in vars(ups).items():
            if name.startswith('_'):
                continue
            newR = user_perf['gl']['r']
            if stable:
                setattr(
                    self,
                    name,
                    {str(x): util.rrange(newR - 10, newR + 10) for x in range(0, days, util.rrange(2, 10))}
                    | {str(days): newR},
                )
                continue
            origR = min(3000, max(400, util.rrange(newR - 500, newR + 500)))
            ratingHistory = {}
            for x in range(0, days, util.rrange(2, 10)):
                intermediateR = int(origR + (newR - origR) * x / max(days, 1))
                ratingHistory[str(x)] = util.rrange(intermediateR - 100, intermediateR + 100)
            setattr(self, name, ratingHistory)


class Token:
    def __init__(
        self,
        uid: str,
        prefix: str = 'lip_',
        description: str = 'all access',
        scopes: list[str] | None = None,
    ):
        password = env.get_password(uid)
        suffix = '-' + password if password != 'password' else ''
        token = prefix + uid + suffix
        self.plain = token
        self.userId = uid
        self._id = hashlib.sha256(token.encode('utf-8')).hexdigest()
        self.created = util.time_since_days_ago(30)
        self.description = description
        self.scopes = scopes or _scopes


class MobileToken(Token):
    """
    A token as issued to the official mobile app, so the endpoints that only accept the app
    (`OpenOrScoped(_.Web.Mobile)` in lila) can be tested. lila only accepts web:mobile tokens with
    the app's origin; in dev mode it doesn't require the request signature.
    """

    def __init__(self, uid: str):
        super().__init__(uid, 'lip_mobile_', 'mobile app', ['web:mobile'])
        self.clientOrigin = 'org.lichess.mobile://'


class Playban:
    def __init__(self, uid: str):
        self._id = uid
        self.c = -20
        self.b = [{'date': util.time_since_days_ago(30), 'mins': 999_999}]


# rating-400, rating-450, ... rating-3000: every perf pinned at that rating, non-provisional
rating_user_ratings = range(400, 3001, 50)


def _create_rating_users() -> list[User]:
    users: list[User] = []
    for rating in rating_user_ratings:
        u = User(f'rating-{rating}', fixed_rating=rating)
        u.plan['active'] = False
        u.__dict__.pop('title', None)  # no random titles, keep these predictable
        users.append(u)
    return users


def _create_special_users():
    users: list[User] = []
    users.append(User('lichess', [], ['ROLE_VERIFIED'], False))
    users.append(User('ai', [], [], False))
    if env.args.su is not None:
        users.append(User(env.args.su, [], ['ROLE_SUPER_ADMIN'], False))
    else:
        users.append(User('superadmin', [], ['ROLE_SUPER_ADMIN'], False))
        users.append(User('admin', [], ['ROLE_ADMIN'], False))
        users.append(User('shusher', [], ['ROLE_SHUSHER'], False))
        users.append(User('hunter', [], ['ROLE_CHEAT_HUNTER'], False))
        users.append(User('puzzler', [], ['ROLE_PUZZLE_CURATOR'], False))
        users.append(User('editor', [], ['ROLE_PAGES'], False))
        users.append(User('events', [], ['ROLE_MANAGE_EVENT'], False))
    users.append(User('broadcaster', [], ['ROLE_STUDY_ADMIN'], False))
    users.append(User('openingexplorer', [], [], False))
    users.append(User('api', [], ['ROLE_API_HOG'], False))
    users.append(User('troll', ['troll'], [], False))
    users.append(User('rankban', ['rankban'], [], False))
    users.append(User('arenaban', ['arenaban'], [], False))
    users.append(User('prizeban', ['prizeban'], [], False))
    users.append(User('reportban', ['reportban'], [], False))
    users.append(User('playban', [], [], False))
    users.append(User('alt', ['alt'], [], False))
    users.append(User('altclosed', ['alt'], [], False))
    users[-1].enabled = False
    users.append(User('boost', ['boost'], [], False))
    users.append(User('engine', ['engine'], [], False))
    users.append(User('zerogames', [], [], False))
    users.append(User('coach', [], ['ROLE_COACH'], False))
    users.append(User('teacher', [], ['ROLE_TEACHER'], False))
    users.append(User('kid', [], [], False))
    users[-1].kid = True
    for i in range(10):
        users.append(User(f'bot{i}', [], ['ROLE_VERIFIED'] if i < 3 else [], False))
        users[-1].title = 'BOT'
    users.append(User('w' * 20, [], [], False))
    users[-1].username = 'W' * 20  # widest possible i think
    users[-1].title = 'WGM'
    users[-1].plan['active'] = True  # patron
    users[-1].plan['months'] = 12

    for i in list(range(1, 13)) + [24, 36, 48, 60]:
        patron = User(f'patron{i}', [], [], False)
        patron.plan['active'] = True
        patron.plan['months'] = i
        patron.plan['since'] = datetime.now() - timedelta(days=30 * i)
        users.append(patron)

    lifetime = User('lifetime', [], [], False)
    lifetime.plan['active'] = True
    lifetime.plan['months'] = 12
    lifetime.plan['since'] = datetime.now() - timedelta(days=30 * 12)
    lifetime.plan['lifetime'] = True
    users.append(lifetime)

    return users


_titles: list[str] = [
    'GM',
    'WGM',
    'IM',
    'WIM',
    'FM',
    'WFM',
    'NM',
    'CM',
    'WCM',
    'WNM',
    # "BOT",
    # "LM",
]

_scopes: list[str] = [
    'preference:read',
    'preference:write',
    'email:read',
    'challenge:read',
    'challenge:write',
    'challenge:bulk',
    'study:read',
    'study:write',
    'tournament:read',
    'tournament:write',
    'racer:write',
    'puzzle:read',
    'puzzle:write',
    'team:read',
    'team:write',
    'team:lead',
    'follow:read',
    'follow:write',
    'msg:write',
    'note:write',
    'board:play',
    'bot:play',
    'engine:read',
    'engine:write',
    'web:mod',
]
